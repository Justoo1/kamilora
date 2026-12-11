"""Folders: the tree, create/rename/move/delete, and who may use each one."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.security_groups.models import SecurityGroup
from core.db import safe_commit
from core.search import ilike_any
from core.validators import field_error, name_taken

from ..models import DlDocument, DlFolder, DlFolderAccess
from ..schemas import (
    FolderAccessEntryOut,
    FolderAccessResponse,
    FolderAccessUpdate,
    FolderCreate,
    FolderCrumb,
    FolderDetail,
    FolderNode,
    GroupOption,
)
from . import access
from .access import Viewer
from .common import author_mini, folder_path, note, path_label, users_map

RES_MODEL = "dl_folder"

LEVEL_LABELS = {"read": "Read", "write": "Write", "manage": "Manage"}


def _node(folder: DlFolder, level: str | None) -> FolderNode:
    return FolderNode(
        id=folder.id,
        parent_id=folder.parent_id,
        name=folder.name,
        level=level,
        is_system=folder.is_system,
        inherit_access=folder.inherit_access,
        study_id=folder.study_id,
    )


def _sibling_scope(company_id: UUID, parent_id: UUID | None):
    return (
        DlFolder.company_id == company_id,
        DlFolder.parent_id.is_(None)
        if parent_id is None
        else DlFolder.parent_id == parent_id,
    )


def _check_name_free(
    db: Session,
    *,
    company_id: UUID,
    parent_id: UUID | None,
    name: str,
    exclude_id: UUID | None = None,
) -> None:
    if name_taken(
        db,
        DlFolder.name,
        name,
        scope=_sibling_scope(company_id, parent_id),
        exclude_id=exclude_id,
        id_column=DlFolder.id,
    ):
        where = "at the top level" if parent_id is None else "in this folder"
        raise field_error(
            "name", f"A folder named '{name}' already exists {where}.", 409
        )


def _note(db: Session, viewer: Viewer, folder_id: UUID, body: str) -> None:
    note(
        db,
        company_id=viewer.company_id,
        res_model=RES_MODEL,
        res_id=folder_id,
        actor_id=viewer.user_id,
        body=body,
    )


# ── Reads ────────────────────────────────────────────────────────────────────


def tree(db: Session, viewer: Viewer) -> list[FolderNode]:
    """Every folder the viewer can read, plus the ancestors needed to reach
    them (shown with ``level`` None, so the tree has no orphans)."""
    folders = (
        db.query(DlFolder)
        .filter(DlFolder.company_id == viewer.company_id)
        .order_by(func.lower(DlFolder.name), DlFolder.id)
        .all()
    )
    levels = access.folder_levels(db, viewer)
    by_id = {f.id: f for f in folders}
    shown: set[UUID] = set()
    for folder in folders:
        if not levels.get(folder.id):
            continue
        current: DlFolder | None = folder
        while current is not None and current.id not in shown:
            shown.add(current.id)
            current = by_id.get(current.parent_id) if current.parent_id else None
    return [_node(f, levels.get(f.id)) for f in folders if f.id in shown]


def folder_detail(db: Session, viewer: Viewer, folder_id: UUID) -> FolderDetail:
    folder = access.require_folder(db, viewer, folder_id)
    creator = users_map(db, [folder.created_by_id]).get(folder.created_by_id)
    subfolders = (
        db.query(func.count(DlFolder.id))
        .filter(DlFolder.parent_id == folder.id)
        .scalar()
    )
    documents = (
        db.query(func.count(DlDocument.id))
        .filter(DlDocument.folder_id == folder.id, DlDocument.state == "active")
        .scalar()
    )
    levels = access.folder_levels(db, viewer)
    return FolderDetail(
        **_node(folder, levels.get(folder.id)).model_dump(),
        description=folder.description,
        path=[FolderCrumb(id=f.id, name=f.name) for f in folder_path(db, folder)],
        created_by=author_mini(creator),
        created_at=folder.created_at,
        subfolder_count=subfolders or 0,
        document_count=documents or 0,
    )


# ── Writes ───────────────────────────────────────────────────────────────────


def create_folder(db: Session, viewer: Viewer, data: FolderCreate) -> FolderDetail:
    if data.parent_id is None:
        if not viewer.is_library_manager:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Only a Document Manager can create a top-level folder.",
            )
        parent = None
    else:
        parent = access.require_folder(db, viewer, data.parent_id, "manage")

    _check_name_free(
        db, company_id=viewer.company_id, parent_id=data.parent_id, name=data.name
    )
    folder = DlFolder(
        company_id=viewer.company_id,
        parent_id=data.parent_id,
        name=data.name,
        description=data.description,
        # A top-level folder always sets its own access; it starts with no
        # entries, so only Document Managers see it until someone grants it.
        inherit_access=parent is not None,
        created_by_id=viewer.user_id,
    )
    db.add(folder)
    db.flush()
    _note(db, viewer, folder.id, f"Folder created: {path_label(db, folder)}.")
    if parent is not None:
        _note(db, viewer, parent.id, f"Sub-folder created: {folder.name}.")
    safe_commit(db)
    viewer._levels = None
    return folder_detail(db, viewer, folder.id)


def _is_descendant(db: Session, candidate_id: UUID, ancestor_id: UUID) -> bool:
    """True if ``candidate_id`` is ``ancestor_id`` or sits anywhere below it."""
    current: UUID | None = candidate_id
    seen: set[UUID] = set()
    while current is not None and current not in seen:
        if current == ancestor_id:
            return True
        seen.add(current)
        current = db.query(DlFolder.parent_id).filter(DlFolder.id == current).scalar()
    return False


def update_folder(
    db: Session, viewer: Viewer, folder_id: UUID, changes: dict
) -> FolderDetail:
    folder = access.require_folder(db, viewer, folder_id, "manage")
    lines: list[str] = []

    if folder.is_system and ("name" in changes or "parent_id" in changes):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{folder.name}' is a system folder; it can't be renamed or moved.",
        )

    new_parent_id = changes.get("parent_id", folder.parent_id)
    moving = "parent_id" in changes and new_parent_id != folder.parent_id
    new_name = changes.get("name") or folder.name

    if moving:
        if new_parent_id is None:
            if not viewer.is_library_manager:
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "Only a Document Manager can move a folder to the top level.",
                )
            if folder.inherit_access:
                raise field_error(
                    "parent_id",
                    "Give this folder its own access before moving it to the top "
                    "level.",
                )
        else:
            access.require_folder(db, viewer, new_parent_id, "manage")
            if _is_descendant(db, new_parent_id, folder.id):
                raise field_error(
                    "parent_id", "A folder can't be moved into itself or a sub-folder."
                )

    if moving or new_name != folder.name:
        _check_name_free(
            db,
            company_id=viewer.company_id,
            parent_id=new_parent_id,
            name=new_name,
            exclude_id=folder.id,
        )

    if new_name != folder.name:
        lines.append(f"Name: {folder.name} → {new_name}")
        folder.name = new_name
    if "description" in changes and changes["description"] != folder.description:
        lines.append("Description updated.")
        folder.description = changes["description"]
    if moving:
        old_path = path_label(db, folder)
        folder.parent_id = new_parent_id
        db.flush()
        lines.append(f"Moved: {old_path} → {path_label(db, folder)}")

    if lines:
        _note(db, viewer, folder.id, "Folder updated.\n" + "\n".join(lines))
        safe_commit(db)
        viewer._levels = None
    return folder_detail(db, viewer, folder.id)


def delete_folder(db: Session, viewer: Viewer, folder_id: UUID) -> None:
    folder = access.require_folder(db, viewer, folder_id, "manage")
    if folder.is_system:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{folder.name}' is a system folder and can't be deleted.",
        )
    subfolders = (
        db.query(func.count(DlFolder.id))
        .filter(DlFolder.parent_id == folder.id)
        .scalar()
    )
    documents = (
        db.query(func.count(DlDocument.id))
        .filter(DlDocument.folder_id == folder.id)
        .scalar()
    )
    if subfolders or documents:
        parts = []
        if subfolders:
            parts.append(f"{subfolders} sub-folder{'s' if subfolders != 1 else ''}")
        if documents:
            parts.append(
                f"{documents} document{'s' if documents != 1 else ''} "
                "(including trashed ones)"
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{folder.name}' still holds {' and '.join(parts)}; "
            "only an empty folder can be deleted.",
        )
    if folder.parent_id is not None:
        _note(db, viewer, folder.parent_id, f"Sub-folder deleted: {folder.name}.")
    db.delete(folder)
    safe_commit(db)
    viewer._levels = None


# ── Access ───────────────────────────────────────────────────────────────────


def _access_source(db: Session, folder: DlFolder) -> DlFolder:
    """The folder whose own entries apply to ``folder``."""
    current = folder
    seen = {folder.id}
    while current.inherit_access and current.parent_id is not None:
        parent = db.get(DlFolder, current.parent_id)
        if parent is None or parent.id in seen:
            break
        seen.add(parent.id)
        current = parent
    return current


def _entries_out(db: Session, folder: DlFolder) -> list[FolderAccessEntryOut]:
    entries = folder.access_entries
    groups = {
        g.id: g
        for g in db.query(SecurityGroup).filter(
            SecurityGroup.id.in_([e.group_id for e in entries])
        )
    }
    out = [
        FolderAccessEntryOut(
            group_id=e.group_id,
            group_name=groups[e.group_id].name or "",
            app_name=groups[e.group_id].app_name or "",
            level=e.level,
        )
        for e in entries
        if e.group_id in groups
    ]
    return sorted(out, key=lambda e: (e.app_name, e.group_name.lower()))


def get_access(db: Session, viewer: Viewer, folder_id: UUID) -> FolderAccessResponse:
    folder = access.require_folder(db, viewer, folder_id, "manage")
    source = _access_source(db, folder)
    return FolderAccessResponse(
        inherit_access=folder.inherit_access,
        inherited_from=(
            FolderCrumb(id=source.id, name=source.name)
            if source.id != folder.id
            else None
        ),
        entries=_entries_out(db, source),
    )


def _group_label(group: SecurityGroup) -> str:
    return f"{group.name} ({group.app_name})"


def set_access(
    db: Session, viewer: Viewer, folder_id: UUID, data: FolderAccessUpdate
) -> FolderAccessResponse:
    folder = access.require_folder(db, viewer, folder_id, "manage")
    if folder.parent_id is None and data.inherit_access:
        raise field_error(
            "inherit_access",
            "A top-level folder has nothing to inherit from; set its own access.",
        )

    wanted: dict[UUID, str] = {}
    for entry in data.entries:
        if entry.group_id in wanted:
            raise field_error("entries", "Each group can be listed only once.")
        wanted[entry.group_id] = entry.level
    if data.inherit_access:
        wanted = {}

    groups = {
        g.id: g
        for g in db.query(SecurityGroup).filter(
            SecurityGroup.id.in_(list(wanted)),
            or_(
                SecurityGroup.company_id == viewer.company_id,
                SecurityGroup.company_id.is_(None),
            ),
        )
    }
    missing = set(wanted) - set(groups)
    if missing:
        raise field_error("entries", "One or more of the groups no longer exist.")

    old = {e.group_id: e.level for e in folder.access_entries}
    old_groups = {
        g.id: g for g in db.query(SecurityGroup).filter(SecurityGroup.id.in_(list(old)))
    }
    lines: list[str] = []
    if folder.inherit_access != data.inherit_access:
        lines.append(
            "Access: own → inherited from parent"
            if data.inherit_access
            else "Access: inherited from parent → own"
        )
    labels = {
        gid: _group_label(group) if group else "(removed group)"
        for gid in set(old) | set(wanted)
        for group in [groups.get(gid) or old_groups.get(gid)]
    }
    for group_id in sorted(labels, key=lambda gid: labels[gid].lower()):
        before, after = old.get(group_id), wanted.get(group_id)
        if before == after:
            continue
        label = labels[group_id]
        lines.append(
            f"{label}: {LEVEL_LABELS.get(before, '—')} → {LEVEL_LABELS.get(after, '—')}"
        )

    if lines:
        folder.inherit_access = data.inherit_access
        # Changed in place, not replaced: replacing the collection inserts the
        # new rows before deleting the old ones, which trips
        # uq_dl_folder_access_group for a group whose level only changed.
        existing = {e.group_id: e for e in folder.access_entries}
        for group_id, entry in existing.items():
            if group_id not in wanted:
                folder.access_entries.remove(entry)
            elif entry.level != wanted[group_id]:
                entry.level = wanted[group_id]
        for group_id, level in wanted.items():
            if group_id not in existing:
                folder.access_entries.append(
                    DlFolderAccess(
                        company_id=viewer.company_id,
                        folder_id=folder.id,
                        group_id=group_id,
                        level=level,
                    )
                )
        db.flush()
        _note(db, viewer, folder.id, "Access changed.\n" + "\n".join(lines))
        safe_commit(db)
        viewer._levels = None
    db.refresh(folder)
    return get_access(db, viewer, folder.id)


def group_options(db: Session, viewer: Viewer, q: str | None) -> list[GroupOption]:
    """Security groups for the access picker — only for someone who manages at
    least one folder (or the library)."""
    levels = access.folder_levels(db, viewer)
    if not viewer.is_library_manager and "manage" not in levels.values():
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You don't manage any folder's access."
        )
    query = db.query(SecurityGroup).filter(
        or_(
            SecurityGroup.company_id == viewer.company_id,
            SecurityGroup.company_id.is_(None),
        )
    )
    cond = ilike_any(q, SecurityGroup.name, SecurityGroup.app_name)
    if cond is not None:
        query = query.filter(cond)
    rows = query.order_by(SecurityGroup.app_name, SecurityGroup.name).limit(100).all()
    return [
        GroupOption(id=g.id, name=g.name or "", app_name=g.app_name or "") for g in rows
    ]
