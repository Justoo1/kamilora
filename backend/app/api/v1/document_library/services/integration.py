"""What other modules call: their root folder, a record's own folder, and
pinning a record's documents when it is signed.

Nothing here checks the caller's folder level — these run on behalf of the
owning module, after it has applied its own rules (a record's edit right, a
signature). Everything flushes and notes; the caller owns the transaction.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.chatter.registry import get_chatter_meta
from api.v1.security_groups.models import SecurityGroup

from ..models import (
    DlDocument,
    DlDocumentLink,
    DlDocumentVersion,
    DlFolder,
    DlFolderAccess,
)
from ..registry import FolderSegment, get_link_target
from .common import note, path_label

FOLDER = "dl_folder"
DOCUMENT = "dl_document"


def _folder_note(
    db: Session, folder: DlFolder, actor_id: UUID | None, body: str
) -> None:
    note(
        db,
        company_id=folder.company_id,
        res_model=FOLDER,
        res_id=folder.id,
        actor_id=actor_id,
        body=body,
    )


def _name_free(
    db: Session,
    company_id: UUID,
    parent_id: UUID | None,
    name: str,
    exclude: UUID | None = None,
) -> bool:
    query = db.query(DlFolder.id).filter(
        DlFolder.company_id == company_id,
        DlFolder.parent_id.is_(None)
        if parent_id is None
        else DlFolder.parent_id == parent_id,
        func.lower(DlFolder.name) == name.lower(),
    )
    if exclude is not None:
        query = query.filter(DlFolder.id != exclude)
    return query.first() is None


def _free_name(
    db: Session,
    company_id: UUID,
    parent_id: UUID | None,
    name: str,
    exclude: UUID | None = None,
) -> str:
    """``name``, or ``name (2)``… when a sibling already holds it."""
    candidate, n = name, 2
    while not _name_free(db, company_id, parent_id, candidate, exclude):
        candidate = f"{name[:240]} ({n})"
        n += 1
    return candidate


# ── Roots ────────────────────────────────────────────────────────────────────


def _top_level(db: Session, company_id: UUID, name: str) -> DlFolder | None:
    return (
        db.query(DlFolder)
        .filter(
            DlFolder.company_id == company_id,
            DlFolder.parent_id.is_(None),
            func.lower(DlFolder.name) == name.lower(),
        )
        .first()
    )


def seed_root_folder(
    db: Session,
    *,
    company_id: UUID,
    name: str,
    access: list[tuple[str, str, str]],
    description: str | None = None,
) -> DlFolder:
    """A module's top-level system folder, created once with its access —
    ``access`` is ``[(group name, app name, level), …]``. An existing folder
    is returned untouched: after seeding, its access belongs to its managers.
    Safe to run on every start."""
    folder = _top_level(db, company_id, name)
    if folder is not None:
        return folder
    folder = DlFolder(
        company_id=company_id,
        parent_id=None,
        name=name,
        description=description,
        inherit_access=False,
        is_system=True,
    )
    db.add(folder)
    db.flush()
    granted: list[str] = []
    for group_name, app_name, level in access:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.name == group_name,
                SecurityGroup.app_name == app_name,
                or_(
                    SecurityGroup.company_id == company_id,
                    SecurityGroup.company_id.is_(None),
                ),
            )
            .first()
        )
        if group is None:
            continue
        db.add(
            DlFolderAccess(
                company_id=company_id,
                folder_id=folder.id,
                group_id=group.id,
                level=level,
            )
        )
        granted.append(f"{group_name} ({app_name}): {level.title()}")
    db.flush()
    body = f"Folder created: {name}."
    if granted:
        body += "\nAccess:\n" + "\n".join(granted)
    _folder_note(db, folder, None, body)
    return folder


# ── A record's folder ────────────────────────────────────────────────────────


def _named_child(
    db: Session, parent: DlFolder, name: str, actor_id: UUID | None
) -> DlFolder:
    folder = (
        db.query(DlFolder)
        .filter(
            DlFolder.parent_id == parent.id,
            func.lower(DlFolder.name) == name.lower(),
        )
        .first()
    )
    if folder is None:
        folder = DlFolder(
            company_id=parent.company_id,
            parent_id=parent.id,
            name=name,
            inherit_access=True,
            is_system=True,
            created_by_id=actor_id,
        )
        db.add(folder)
        db.flush()
        _folder_note(db, folder, actor_id, f"Folder created: {path_label(db, folder)}.")
    return folder


def _study_child(
    db: Session, parent: DlFolder, segment: FolderSegment, actor_id: UUID | None
) -> DlFolder:
    folder = (
        db.query(DlFolder)
        .filter(DlFolder.parent_id == parent.id, DlFolder.study_id == segment.study_id)
        .first()
    )
    wanted = segment.name[:255]
    if folder is None:
        folder = DlFolder(
            company_id=parent.company_id,
            parent_id=parent.id,
            name=_free_name(db, parent.company_id, parent.id, wanted),
            inherit_access=True,
            is_system=True,
            study_id=segment.study_id,
            created_by_id=actor_id,
        )
        db.add(folder)
        db.flush()
        _folder_note(
            db, folder, actor_id, f"Study folder created: {path_label(db, folder)}."
        )
    elif folder.name != wanted and _name_free(
        db, folder.company_id, parent.id, wanted, folder.id
    ):
        # The study was given its number since the folder was made.
        _folder_note(db, folder, actor_id, f"Name: {folder.name} → {wanted}")
        folder.name = wanted
    return folder


def _record_child(
    db: Session,
    parent: DlFolder,
    segment: FolderSegment,
    actor_id: UUID | None,
    *,
    move: bool,
) -> DlFolder:
    folder = (
        db.query(DlFolder)
        .filter(
            DlFolder.company_id == parent.company_id,
            DlFolder.res_model == segment.res_model,
            DlFolder.res_id == segment.res_id,
        )
        .first()
    )
    wanted = segment.name[:255]
    if folder is None:
        folder = DlFolder(
            company_id=parent.company_id,
            parent_id=parent.id,
            name=_free_name(db, parent.company_id, parent.id, wanted),
            inherit_access=True,
            is_system=True,
            res_model=segment.res_model,
            res_id=segment.res_id,
            created_by_id=actor_id,
        )
        db.add(folder)
        db.flush()
        _folder_note(
            db, folder, actor_id, f"Record folder created: {path_label(db, folder)}."
        )
        return folder
    if move and folder.parent_id != parent.id:
        old_path = path_label(db, folder)
        folder.name = _free_name(db, parent.company_id, parent.id, wanted, folder.id)
        folder.parent_id = parent.id
        db.flush()
        new_path = path_label(db, folder)
        _folder_note(
            db, folder, actor_id, f"Moved with its record: {old_path} → {new_path}"
        )
    elif folder.name != wanted and _name_free(
        db, folder.company_id, folder.parent_id, wanted, folder.id
    ):
        _folder_note(db, folder, actor_id, f"Name: {folder.name} → {wanted}")
        folder.name = wanted
    return folder


def record_folder(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
    move: bool = True,
) -> DlFolder:
    """The folder a record's uploads go to, created (with the folders above
    it) on first use. With ``move``, a record folder found under the wrong
    parent — its study changed — is moved to where it now belongs."""
    target = get_link_target(res_model)
    if target is None or target.folder_path is None:
        raise ValueError(f"{res_model} has no folder path registered")
    segments = target.folder_path(db, res_id)
    if not segments or segments[0].kind != "name":
        raise ValueError(
            f"{res_model}: a folder path starts with its root folder's name"
        )

    current = _top_level(db, company_id, segments[0].name) or seed_root_folder(
        db, company_id=company_id, name=segments[0].name, access=[]
    )
    for segment in segments[1:]:
        if segment.kind == "name":
            current = _named_child(db, current, segment.name, actor_id)
        elif segment.kind == "study":
            current = _study_child(db, current, segment, actor_id)
        elif segment.kind == "record":
            current = _record_child(db, current, segment, actor_id, move=move)
        else:
            raise ValueError(f"unknown folder segment kind {segment.kind!r}")
    return current


def refile_record_folder(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
) -> None:
    """Move a record's folder to match the record (its study changed). A
    record that never had a folder is left alone — nothing to move."""
    exists = (
        db.query(DlFolder.id)
        .filter(
            DlFolder.company_id == company_id,
            DlFolder.res_model == res_model,
            DlFolder.res_id == res_id,
        )
        .first()
    )
    if exists is None:
        return
    record_folder(
        db, company_id=company_id, res_model=res_model, res_id=res_id, actor_id=actor_id
    )


# ── Signing ──────────────────────────────────────────────────────────────────


def _links(
    db: Session, company_id: UUID | None, res_model: str, res_id: UUID
) -> list[DlDocumentLink]:
    query = db.query(DlDocumentLink).filter(
        DlDocumentLink.res_model == res_model, DlDocumentLink.res_id == res_id
    )
    if company_id is not None:
        query = query.filter(DlDocumentLink.company_id == company_id)
    return query.order_by(DlDocumentLink.document_id).all()


def linked_documents_snapshot(
    db: Session, *, res_model: str, res_id: UUID, pinned_only: bool = False
) -> list[dict]:
    """What a signature fixes about a record's documents: each one's name,
    the version the record shows (pinned, or the latest) and its SHA-256.
    ``pinned_only`` leaves out links added after the record was signed.
    Empty when nothing is linked."""
    out = []
    for link in _links(db, None, res_model, res_id):
        if pinned_only and link.pinned_version_id is None:
            continue
        version_id = link.pinned_version_id or link.document.current_version_id
        version = db.get(DlDocumentVersion, version_id) if version_id else None
        out.append(
            {
                "document_id": str(link.document_id),
                "name": link.document.name,
                "version_no": version.version_no if version else None,
                "sha256": version.checksum_sha256 if version else None,
            }
        )
    return out


def pin_links_for_record(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
) -> int:
    """At signature: every link that still follows the latest version is fixed
    to it, and its document goes on legal hold. Returns how many were pinned."""
    meta = get_chatter_meta(res_model)
    label = meta.label if meta else res_model
    pinned = 0
    for link in _links(db, company_id, res_model, res_id):
        if link.pinned_version_id is not None:
            continue
        document: DlDocument = link.document
        if document.current_version_id is None:
            continue
        link.pinned_version_id = document.current_version_id
        version_no = (
            db.query(DlDocumentVersion.version_no)
            .filter(DlDocumentVersion.id == document.current_version_id)
            .scalar()
        )
        newly_held = not document.legal_hold
        document.legal_hold = True
        body = f"Version {version_no} pinned: {label} {link.res_name or ''} was signed."
        if newly_held:
            body += "\nOn legal hold: it can't be trashed."
        note(
            db,
            company_id=company_id,
            res_model=DOCUMENT,
            res_id=document.id,
            actor_id=actor_id,
            body=body.replace("  ", " "),
        )
        pinned += 1
    db.flush()
    return pinned
