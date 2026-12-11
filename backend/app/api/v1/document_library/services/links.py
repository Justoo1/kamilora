"""Links between documents and records: what a record's "Linked documents"
panel lists, and linking/unlinking.

Who may do what is the record's own business: reading a record's links needs
the record's read access (Chatter's rule), changing them needs one of the
link target's ``edit_actions`` (``registry.py``). A record whose
``locked_reason`` says it is closed or signed keeps its links as they are.
Each link and unlink is noted on both threads — the document's and the
record's.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session, selectinload

from api.v1.chatter.services import require_record, resolve_meta
from core.db import safe_commit
from core.storage import delete_stored

from ..models import DlDocument, DlDocumentLink
from ..registry import get_link_target
from ..schemas import LinkCreate, LinkedDocument, LinkResponse, RecordDocuments
from . import access, files, integration
from .access import Viewer
from .common import author_mini, note, users_map
from .documents import RES_MODEL as DOCUMENT_RES_MODEL
from .documents import add_to_folder, link_out
from .tags import resolve_tags


def _noun(label: str) -> str:
    """ "report production", but "CAPA" stays as it is."""
    return label if label.isupper() else label.lower()


def _require_target(res_model: str):
    target = get_link_target(res_model)
    if target is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Documents can't be linked to this kind of record.",
        )
    return target


def _require_record_read(db: Session, viewer: Viewer, res_model: str, res_id: UUID):
    meta = resolve_meta(res_model)
    record = require_record(db, meta, res_id, viewer.company_id)
    if not access.can_read_record(db, viewer, res_model, res_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")
    return meta, record


def _require_record_edit(db: Session, viewer: Viewer, res_model: str, res_id: UUID):
    _require_target(res_model)
    meta, record = _require_record_read(db, viewer, res_model, res_id)
    if not access.can_edit_record_links(db, viewer, res_model, res_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"You can't change the documents of this {_noun(meta.label)}.",
        )
    reason = _locked_reason(db, res_model, res_id)
    if reason:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This {_noun(meta.label)} is {reason}; its linked documents "
            "can't be changed.",
        )
    return meta, record


def _locked_reason(db: Session, res_model: str, res_id: UUID) -> str | None:
    target = get_link_target(res_model)
    if target is None or target.locked_reason is None:
        return None
    return target.locked_reason(db, res_id) or None


def list_for_record(
    db: Session, viewer: Viewer, res_model: str, res_id: UUID
) -> RecordDocuments:
    target = _require_target(res_model)
    _require_record_read(db, viewer, res_model, res_id)
    can_edit = access.can_edit_record_links(db, viewer, res_model, res_id)
    locked = _locked_reason(db, res_model, res_id)
    return RecordDocuments(
        can_edit=can_edit,
        locked_reason=locked,
        can_upload=can_edit and not locked and target.folder_path is not None,
        documents=_linked_documents(db, viewer, res_model, res_id),
    )


def _linked_documents(
    db: Session, viewer: Viewer, res_model: str, res_id: UUID
) -> list[LinkedDocument]:
    links = (
        db.query(DlDocumentLink)
        .options(
            selectinload(DlDocumentLink.document).selectinload(DlDocument.versions)
        )
        .filter(
            DlDocumentLink.company_id == viewer.company_id,
            DlDocumentLink.res_model == res_model,
            DlDocumentLink.res_id == res_id,
        )
        .order_by(DlDocumentLink.linked_at.desc(), DlDocumentLink.id)
        .all()
    )
    shown = []
    for link in links:
        versions = {v.id: v for v in link.document.versions}
        version = versions.get(
            link.pinned_version_id or link.document.current_version_id
        )
        latest = versions.get(link.document.current_version_id)
        shown.append((link, version, latest))
    users = users_map(
        db,
        [
            uid
            for link, version, _ in shown
            for uid in (link.linked_by_id, version.uploaded_by_id if version else None)
        ],
    )
    return [
        LinkedDocument(
            link_id=link.id,
            document_id=link.document_id,
            name=link.document.name,
            state=link.document.state,
            version_id=version.id if version else None,
            version_no=version.version_no if version else None,
            latest_version_no=latest.version_no if latest else None,
            pinned=link.pinned_version_id is not None,
            file_name=version.file_name if version else None,
            mime_type=version.mime_type if version else None,
            size_bytes=version.size_bytes if version else None,
            uploaded_by=author_mini(users.get(version.uploaded_by_id))
            if version
            else None,
            uploaded_at=version.uploaded_at if version else None,
            linked_by=author_mini(users.get(link.linked_by_id)),
            linked_at=link.linked_at,
        )
        for link, version, latest in shown
    ]


def _record_title(meta, record) -> str | None:
    value = getattr(record, meta.title_field, None)
    return str(value)[:255] if value is not None else None


def create_link(db: Session, viewer: Viewer, data: LinkCreate) -> LinkResponse:
    meta, record = _require_record_edit(db, viewer, data.res_model, data.res_id)
    document = access.require_document(db, viewer, data.document_id)
    if document.state != "active":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' is in the trash; restore it before linking it.",
        )
    exists = (
        db.query(DlDocumentLink.id)
        .filter(
            DlDocumentLink.document_id == document.id,
            DlDocumentLink.res_model == data.res_model,
            DlDocumentLink.res_id == data.res_id,
        )
        .first()
    )
    title = _record_title(meta, record)
    if exists:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' is already linked to this {_noun(meta.label)}.",
        )
    link = _link(db, viewer, document, meta, data.res_model, data.res_id, title)
    safe_commit(db)
    db.refresh(link)
    return link_out(link, users_map(db, [link.linked_by_id]))


def _link(
    db: Session,
    viewer: Viewer,
    document: DlDocument,
    meta,
    res_model: str,
    res_id: UUID,
    title: str | None,
) -> DlDocumentLink:
    """Write the link and its two notes. Flushes, never commits."""
    link = DlDocumentLink(
        company_id=viewer.company_id,
        document_id=document.id,
        res_model=res_model,
        res_id=res_id,
        res_name=title,
        linked_by_id=viewer.user_id,
    )
    db.add(link)
    db.flush()
    version_no = (
        document.current_version.version_no if document.current_version else None
    )
    note(
        db,
        company_id=viewer.company_id,
        res_model=DOCUMENT_RES_MODEL,
        res_id=document.id,
        actor_id=viewer.user_id,
        body=f"Linked to {meta.label} {title or ''}.".replace(" .", "."),
    )
    note(
        db,
        company_id=viewer.company_id,
        res_model=res_model,
        res_id=res_id,
        actor_id=viewer.user_id,
        body=f"Document linked: {document.name}"
        + (f" (version {version_no})" if version_no else "")
        + ".",
    )
    return link


def upload_to_record(
    db: Session,
    viewer: Viewer,
    *,
    res_model: str,
    res_id: UUID,
    file: UploadFile,
    name: str | None,
    description: str | None,
    tag_ids: list[UUID],
) -> RecordDocuments:
    """Upload from a record's panel: the file goes into the record's own
    folder (created on first use) and is linked to the record, in one
    transaction. Allowed by the record's edit right — a CAPA action owner
    adds evidence without holding write on the Quality Assurance folders."""
    target = _require_target(res_model)
    if target.folder_path is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Files can't be uploaded to this kind of record; link a document "
            "from the library instead.",
        )
    meta, record = _require_record_edit(db, viewer, res_model, res_id)
    upload = files.read_upload(file)
    tags = resolve_tags(db, viewer, tag_ids)
    stored: tuple[str, str] | None = None
    try:
        folder = integration.record_folder(
            db,
            company_id=viewer.company_id,
            res_model=res_model,
            res_id=res_id,
            actor_id=viewer.user_id,
        )
        document, stored = add_to_folder(
            db,
            viewer,
            folder,
            upload,
            name=name,
            description=description,
            tags=tags,
        )
        _link(
            db, viewer, document, meta, res_model, res_id, _record_title(meta, record)
        )
        safe_commit(db)
    except Exception:
        db.rollback()
        if stored is not None:
            delete_stored(*stored)
        raise
    viewer._levels = None
    return list_for_record(db, viewer, res_model, res_id)


def delete_link(db: Session, viewer: Viewer, link_id: UUID) -> None:
    link = (
        db.query(DlDocumentLink)
        .filter(
            DlDocumentLink.id == link_id,
            DlDocumentLink.company_id == viewer.company_id,
        )
        .first()
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    meta, _record = _require_record_edit(db, viewer, link.res_model, link.res_id)
    if link.pinned_version_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This link was pinned when the record was signed; it can't be removed.",
        )
    document = link.document
    note(
        db,
        company_id=viewer.company_id,
        res_model=DOCUMENT_RES_MODEL,
        res_id=document.id,
        actor_id=viewer.user_id,
        body=f"Unlinked from {meta.label} {link.res_name or ''}.".replace(" .", "."),
    )
    note(
        db,
        company_id=viewer.company_id,
        res_model=link.res_model,
        res_id=link.res_id,
        actor_id=viewer.user_id,
        body=f"Document unlinked: {document.name}.",
    )
    db.delete(link)
    safe_commit(db)
