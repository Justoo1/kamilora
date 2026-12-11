"""Files attached to an SOP revision (Odoo: ``attachment_ids`` on the
modification request, shown as "Attached Files").

The rules, all enforced here rather than by hiding buttons:

* **Who and when.** A file can be added or removed only while the revision's
  content is editable -- draft or edit mode, the same states and the same
  owner-or-SOP-admin rule as ``update_version``. Odoo allowed it in exactly the
  states where the form was writable. An approved revision's files are part of
  the signed record and never change.
* **Who can read.** Anyone who may see the document may list and download its
  revisions' files (``assert_document_readable``) -- the same row rule as the
  version itself. Bytes stream through the API; nothing hands out a storage URL.
* **Carried forward, not copied.** A new revision starts with the previous
  revision's files (``carry_forward``), as Odoo's ``copy_procedures`` did. The
  new rows reference the same stored object, so removing a file from a draft
  only deletes the bytes when no other revision still uses them. That is what
  keeps an approved revision's files downloadable after a later draft drops one.
* **Audit.** Every add and remove is posted to the document's chatter thread --
  the one the document page shows -- with who did it.

Only PDF files can be uploaded, checked against the file's actual bytes
(libmagic), never its name or the browser's Content-Type: an SOP's attached
files are part of its controlled record, and PDF is the one format that
prints and reads the same everywhere and can't be edited in place. Files
imported from Odoo keep the type they were stored with.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from urllib.parse import quote
from uuid import UUID

import magic
from fastapi import HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from api.v1.users.models import User
from core.db import safe_commit
from core.file_validation import validate_file_size
from core.storage import delete_stored, open_stored, store_bytes
from core.validators import field_error, name_key, normalize_name

from ..models import Document, SopVersion, SopVersionAttachment, SopVersionState
from .sop_chatter import sop_record, user_display_name

STORAGE_SUBDIR = "sop_tracker/attachments"

#: 2 MB. Odoo had no limit; an SOP's attached PDFs are forms and
#: checklists, and a bound keeps one upload from tying up a worker. It also
#: stays under the 5 MB request cap nginx applies in front of the API
#: (infra/nginx), so an oversize file gets this API's message, not nginx's.
MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024

PDF_MIME = "application/pdf"

ALLOWED_DESCRIPTION = "PDF"

_MAGIC_HEADER_SIZE = 2048

# Mirrors versions._CONTENT_EDITABLE_STATES: files are content.
_FILES_EDITABLE_STATES = {SopVersionState.draft, SopVersionState.edit}


# ── Loading + guards ─────────────────────────────────────────────────────────


def _load_version(db: Session, version_id: UUID, company_id: UUID) -> SopVersion:
    version = (
        db.query(SopVersion)
        .filter(SopVersion.id == version_id, SopVersion.company_id == company_id)
        .first()
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


def _assert_readable(db: Session, version: SopVersion, current_user_id: UUID) -> None:
    from .documents import assert_document_readable

    assert_document_readable(
        db,
        document_id=version.document_id,
        current_user_id=current_user_id,
        detail="Version not found",
    )


def _assert_files_editable(
    db: Session, version: SopVersion, current_user_id: UUID
) -> Document:
    """The update_version rule, applied to files: draft/edit only, by the
    revision's owner or a SOP administrator, on a document still in use."""
    from .versions import _is_admin_in_sop_tracker

    if version.state not in _FILES_EDITABLE_STATES:
        raise HTTPException(
            status_code=409,
            detail=(
                "Files can only be added or removed while the revision is a draft "
                f"or in edit mode (this one is '{version.state.value}'). "
                "Start a new revision to change them."
            ),
        )
    if version.owner_id != current_user_id and not _is_admin_in_sop_tracker(
        db, current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the revision's author or an SOP administrator may change its files",
        )
    doc = db.query(Document).filter(Document.id == version.document_id).first()
    if doc is None or not doc.active:
        raise HTTPException(
            status_code=409, detail="The document is archived; its files can't change"
        )
    return doc


# ── File checks ──────────────────────────────────────────────────────────────


def detect_file_type(header: bytes, filename: str) -> tuple[str, str]:
    """``(mime_type, extension)`` for a PDF, decided by its bytes.

    Raises a ``file`` field error for anything else. The filename only words
    the message ("this is a .docx file"); it never lets a file through.
    """
    if magic.from_buffer(header, mime=True) == PDF_MIME:
        return PDF_MIME, "pdf"
    ext = os.path.splitext(filename)[1].lstrip(".").lower()
    if ext == "pdf":
        picked = "This file's name ends in .pdf, but its contents aren't a PDF. "
    elif ext:
        picked = f"This is a .{ext} file. "
    else:
        picked = ""
    raise field_error(
        "file",
        f"Only PDF files can be attached. {picked}Save or export it as a PDF "
        "and attach that instead.",
    )


def clean_file_name(raw: str | None) -> str:
    """The name shown in the list: the client's base name, trimmed, inner
    whitespace collapsed, at most 255 characters with the extension kept."""
    base = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    # Control characters have no place in a name that ends up in a header.
    base = "".join(ch for ch in base if ch.isprintable())
    name = normalize_name(base)
    if not name:
        raise field_error("file", "File is required.")
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        name = stem[: 255 - len(ext)] + ext
    return name


def content_disposition(name: str) -> str:
    """``attachment`` with the real name for every browser.

    The plain ``filename=`` gets an ASCII stand-in (headers are latin-1, and a
    quote or newline in it would break the header); ``filename*`` carries the
    exact UTF-8 name.
    """
    fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


# ── Reads ────────────────────────────────────────────────────────────────────


def _with_uploader_names(
    db: Session, rows: list[SopVersionAttachment]
) -> list[SopVersionAttachment]:
    ids = {r.uploaded_by_id for r in rows if r.uploaded_by_id}
    users = (
        {
            u.id: u
            for u in db.query(User)
            .options(joinedload(User.profile))
            .filter(User.id.in_(ids))
            .all()
        }
        if ids
        else {}
    )
    for r in rows:
        user = users.get(r.uploaded_by_id) if r.uploaded_by_id else None
        r.uploaded_by_name = user_display_name(user, fallback="") or None
        r.carried_forward = r.carried_from_id is not None
    return rows


def list_attachments(
    db: Session, *, version_id: UUID, company_id: UUID, current_user_id: UUID
) -> list[SopVersionAttachment]:
    version = _load_version(db, version_id, company_id)
    _assert_readable(db, version, current_user_id)
    rows = (
        db.query(SopVersionAttachment)
        .filter(
            SopVersionAttachment.version_id == version.id,
            SopVersionAttachment.company_id == company_id,
        )
        .order_by(SopVersionAttachment.created_at, SopVersionAttachment.id)
        .all()
    )
    return _with_uploader_names(db, rows)


def attachment_counts(db: Session, version_ids: set[UUID]) -> dict[UUID, int]:
    if not version_ids:
        return {}
    return dict(
        db.query(SopVersionAttachment.version_id, func.count(SopVersionAttachment.id))
        .filter(SopVersionAttachment.version_id.in_(version_ids))
        .group_by(SopVersionAttachment.version_id)
        .all()
    )


def open_attachment(
    db: Session, *, attachment_id: UUID, company_id: UUID, current_user_id: UUID
):
    """``(row, stream)`` for download. Any revision's files download, approved
    and superseded ones included -- "which checklist went with Rev 3" is the
    reason they are kept per revision."""
    row = (
        db.query(SopVersionAttachment)
        .filter(
            SopVersionAttachment.id == attachment_id,
            SopVersionAttachment.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="File not found")
    version = _load_version(db, row.version_id, company_id)
    try:
        _assert_readable(db, version, current_user_id)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail="File not found") from exc
    try:
        stream = open_stored(row.backend, row.storage_key)
    except Exception as exc:  # missing object / storage outage
        raise HTTPException(
            status_code=404,
            detail="The stored file could not be found. Ask an administrator to restore it.",
        ) from exc
    return row, stream


# ── Writes ───────────────────────────────────────────────────────────────────


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def upload_attachment(
    db: Session,
    *,
    version_id: UUID,
    file: UploadFile,
    company_id: UUID,
    current_user_id: UUID,
) -> SopVersionAttachment:
    version = _load_version(db, version_id, company_id)
    _assert_readable(db, version, current_user_id)
    doc = _assert_files_editable(db, version, current_user_id)

    name = clean_file_name(file.filename)
    key = name_key(name)
    taken = (
        db.query(SopVersionAttachment.name)
        .filter(SopVersionAttachment.version_id == version.id)
        .all()
    )
    if any(name_key(existing) == key for (existing,) in taken):
        raise field_error(
            "file",
            f"A file named '{name}' is already attached to this revision. "
            "Remove it first, or rename the new file.",
            status_code=409,
        )

    try:
        validate_file_size(file, MAX_ATTACHMENT_BYTES)
    except HTTPException as exc:
        raise field_error(
            "file",
            f"File is too large. The limit is {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.",
            status_code=413,
        ) from exc
    data = file.file.read()
    if not data:
        raise field_error("file", "The file is empty.")
    mime_type, ext = detect_file_type(data[:_MAGIC_HEADER_SIZE], name)

    backend, storage_key = store_bytes(
        data,
        subdir=f"{STORAGE_SUBDIR}/{doc.id}",
        filename=f"{uuid.uuid4()}.{ext}",
        mime_type=mime_type,
    )
    row = SopVersionAttachment(
        company_id=company_id,
        version_id=version.id,
        name=name,
        backend=backend,
        storage_key=storage_key,
        mime_type=mime_type,
        size_bytes=len(data),
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        uploaded_by_id=current_user_id,
    )
    try:
        db.add(row)
        db.flush()
        sop_record(
            db,
            res_model="sop_documents",
            res_id=doc.id,
            company_id=company_id,
            author_id=current_user_id,
            subject=f"File attached to the revision in progress: {name}",
            body=f"{_format_size(len(data))}, {ext.upper()}",
        )
        safe_commit(db)
    except Exception:
        db.rollback()
        # The row never landed, so nothing references these bytes.
        delete_stored(backend, storage_key)
        raise
    db.refresh(row)
    return _with_uploader_names(db, [row])[0]


def delete_attachment(
    db: Session, *, attachment_id: UUID, company_id: UUID, current_user_id: UUID
) -> None:
    row = (
        db.query(SopVersionAttachment)
        .filter(
            SopVersionAttachment.id == attachment_id,
            SopVersionAttachment.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="File not found")
    version = _load_version(db, row.version_id, company_id)
    _assert_readable(db, version, current_user_id)
    doc = _assert_files_editable(db, version, current_user_id)

    backend, storage_key, name = row.backend, row.storage_key, row.name
    carried = row.carried_from_id is not None
    db.delete(row)
    db.flush()
    sop_record(
        db,
        res_model="sop_documents",
        res_id=doc.id,
        company_id=company_id,
        author_id=current_user_id,
        subject=f"File removed from the revision in progress: {name}",
        body=(
            "It stays attached to the earlier revision it was carried forward from."
            if carried
            else None
        ),
    )
    safe_commit(db)

    # After the commit, and only when nothing else references the object: a
    # carried-forward file is still an earlier revision's attachment.
    still_used = (
        db.query(SopVersionAttachment.id)
        .filter(
            SopVersionAttachment.backend == backend,
            SopVersionAttachment.storage_key == storage_key,
        )
        .first()
    )
    if still_used is None:
        delete_stored(backend, storage_key)


def carry_forward(
    db: Session, *, prev_version_id: UUID, new_version_id: UUID, company_id: UUID
) -> list[str]:
    """Give a new revision the previous revision's files. Rows only -- the
    bytes are shared. Does not commit (create_version does). Returns the names."""
    prev_rows = (
        db.query(SopVersionAttachment)
        .filter(
            SopVersionAttachment.version_id == prev_version_id,
            SopVersionAttachment.company_id == company_id,
        )
        .order_by(SopVersionAttachment.created_at, SopVersionAttachment.id)
        .all()
    )
    for prev in prev_rows:
        db.add(
            SopVersionAttachment(
                company_id=company_id,
                version_id=new_version_id,
                name=prev.name,
                backend=prev.backend,
                storage_key=prev.storage_key,
                mime_type=prev.mime_type,
                size_bytes=prev.size_bytes,
                checksum_sha256=prev.checksum_sha256,
                uploaded_by_id=prev.uploaded_by_id,
                carried_from_id=prev.id,
            )
        )
    return [p.name for p in prev_rows]
