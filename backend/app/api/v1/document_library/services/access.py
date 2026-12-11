"""Who may do what, where.

A user's level on a folder is the best level any of their security groups
holds on the nearest folder at or above it that sets its own access
(``inherit_access`` false — every top-level folder does). ``configure``
holders and platform administrators manage every folder.

A document's level is its folder's. Failing that, a user who can read a
record the document is linked to may read the document (never change it) —
otherwise a CAPA's action owner could open the CAPA but not its evidence.

Every check here runs on the API; the UI hiding a button is never the guard.
Levels for a whole company are computed once per request (``Viewer`` caches
them) — a folder tree is hundreds of rows, not millions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.chatter.registry import get_chatter_meta
from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.users.models import User

from ..models import ACCESS_LEVELS, DlDocument, DlDocumentLink, DlFolder, DlFolderAccess
from ..registry import get_link_target

APP = "document_library"

_RANK = {None: 0, **{level: i + 1 for i, level in enumerate(ACCESS_LEVELS)}}

LEVEL_LABELS = {"read": "read", "write": "write", "manage": "manage"}


def at_least(level: str | None, needed: str) -> bool:
    return _RANK[level] >= _RANK[needed]


@dataclass
class Viewer:
    """The acting user, as the library sees them: verbs per app, security
    group ids, and (lazily) their level on every folder of the company."""

    user_id: UUID
    company_id: UUID
    is_admin: bool
    verbs: dict[str, set[str]]
    group_ids: frozenset[UUID]
    _levels: dict[UUID, str | None] | None = field(default=None, repr=False)

    def can(self, verb: str, app: str = APP) -> bool:
        return self.is_admin or verb in self.verbs.get(app, set())

    def holds_any(self, apps: tuple[str, ...], actions: tuple[str, ...]) -> bool:
        if self.is_admin:
            return True
        return any(
            action in self.verbs.get(app, set()) for app in apps for action in actions
        )

    @property
    def is_library_manager(self) -> bool:
        return self.can("configure")


def load_viewer(db: Session, *, user_id: UUID, company_id: UUID) -> Viewer:
    is_admin = db.query(User.is_admin).filter(User.id == user_id).scalar() or False
    rows = (
        db.query(SecurityGroup.id, SecurityGroup.app_name, SecurityGroup.permissions)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(UserGroup.user_id == user_id)
        .all()
    )
    verbs: dict[str, set[str]] = {}
    for _group_id, app_name, permissions in rows:
        verbs.setdefault(app_name, set()).update(
            p.strip() for p in (permissions or "").split(",") if p.strip()
        )
    return Viewer(
        user_id=user_id,
        company_id=company_id,
        is_admin=bool(is_admin),
        verbs=verbs,
        group_ids=frozenset(row[0] for row in rows),
    )


# ── Folders ──────────────────────────────────────────────────────────────────


def folder_levels(db: Session, viewer: Viewer) -> dict[UUID, str | None]:
    """The viewer's level on every folder of their company (None = no access)."""
    if viewer._levels is not None:
        return viewer._levels

    folders = (
        db.query(DlFolder.id, DlFolder.parent_id, DlFolder.inherit_access)
        .filter(DlFolder.company_id == viewer.company_id)
        .all()
    )
    if viewer.is_library_manager:
        viewer._levels = {f.id: "manage" for f in folders}
        return viewer._levels

    own: dict[UUID, str] = {}
    if viewer.group_ids:
        entries = (
            db.query(DlFolderAccess.folder_id, DlFolderAccess.level)
            .join(DlFolder, DlFolder.id == DlFolderAccess.folder_id)
            .filter(
                DlFolder.company_id == viewer.company_id,
                DlFolderAccess.group_id.in_(viewer.group_ids),
            )
            .all()
        )
        for folder_id, level in entries:
            if _RANK[level] > _RANK[own.get(folder_id)]:
                own[folder_id] = level

    parent = {f.id: f.parent_id for f in folders}
    inherits = {f.id: f.inherit_access for f in folders}
    levels: dict[UUID, str | None] = {}

    for folder_id in parent:
        path: list[UUID] = []
        current = folder_id
        while True:
            if current in levels:
                result = levels[current]
                break
            path.append(current)
            up = parent.get(current)
            if not inherits.get(current) or up is None or up not in parent:
                result = own.get(current)
                break
            if len(path) > len(parent):  # a cycle; moves refuse them, be safe
                result = None
                break
            current = up
        for visited in path:
            levels[visited] = result

    viewer._levels = levels
    return levels


def folder_level(db: Session, viewer: Viewer, folder_id: UUID) -> str | None:
    return folder_levels(db, viewer).get(folder_id)


def require_folder(
    db: Session, viewer: Viewer, folder_id: UUID, needed: str = "read"
) -> DlFolder:
    """The folder, if the viewer holds ``needed`` on it. 404 when they cannot
    even read it — a folder you may not see is indistinguishable from one
    that does not exist — and 403 naming the level when they can."""
    folder = (
        db.query(DlFolder)
        .filter(DlFolder.id == folder_id, DlFolder.company_id == viewer.company_id)
        .first()
    )
    level = folder_level(db, viewer, folder_id) if folder is not None else None
    if folder is None or level is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")
    if not at_least(level, needed):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"You need {LEVEL_LABELS[needed]} access to the folder "
            f"'{folder.name}' to do this.",
        )
    return folder


def readable_folder_ids(db: Session, viewer: Viewer) -> set[UUID]:
    return {fid for fid, level in folder_levels(db, viewer).items() if level}


# ── Records (link targets) ───────────────────────────────────────────────────


def can_read_record(db: Session, viewer: Viewer, res_model: str, res_id: UUID) -> bool:
    """Chatter's own rule for "may read this record": one of the record's
    ``read_actions`` on its app, then its row-level ``visible_to``."""
    meta = get_chatter_meta(res_model)
    if meta is None:
        return False
    if not viewer.holds_any((meta.app_name, *meta.also_apps), meta.read_actions):
        return False
    return meta.visible_to is None or bool(meta.visible_to(db, res_id, viewer.user_id))


def can_edit_record_links(
    db: Session, viewer: Viewer, res_model: str, res_id: UUID
) -> bool:
    meta = get_chatter_meta(res_model)
    target = get_link_target(res_model)
    if meta is None or target is None:
        return False
    if not viewer.holds_any((meta.app_name, *meta.also_apps), target.edit_actions):
        return False
    return meta.visible_to is None or bool(meta.visible_to(db, res_id, viewer.user_id))


# ── Documents ────────────────────────────────────────────────────────────────


def readable_via_link(db: Session, viewer: Viewer, document_id: UUID) -> bool:
    links = (
        db.query(DlDocumentLink.res_model, DlDocumentLink.res_id)
        .filter(DlDocumentLink.document_id == document_id)
        .all()
    )
    return any(can_read_record(db, viewer, m, r) for m, r in links)


def document_level(db: Session, viewer: Viewer, document: DlDocument) -> str | None:
    level = folder_level(db, viewer, document.folder_id)
    if level is not None:
        return level
    return "read" if readable_via_link(db, viewer, document.id) else None


def require_document(
    db: Session,
    viewer: Viewer,
    document_id: UUID,
    needed: str = "read",
    *,
    allow_purged: bool = False,
) -> DlDocument:
    document = (
        db.query(DlDocument)
        .filter(
            DlDocument.id == document_id, DlDocument.company_id == viewer.company_id
        )
        .first()
    )
    if document is None or (document.state == "purged" and not allow_purged):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    level = document_level(db, viewer, document)
    if level is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    if not at_least(level, needed):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"You need {LEVEL_LABELS[needed]} access to the folder "
            f"'{document.folder.name}' to do this.",
        )
    return document


# ── Chatter row-level checks ─────────────────────────────────────────────────


def _viewer_for(db: Session, user_id: UUID, company_id: UUID | None) -> Viewer | None:
    if company_id is None:
        return None
    return load_viewer(db, user_id=user_id, company_id=company_id)


def folder_visible_to(db: Session, res_id: UUID, user_id: UUID) -> bool:
    company_id = db.query(DlFolder.company_id).filter(DlFolder.id == res_id).scalar()
    viewer = _viewer_for(db, user_id, company_id)
    return viewer is not None and folder_level(db, viewer, res_id) is not None


def document_visible_to(db: Session, res_id: UUID, user_id: UUID) -> bool:
    document = db.query(DlDocument).filter(DlDocument.id == res_id).first()
    if document is None:
        return False
    viewer = _viewer_for(db, user_id, document.company_id)
    return viewer is not None and document_level(db, viewer, document) is not None
