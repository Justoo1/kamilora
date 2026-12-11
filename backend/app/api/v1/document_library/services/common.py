"""Small helpers every Document Library service shares: the audit note, user
display, sizes and folder paths."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session, joinedload

from api.v1.chatter.models import Message, MessageType
from api.v1.chatter.schemas import AuthorMini
from api.v1.users.models import User

from ..models import DlFolder


def now() -> datetime:
    return datetime.now(UTC)


def note(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
    body: str,
) -> Message:
    """One internal note on a thread. Flushes, never commits: the note and the
    change it records belong to the same transaction (the QADM pattern —
    ``qadm/services/chatter_log.py::log``), so a failed save never leaves a
    note behind and a successful one never lacks it. Marked ``is_system``:
    nobody can delete it (CB-26). Does not auto-follow."""
    message = Message(
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        author_id=actor_id,
        message_type=MessageType.note,
        body=body,
        is_internal=True,
        is_system=True,
    )
    db.add(message)
    db.flush()
    return message


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def users_map(db: Session, ids) -> dict[UUID, User]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    rows = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(wanted))
        .all()
    )
    return {u.id: u for u in rows}


def author_mini(user: User | None) -> AuthorMini | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return AuthorMini(
        id=user.id,
        full_name=(profile.full_name if profile else None) or user.email,
        email=user.email,
        picture=profile.picture if profile else None,
    )


def user_name(user: User | None) -> str:
    mini = author_mini(user)
    return (mini.full_name if mini else None) or "—"


def folder_path(db: Session, folder: DlFolder) -> list[DlFolder]:
    """Root first, ``folder`` last."""
    chain = [folder]
    seen = {folder.id}
    current = folder
    while current.parent_id is not None and current.parent_id not in seen:
        parent = db.get(DlFolder, current.parent_id)
        if parent is None:
            break
        chain.append(parent)
        seen.add(parent.id)
        current = parent
    return list(reversed(chain))


def path_label(db: Session, folder: DlFolder) -> str:
    return " / ".join(f.name for f in folder_path(db, folder))
