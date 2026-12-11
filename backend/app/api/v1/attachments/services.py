"""Business logic for generic attachments.

Access is enforced at the controller layer by delegating to the target
record's own RBAC via Chatter's registry (see ``_authorize`` in
``controllers.py``); every function here assumes the caller is already
authorised for the ``res_model``/``res_id`` it was given. Every function is
``company_id``-scoped.

Every upload and delete also posts a Chatter note on the record — the same
GLP-style audit trail every other module's own attachment feature already
keeps (SOP Tracker's ``sop_record``, Study Radar's attachments) — since this
is meant to be the shared mechanism for every record that never had one.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import AuthorMini, MessageCreate
from api.v1.chatter.services import post_message, require_record, resolve_meta
from api.v1.users.models import User
from core.file_validation import validate_file_size, validate_upload
from core.search import ilike_any
from core.sorting import apply_sort
from core.storage import delete_stored, open_stored, store_bytes
from core.validators import field_error, normalize_name

from .models import Attachment
from .registry import moved_message
from .schemas import AttachmentDetailResponse, AttachmentResponse

STORAGE_SUBDIR = "attachments"

#: 20 MB: the records brought from Odoo carry scanned PDFs up to 14 MB, and
#: people must be able to attach the like from now on (Nii, 2026-11-12). The
#: nginx front door caps every request body at 25 MB (infra/nginx/nginx.conf,
#: infra/nginx/kamilora.conf.template) — staying under it means an oversize upload
#: gets this API's own message, not nginx's bare 413 with no body at all.
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024

#: Common document/image types a record's "Attachments" panel covers. Each
#: entry must also be in ``core.file_validation.MIME_TO_EXT``.
ALLOWED_MIMES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "text/csv",
    "text/plain",
}


def _clean_file_name(raw: str | None) -> str:
    """The name shown in the list: the client's base name, trimmed, inner
    whitespace collapsed, at most 255 characters with the extension kept."""
    base = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable())
    name = normalize_name(base)
    if not name:
        raise field_error("file", "File is required.")
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        name = stem[: 255 - len(ext)] + ext
    return name


def content_disposition(name: str) -> str:
    """``attachment`` with the real name for every browser — the plain
    ``filename=`` gets an ASCII stand-in (headers are latin-1), ``filename*``
    carries the exact UTF-8 name."""
    fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


def _author_mini(user: User | None) -> AuthorMini | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return AuthorMini(
        id=user.id,
        full_name=(profile.full_name if profile else None) or user.email,
        email=user.email,
        picture=profile.picture if profile else None,
    )


def _to_responses(db: Session, rows: list[Attachment]) -> list[AttachmentResponse]:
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
    return [
        AttachmentResponse(
            id=r.id,
            res_model=r.res_model,
            res_id=r.res_id,
            res_name=r.res_name,
            file_name=r.file_name,
            mime_type=r.mime_type,
            size_bytes=r.size_bytes,
            uploaded_by=_author_mini(users.get(r.uploaded_by_id)),
            created_at=r.created_at,
        )
        for r in rows
    ]


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


# ── Reads ────────────────────────────────────────────────────────────────────


#: Whitelist for the Settings → Technical admin list's `?sort=` (core/sorting.py).
ADMIN_SORT_COLUMNS: dict[str, object] = {
    "file_name": func.lower(Attachment.file_name),
    "res_model": Attachment.res_model,
    "res_name": func.lower(Attachment.res_name),
    "size_bytes": Attachment.size_bytes,
    "created_at": Attachment.created_at,
}


def list_all_attachments(
    db: Session, *, company_id: UUID, q: str | None = None, sort: str | None = None
) -> list[AttachmentResponse]:
    """Every attachment in the company, across every record -- the
    Settings -> Technical admin view (``controllers.py`` gates this on
    platform-admin, not on any one app's RBAC, since the list spans all of
    them). Unlike :func:`list_attachments`, this is not scoped to one record."""
    query = db.query(Attachment).filter(Attachment.company_id == company_id)
    cond = ilike_any(q, Attachment.file_name, Attachment.res_name, Attachment.res_model)
    if cond is not None:
        query = query.filter(cond)
    query = apply_sort(
        query,
        sort,
        ADMIN_SORT_COLUMNS,
        default=Attachment.created_at.desc(),
        tiebreak=Attachment.id,
    )
    return _to_responses(db, query.all())


def list_attachments(
    db: Session, *, res_model: str, res_id: UUID, company_id: UUID
) -> list[AttachmentResponse]:
    meta = resolve_meta(res_model)
    require_record(db, meta, res_id, company_id)
    rows = (
        db.query(Attachment)
        .filter(
            Attachment.res_model == res_model,
            Attachment.res_id == res_id,
            Attachment.company_id == company_id,
        )
        .order_by(Attachment.created_at.desc())
        .all()
    )
    return _to_responses(db, rows)


def get_attachment_or_404(
    db: Session, attachment_id: UUID, company_id: UUID
) -> Attachment:
    row = (
        db.query(Attachment)
        .filter(Attachment.id == attachment_id, Attachment.company_id == company_id)
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")
    return row


def get_attachment_detail(
    db: Session, attachment_id: UUID, company_id: UUID
) -> AttachmentDetailResponse:
    """Every column on the row -- the admin form view. Platform-admin only
    (enforced at the controller), so the storage internals this carries that
    ``AttachmentResponse`` doesn't are never shown to an ordinary uploader."""
    row = get_attachment_or_404(db, attachment_id, company_id)
    uploader = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id == row.uploaded_by_id)
        .first()
        if row.uploaded_by_id
        else None
    )
    return AttachmentDetailResponse(
        id=row.id,
        res_model=row.res_model,
        res_id=row.res_id,
        res_name=row.res_name,
        file_name=row.file_name,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        uploaded_by=_author_mini(uploader),
        created_at=row.created_at,
        updated_at=row.updated_at,
        storage_backend=row.storage_backend,
        storage_key=row.storage_key,
        checksum_sha256=row.checksum_sha256,
    )


def open_attachment(*, row: Attachment):
    """``(row, stream)`` for download. Caller has already fetched ``row``
    (``get_attachment_or_404``) and authorised its ``res_model``/``res_id``."""
    try:
        stream = open_stored(row.storage_backend, row.storage_key)
    except Exception as exc:  # missing object / storage outage
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "The stored file could not be found. Ask an administrator to restore it.",
        ) from exc
    return row, stream


# ── Writes ───────────────────────────────────────────────────────────────────


def create_attachment(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    uploaded_by_id: UUID,
    file: UploadFile,
) -> AttachmentResponse:
    moved = moved_message(res_model)
    if moved:
        raise HTTPException(status.HTTP_409_CONFLICT, moved)
    meta = resolve_meta(res_model)
    record = require_record(db, meta, res_id, company_id)
    res_name = getattr(record, meta.title_field, None)

    name = _clean_file_name(file.filename)
    validate_file_size(file, MAX_ATTACHMENT_BYTES)
    mime_type, ext = validate_upload(file, ALLOWED_MIMES)
    data = file.file.read()
    if not data:
        raise field_error("file", "The file is empty.")

    backend, storage_key = store_bytes(
        data,
        subdir=f"{STORAGE_SUBDIR}/{company_id}/{res_model}/{res_id}",
        filename=f"{uuid.uuid4()}.{ext}",
        mime_type=mime_type,
    )
    row = Attachment(
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        res_name=str(res_name) if res_name is not None else None,
        file_name=name,
        mime_type=mime_type,
        size_bytes=len(data),
        storage_backend=backend,
        storage_key=storage_key,
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        uploaded_by_id=uploaded_by_id,
    )
    try:
        db.add(row)
        db.flush()
        post_message(
            db,
            res_model=res_model,
            res_id=res_id,
            company_id=company_id,
            author_id=uploaded_by_id,
            data=MessageCreate(
                body=f"Attached: {name} ({_format_size(len(data))})",
                message_type=MessageType.note,
            ),
            auto_follow=False,
        )
    except Exception:
        db.rollback()
        # The row never landed, so nothing references these bytes.
        delete_stored(backend, storage_key)
        raise
    db.refresh(row)
    return _to_responses(db, [row])[0]


def delete_attachment(
    db: Session, *, row: Attachment, company_id: UUID, user_id: UUID
) -> None:
    if moved_message(row.res_model):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{row.file_name} was moved to the Document Library; the original "
            "attachment is kept as it was and can't be deleted.",
        )
    backend, storage_key, name = row.storage_backend, row.storage_key, row.file_name
    res_model, res_id = row.res_model, row.res_id

    db.delete(row)
    db.flush()
    # `post_message` commits, so the delete and the audit note land together.
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=user_id,
        data=MessageCreate(
            body=f"Removed attachment: {name}",
            message_type=MessageType.note,
        ),
        auto_follow=False,
    )
    delete_stored(backend, storage_key)


def bulk_delete_attachments(
    db: Session, *, ids: list[UUID], company_id: UUID, user_id: UUID
) -> None:
    """Best-effort: an id already gone (deleted elsewhere, or twice in the
    same selection) is skipped rather than failing the whole batch."""
    for attachment_id in ids:
        row = (
            db.query(Attachment)
            .filter(Attachment.id == attachment_id, Attachment.company_id == company_id)
            .first()
        )
        if row is None:
            continue
        delete_attachment(db, row=row, company_id=company_id, user_id=user_id)
