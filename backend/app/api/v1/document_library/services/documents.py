"""Documents: upload, versions, edit, move, lock, trash/restore/purge,
download/preview (logged), and the access log.

Every change posts a note on the document's own thread in the same
transaction as the change (``common.note``). Versions are append-only; a
document is never deleted — purging removes its bytes and keeps the row.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Query, Session, selectinload

from api.v1.chatter.registry import get_chatter_meta
from api.v1.users.models import User
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.storage import delete_stored
from core.validators import field_error, name_taken

from ..models import (
    DlAccessLog,
    DlDocument,
    DlDocumentLink,
    DlDocumentVersion,
    DlFolder,
    DlTag,
    dl_document_tag,
)
from ..registry import get_link_target
from ..schemas import (
    AccessLogEntry,
    DocumentDetail,
    DocumentListItem,
    FolderCrumb,
    LinkResponse,
    TagResponse,
    VersionResponse,
)
from . import access, files, preview, retention
from .access import Viewer
from .common import (
    author_mini,
    folder_path,
    format_size,
    note,
    now,
    path_label,
    user_name,
    users_map,
)
from .tags import resolve_tags

RES_MODEL = "dl_document"

SORT_COLUMNS: dict[str, object] = {
    "name": func.lower(DlDocument.name),
    "updated_at": DlDocument.updated_at,
    "created_at": DlDocument.created_at,
    "trashed_at": DlDocument.trashed_at,
    "size_bytes": DlDocumentVersion.size_bytes,
    "file_name": func.lower(DlDocumentVersion.file_name),
}


def _note(db: Session, viewer: Viewer, document_id: UUID, body: str) -> None:
    note(
        db,
        company_id=viewer.company_id,
        res_model=RES_MODEL,
        res_id=document_id,
        actor_id=viewer.user_id,
        body=body,
    )


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ── Retention ────────────────────────────────────────────────────────────────


def _retention(
    db: Session, document: DlDocument, ctx: retention.Context | None = None
) -> retention.Status:
    """When a trashed document may be purged, and the rule, from the company's
    Retention settings (``services/retention.py``)."""
    ctx = ctx or retention.context(db, document.company_id)
    status_ = retention.status_of(db, document, ctx)
    if document.state != "trashed":
        return retention.Status(
            status_.study_related, None, status_.rule, status_.waiting_for
        )
    return status_


# ── Responses ────────────────────────────────────────────────────────────────


def _version_out(version: DlDocumentVersion, users: dict) -> VersionResponse:
    return VersionResponse(
        id=version.id,
        version_no=version.version_no,
        file_name=version.file_name,
        mime_type=version.mime_type,
        size_bytes=version.size_bytes,
        checksum_sha256=version.checksum_sha256,
        change_note=version.change_note,
        uploaded_by=author_mini(users.get(version.uploaded_by_id)),
        uploaded_at=version.uploaded_at,
        purged=version.purged_at is not None,
    )


def _list_fields(document: DlDocument, users: dict, kept: retention.Status) -> dict:
    version = document.current_version
    return {
        "id": document.id,
        "folder_id": document.folder_id,
        "folder_name": document.folder.name,
        "name": document.name,
        "state": document.state,
        "owner": author_mini(users.get(document.owner_id)),
        "tags": [TagResponse.model_validate(t) for t in document.tags],
        "version_no": version.version_no if version else None,
        "file_name": version.file_name if version else None,
        "mime_type": version.mime_type if version else None,
        "size_bytes": version.size_bytes if version else None,
        "updated_at": document.updated_at,
        "locked_by": author_mini(users.get(document.locked_by_id)),
        "trashed_at": document.trashed_at,
        "trashed_by": author_mini(users.get(document.trashed_by_id)),
        "trash_reason": document.trash_reason,
        "purgeable_at": kept.purgeable_at,
        "retention_rule": kept.rule,
    }


def list_items(db: Session, documents: Sequence[DlDocument]) -> list[DocumentListItem]:
    users = users_map(
        db,
        [
            uid
            for d in documents
            for uid in (d.owner_id, d.locked_by_id, d.trashed_by_id)
        ],
    )
    if not documents:
        return []
    ctx = retention.context(db, documents[0].company_id)
    return [
        DocumentListItem(**_list_fields(d, users, _retention(db, d, ctx)))
        for d in documents
    ]


def link_out(link: DlDocumentLink, users: dict) -> LinkResponse:
    meta = get_chatter_meta(link.res_model)
    pinned = link.pinned_version_id
    pinned_no = None
    if pinned is not None:
        pinned_no = next(
            (v.version_no for v in link.document.versions if v.id == pinned), None
        )
    return LinkResponse(
        id=link.id,
        document_id=link.document_id,
        res_model=link.res_model,
        res_label=meta.label if meta else link.res_model,
        res_id=link.res_id,
        res_name=link.res_name,
        pinned_version_no=pinned_no,
        linked_by=author_mini(users.get(link.linked_by_id)),
        linked_at=link.linked_at,
    )


def document_detail(db: Session, viewer: Viewer, document_id: UUID) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id)
    level = access.document_level(db, viewer, document) or "read"
    versions = list(document.versions)
    links = sorted(document.links, key=lambda link: link.linked_at, reverse=True)
    users = users_map(
        db,
        [
            document.owner_id,
            document.locked_by_id,
            document.trashed_by_id,
            *(v.uploaded_by_id for v in versions),
            *(link.linked_by_id for link in links),
        ],
    )
    kept = _retention(db, document)
    # A reader through a link sees the record, not the folder tree around it.
    path = (
        [FolderCrumb(id=f.id, name=f.name) for f in folder_path(db, document.folder)]
        if access.folder_level(db, viewer, document.folder_id)
        else []
    )
    return DocumentDetail(
        **_list_fields(document, users, kept),
        description=document.description,
        path=path,
        level=level,
        legal_hold=document.legal_hold,
        locked_at=document.locked_at,
        study_related=kept.study_related,
        current_version=(
            _version_out(document.current_version, users)
            if document.current_version
            else None
        ),
        versions=[_version_out(v, users) for v in versions],
        links=[link_out(link, users) for link in links],
        created_at=document.created_at,
        source=document.source,
    )


# ── Reads ────────────────────────────────────────────────────────────────────


def _descendant_ids(db: Session, company_id: UUID, root_id: UUID) -> set[UUID]:
    rows = (
        db.query(DlFolder.id, DlFolder.parent_id)
        .filter(DlFolder.company_id == company_id)
        .all()
    )
    children: dict[UUID, list[UUID]] = {}
    for folder_id, parent_id in rows:
        if parent_id is not None:
            children.setdefault(parent_id, []).append(folder_id)
    result, stack = {root_id}, [root_id]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in result:
                result.add(child)
                stack.append(child)
    return result


def list_query(
    db: Session,
    viewer: Viewer,
    *,
    folder_id: UUID | None,
    recursive: bool,
    q: str | None,
    tag_id: UUID | None,
    state: str,
    sort: str | None,
) -> Query:
    """Documents in folders the viewer can read. ``folder_id`` narrows to one
    folder (and, with ``recursive``, everything below it); without it the
    query spans every readable folder — the library-wide search and the
    trash view. Documents readable only through a link are not listed here:
    they are reached from the record."""
    readable = access.readable_folder_ids(db, viewer)
    if folder_id is not None:
        access.require_folder(db, viewer, folder_id)
        scope = (
            _descendant_ids(db, viewer.company_id, folder_id) & readable
            if recursive
            else {folder_id}
        )
    else:
        scope = readable

    query = (
        db.query(DlDocument)
        .outerjoin(
            DlDocumentVersion, DlDocumentVersion.id == DlDocument.current_version_id
        )
        .options(selectinload(DlDocument.current_version))
        .filter(
            DlDocument.company_id == viewer.company_id,
            DlDocument.state == state,
            DlDocument.folder_id.in_(list(scope)),
        )
    )
    cond = ilike_any(
        q, DlDocument.name, DlDocument.description, DlDocumentVersion.file_name
    )
    if cond is not None:
        tag_match = (
            db.query(dl_document_tag.c.document_id)
            .join(DlTag, DlTag.id == dl_document_tag.c.tag_id)
            .filter(ilike_any(q, DlTag.name))
        )
        query = query.filter(cond | DlDocument.id.in_(tag_match))
    if tag_id is not None:
        query = query.filter(
            DlDocument.id.in_(
                db.query(dl_document_tag.c.document_id).filter(
                    dl_document_tag.c.tag_id == tag_id
                )
            )
        )
    default = (
        DlDocument.trashed_at.desc()
        if state == "trashed"
        else func.lower(DlDocument.name).asc()
    )
    return apply_sort(
        query, sort, SORT_COLUMNS, default=default, tiebreak=DlDocument.id
    )


# ── Shared guards ────────────────────────────────────────────────────────────


def _check_active(document: DlDocument) -> None:
    if document.state != "active":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' is in the trash; restore it first.",
        )


def _check_not_locked_by_other(
    db: Session, viewer: Viewer, document: DlDocument
) -> None:
    if document.locked_by_id is not None and document.locked_by_id != viewer.user_id:
        holder = users_map(db, [document.locked_by_id]).get(document.locked_by_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' is locked by {user_name(holder)}; "
            "ask them to unlock it first.",
        )


def _check_name_free(
    db: Session,
    *,
    folder_id: UUID,
    name: str,
    exclude_id: UUID | None = None,
    field: str = "name",
) -> None:
    if name_taken(
        db,
        DlDocument.name,
        name,
        scope=(DlDocument.folder_id == folder_id, DlDocument.state == "active"),
        exclude_id=exclude_id,
        id_column=DlDocument.id,
    ):
        raise field_error(
            field, f"A document named '{name}' already exists in this folder.", 409
        )


def _trash_blocker(db: Session, document: DlDocument) -> str | None:
    if document.legal_hold:
        return (
            f"'{document.name}' is on legal hold (a signed record pins one of "
            "its versions) and can't be trashed."
        )
    for link in document.links:
        target = get_link_target(link.res_model)
        if target is None or target.locked_reason is None:
            continue
        reason = target.locked_reason(db, link.res_id)
        if reason:
            meta = get_chatter_meta(link.res_model)
            label = meta.label if meta else link.res_model
            return (
                f"'{document.name}' is linked to {label} "
                f"{link.res_name or ''} ({reason}) and can't be trashed."
            ).replace("  ", " ")
    return None


# ── Writes ───────────────────────────────────────────────────────────────────


def _new_version(
    db: Session,
    viewer: Viewer,
    document: DlDocument,
    upload: files.StoredFile,
    *,
    version_no: int,
    change_note: str | None,
) -> tuple[DlDocumentVersion, tuple[str, str]]:
    stored = files.store(upload, company_id=viewer.company_id, document_id=document.id)
    version = DlDocumentVersion(
        company_id=viewer.company_id,
        document_id=document.id,
        version_no=version_no,
        file_name=upload.file_name,
        mime_type=upload.mime_type,
        size_bytes=upload.size,
        storage_backend=stored[0],
        storage_key=stored[1],
        checksum_sha256=upload.checksum,
        change_note=change_note,
        uploaded_by_id=viewer.user_id,
    )
    db.add(version)
    db.flush()
    document.current_version_id = version.id
    return version, stored


def add_to_folder(
    db: Session,
    viewer: Viewer,
    folder: DlFolder,
    upload: files.StoredFile,
    *,
    name: str | None,
    description: str | None,
    tags: list[DlTag],
    source: str = "upload",
) -> tuple[DlDocument, tuple[str, str]]:
    """Create a document with its first version in ``folder``. Flushes and
    notes, never commits, and does not check the caller's folder level — the
    caller has (``create_document``: write on the folder; a record's panel:
    the record's own edit right). Returns the stored ``(backend, key)`` so
    the caller can remove the bytes if its transaction fails."""
    name = name or upload.file_name
    _check_name_free(db, folder_id=folder.id, name=name)
    document = DlDocument(
        company_id=viewer.company_id,
        folder_id=folder.id,
        name=name,
        description=description,
        owner_id=viewer.user_id,
        source=source,
        tags=tags,
    )
    db.add(document)
    db.flush()
    _version, stored = _new_version(
        db, viewer, document, upload, version_no=1, change_note=None
    )
    try:
        lines = [
            f"Document uploaded: {upload.file_name} ({format_size(upload.size)}).",
            f"Folder: {path_label(db, folder)}",
        ]
        if tags:
            lines.append(f"Tags: {', '.join(t.name for t in tags)}")
        _note(db, viewer, document.id, "\n".join(lines))
    except Exception:
        delete_stored(*stored)
        raise
    return document, stored


def create_document(
    db: Session,
    viewer: Viewer,
    *,
    folder_id: UUID,
    file: UploadFile,
    name: str | None,
    description: str | None,
    tag_ids: list[UUID],
    source: str = "upload",
) -> DocumentDetail:
    folder = access.require_folder(db, viewer, folder_id, "write")
    upload = files.read_upload(file)
    tags = resolve_tags(db, viewer, tag_ids)
    stored: tuple[str, str] | None = None
    try:
        document, stored = add_to_folder(
            db,
            viewer,
            folder,
            upload,
            name=name,
            description=description,
            tags=tags,
            source=source,
        )
        safe_commit(db)
    except Exception:
        db.rollback()
        if stored is not None:
            delete_stored(*stored)
        raise
    return document_detail(db, viewer, document.id)


def add_version(
    db: Session,
    viewer: Viewer,
    document_id: UUID,
    *,
    file: UploadFile,
    change_note: str | None,
) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "write")
    _check_active(document)
    _check_not_locked_by_other(db, viewer, document)
    if not change_note:
        raise field_error("change_note", "Change note is required for a new version.")
    upload = files.read_upload(file)
    latest = (
        db.query(func.max(DlDocumentVersion.version_no))
        .filter(DlDocumentVersion.document_id == document.id)
        .scalar()
        or 0
    )
    stored: tuple[str, str] | None = None
    try:
        version, stored = _new_version(
            db,
            viewer,
            document,
            upload,
            version_no=latest + 1,
            change_note=change_note,
        )
        _note(
            db,
            viewer,
            document.id,
            f"Version {version.version_no} uploaded: {upload.file_name} "
            f"({format_size(upload.size)}).\nChange note: {change_note}",
        )
        safe_commit(db)
    except Exception:
        db.rollback()
        if stored is not None:
            delete_stored(*stored)
        raise
    return document_detail(db, viewer, document.id)


def update_document(
    db: Session, viewer: Viewer, document_id: UUID, changes: dict
) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "write")
    _check_active(document)
    _check_not_locked_by_other(db, viewer, document)
    lines: list[str] = []

    new_name = changes.get("name")
    if new_name and new_name != document.name:
        _check_name_free(
            db, folder_id=document.folder_id, name=new_name, exclude_id=document.id
        )
        lines.append(f"Name: {document.name} → {new_name}")
        document.name = new_name

    if "description" in changes and changes["description"] != document.description:
        lines.append("Description updated.")
        document.description = changes["description"]

    if changes.get("tag_ids") is not None:
        tags = resolve_tags(db, viewer, changes["tag_ids"])
        before = ", ".join(sorted(t.name for t in document.tags)) or "—"
        after = ", ".join(t.name for t in tags) or "—"
        if before != after:
            lines.append(f"Tags: {before} → {after}")
            document.tags = tags

    if "owner_id" in changes and changes["owner_id"] != document.owner_id:
        owner_id = changes["owner_id"]
        if owner_id is None:
            raise field_error("owner_id", "Owner is required.")
        owner = (
            db.query(User)
            .filter(User.id == owner_id, User.company_id == viewer.company_id)
            .first()
        )
        if owner is None:
            raise field_error("owner_id", "That user isn't in this company.")
        old = users_map(db, [document.owner_id]).get(document.owner_id)
        lines.append(f"Owner: {user_name(old)} → {user_name(owner)}")
        document.owner_id = owner_id

    if lines:
        _note(db, viewer, document.id, "Document updated.\n" + "\n".join(lines))
        safe_commit(db)
    return document_detail(db, viewer, document.id)


def _move(
    db: Session, viewer: Viewer, document: DlDocument, target: DlFolder
) -> str | None:
    if document.folder_id == target.id:
        return None
    _check_active(document)
    _check_not_locked_by_other(db, viewer, document)
    _check_name_free(
        db,
        folder_id=target.id,
        name=document.name,
        exclude_id=document.id,
        field="folder_id",
    )
    old_path = path_label(db, document.folder)
    document.folder_id = target.id
    document.folder = target
    line = f"Moved: {old_path} → {path_label(db, target)}"
    _note(db, viewer, document.id, line)
    return line


def move_document(
    db: Session, viewer: Viewer, document_id: UUID, folder_id: UUID
) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "write")
    target = access.require_folder(db, viewer, folder_id, "write")
    if _move(db, viewer, document, target):
        safe_commit(db)
    return document_detail(db, viewer, document.id)


def lock_document(db: Session, viewer: Viewer, document_id: UUID) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "write")
    _check_active(document)
    if document.locked_by_id == viewer.user_id:
        return document_detail(db, viewer, document.id)
    _check_not_locked_by_other(db, viewer, document)
    document.locked_by_id = viewer.user_id
    document.locked_at = now()
    _note(db, viewer, document.id, "Locked: no one else can change it until unlocked.")
    safe_commit(db)
    return document_detail(db, viewer, document.id)


def unlock_document(db: Session, viewer: Viewer, document_id: UUID) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "write")
    if document.locked_by_id is None:
        return document_detail(db, viewer, document.id)
    if document.locked_by_id != viewer.user_id:
        level = access.document_level(db, viewer, document)
        if not access.at_least(level, "manage"):
            _check_not_locked_by_other(db, viewer, document)
        holder = users_map(db, [document.locked_by_id]).get(document.locked_by_id)
        body = f"Unlocked (the lock was held by {user_name(holder)})."
    else:
        body = "Unlocked."
    document.locked_by_id = None
    document.locked_at = None
    _note(db, viewer, document.id, body)
    safe_commit(db)
    return document_detail(db, viewer, document.id)


def _trash(db: Session, viewer: Viewer, document: DlDocument, reason: str) -> None:
    _check_active(document)
    _check_not_locked_by_other(db, viewer, document)
    blocker = _trash_blocker(db, document)
    if blocker:
        raise HTTPException(status.HTTP_409_CONFLICT, blocker)
    document.state = "trashed"
    document.trashed_at = now()
    document.trashed_by_id = viewer.user_id
    document.trash_reason = reason
    document.locked_by_id = None
    document.locked_at = None
    _note(db, viewer, document.id, f"Moved to trash.\nReason: {reason}")


def trash_document(
    db: Session, viewer: Viewer, document_id: UUID, reason: str
) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "write")
    _trash(db, viewer, document, reason)
    safe_commit(db)
    return document_detail(db, viewer, document.id)


def restore_document(db: Session, viewer: Viewer, document_id: UUID) -> DocumentDetail:
    document = access.require_document(db, viewer, document_id, "manage")
    if document.state != "trashed":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"'{document.name}' is not in the trash."
        )
    _check_name_free(
        db, folder_id=document.folder_id, name=document.name, exclude_id=document.id
    )
    document.state = "active"
    document.trashed_at = None
    document.trashed_by_id = None
    document.trash_reason = None
    _note(db, viewer, document.id, "Restored from trash.")
    safe_commit(db)
    return document_detail(db, viewer, document.id)


def purge_document(db: Session, viewer: Viewer, document_id: UUID) -> None:
    if not viewer.can("purge"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You'll need 'purge' access rights: Contact your Administrator",
        )
    document = access.require_document(db, viewer, document_id)
    if document.state != "trashed":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' must be in the trash before it can be purged.",
        )
    kept = _retention(db, document)
    when = kept.purgeable_at
    if when is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' is a study record; it can be purged only once "
            f"{kept.waiting_for or 'its retention is known'} "
            f"({kept.rule.split(' — ', 1)[-1]}).",
        )
    if when > now():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{document.name}' can't be purged before "
            f"{when.date().isoformat()} (retention: {kept.rule.lower()}).",
        )
    stamp = now()
    removed: list[tuple[str, str]] = []
    for version in document.versions:
        if version.purged_at is None:
            version.purged_at = stamp
            removed.append((version.storage_backend, version.storage_key))
    purged_versions = len(removed)
    # Their cached Word/Excel previews go with them.
    removed += preview.drop_previews(db, [v.id for v in document.versions])
    document.state = "purged"
    document.purged_at = stamp
    _note(
        db,
        viewer,
        document.id,
        f"Purged: the stored files of {_plural(purged_versions, 'version')} were "
        "removed for good. This record and its history are kept.",
    )
    safe_commit(db)
    # Only once the purge is recorded: a failed commit must not lose bytes.
    for backend, key in removed:
        delete_stored(backend, key)


# ── Bulk ─────────────────────────────────────────────────────────────────────


def _bulk_documents(
    db: Session, viewer: Viewer, ids: list[UUID], needed: str
) -> list[DlDocument]:
    seen: set[UUID] = set()
    result = []
    for document_id in ids:
        if document_id in seen:
            continue
        seen.add(document_id)
        result.append(access.require_document(db, viewer, document_id, needed))
    return result


def bulk_move(db: Session, viewer: Viewer, ids: list[UUID], folder_id: UUID) -> int:
    """All or nothing: one refusal names the document and moves none."""
    documents = _bulk_documents(db, viewer, ids, "write")
    target = access.require_folder(db, viewer, folder_id, "write")
    names = [d.name.casefold() for d in documents]
    if len(names) != len(set(names)):
        raise field_error(
            "folder_id", "Two of the selected documents have the same name.", 409
        )
    moved = sum(1 for d in documents if _move(db, viewer, d, target))
    safe_commit(db)
    return moved


def bulk_trash(db: Session, viewer: Viewer, ids: list[UUID], reason: str) -> int:
    documents = _bulk_documents(db, viewer, ids, "write")
    for document in documents:
        _trash(db, viewer, document, reason)
    safe_commit(db)
    return len(documents)


def bulk_tag(
    db: Session,
    viewer: Viewer,
    ids: list[UUID],
    add_tag_ids: list[UUID],
    remove_tag_ids: list[UUID],
) -> int:
    documents = _bulk_documents(db, viewer, ids, "write")
    to_add = resolve_tags(db, viewer, add_tag_ids)
    remove = set(remove_tag_ids)
    changed = 0
    for document in documents:
        _check_active(document)
        _check_not_locked_by_other(db, viewer, document)
        before = {t.id: t for t in document.tags}
        after = {**{k: v for k, v in before.items() if k not in remove}}
        after.update({t.id: t for t in to_add if t.id not in remove})
        if set(after) == set(before):
            continue
        old_label = ", ".join(sorted(t.name for t in before.values())) or "—"
        new_label = ", ".join(sorted(t.name for t in after.values())) or "—"
        document.tags = sorted(after.values(), key=lambda t: t.name.lower())
        _note(db, viewer, document.id, f"Tags: {old_label} → {new_label}")
        changed += 1
    safe_commit(db)
    return changed


# ── Download / preview / access log ──────────────────────────────────────────


def open_version(
    db: Session,
    viewer: Viewer,
    document_id: UUID,
    version_id: UUID,
    *,
    action: str,
    ip_address: str | None,
    user_agent: str | None,
    via_res_model: str | None,
    via_res_id: UUID | None,
) -> tuple[DlDocumentVersion, bytes, str]:
    """The verified bytes of one version and their media type, after writing
    its access-log row. A Word or Excel preview is the PDF made from the file
    (``services/preview.py``); a download is always the original.

    The row is committed before the bytes are returned, so every file that
    leaves the server has an entry; a request refused before that point
    (no access, purged, checksum mismatch, a preview that couldn't be made)
    has none."""
    document = access.require_document(db, viewer, document_id)
    version = (
        db.query(DlDocumentVersion)
        .filter(
            DlDocumentVersion.id == version_id,
            DlDocumentVersion.document_id == document.id,
        )
        .first()
    )
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found")
    if version.purged_at is not None:
        raise HTTPException(
            status.HTTP_410_GONE,
            "This version's file was purged at the end of retention.",
        )
    if action == "preview" and version.mime_type not in files.PREVIEWABLE:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "This type of file can't be previewed; download it instead.",
        )
    data = files.read_verified(
        version.storage_backend, version.storage_key, version.checksum_sha256
    )
    media_type = version.mime_type
    if action == "preview" and version.mime_type in files.PREVIEW_AS_PDF:
        data = preview.preview_pdf(db, version, data)
        media_type = "application/pdf"

    via_ok = (
        via_res_model is not None
        and via_res_id is not None
        and db.query(DlDocumentLink.id)
        .filter(
            DlDocumentLink.document_id == document.id,
            DlDocumentLink.res_model == via_res_model,
            DlDocumentLink.res_id == via_res_id,
        )
        .first()
        is not None
    )
    db.add(
        DlAccessLog(
            company_id=viewer.company_id,
            document_id=document.id,
            version_id=version.id,
            user_id=viewer.user_id,
            action=action,
            ip_address=(ip_address or "")[:64] or None,
            user_agent=(user_agent or "")[:255] or None,
            via_res_model=via_res_model if via_ok else None,
            via_res_id=via_res_id if via_ok else None,
        )
    )
    safe_commit(db)
    return version, data, media_type


def access_log_query(db: Session, viewer: Viewer, document_id: UUID) -> Query:
    document = access.require_document(db, viewer, document_id, allow_purged=True)
    level = access.folder_level(db, viewer, document.folder_id)
    if not (viewer.can("view_access_log") or access.at_least(level, "manage")):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the folder's managers and Document Managers can see who opened "
            "this document.",
        )
    return (
        db.query(DlAccessLog)
        .filter(DlAccessLog.document_id == document.id)
        .order_by(DlAccessLog.occurred_at.desc(), DlAccessLog.id.desc())
    )


def access_log_items(db: Session, rows: Sequence[DlAccessLog]) -> list[AccessLogEntry]:
    users = users_map(db, [r.user_id for r in rows])
    version_nos = dict(
        db.query(DlDocumentVersion.id, DlDocumentVersion.version_no)
        .filter(DlDocumentVersion.id.in_({r.version_id for r in rows}))
        .all()
    )
    # The record each entry was opened from, named the way the "Used by" tab
    # names it: the record type's label and the record's title when linked.
    titles = {
        (link.document_id, link.res_model, link.res_id): link.res_name
        for link in db.query(DlDocumentLink).filter(
            DlDocumentLink.document_id.in_({r.document_id for r in rows})
        )
    }

    def via_label(r: DlAccessLog) -> str | None:
        if r.via_res_model is None:
            return None
        meta = get_chatter_meta(r.via_res_model)
        kind = meta.label if meta else r.via_res_model
        title = titles.get((r.document_id, r.via_res_model, r.via_res_id))
        return f"{kind} {title}" if title else kind

    return [
        AccessLogEntry(
            id=r.id,
            action=r.action,
            user=author_mini(users.get(r.user_id)),
            version_no=version_nos.get(r.version_id, 0),
            occurred_at=r.occurred_at,
            ip_address=r.ip_address,
            via_res_model=r.via_res_model,
            via_res_id=r.via_res_id,
            via_label=via_label(r),
        )
        for r in rows
    ]
