"""Message revisions (ADR 0001 D1): an edit or delete never destroys what was
said. The prior text is appended here *before* the live row changes; Synapse
auditors (the ``audit`` verb) can read the history, nobody can change it."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from .models import ChannelMessage, MessageRevision, RevisionKind
from .schemas import MessageRevisionResponse


def record_revision(
    db: Session, *, message: ChannelMessage, kind: RevisionKind, actor_id: UUID
) -> None:
    """Append the message's current body (and subject). Call before changing them;
    committed with the caller's transaction, so the edit and its history land
    together or not at all."""
    db.add(
        MessageRevision(
            company_id=message.company_id,
            message_id=message.id,
            kind=kind,
            body=message.body or "",
            subject=message.subject,
            actor_id=actor_id,
        )
    )


def list_revisions(
    db: Session, *, channel_id: UUID, message_id: UUID, company_id: UUID
) -> list[MessageRevisionResponse]:
    """Oldest first. Auditors read any channel in their company — membership is
    not required, which is the point of an audit view."""
    # Local import: services imports this module.
    from .services import _require_channel, _user_mini, _users_map

    _require_channel(db, channel_id, company_id)
    message = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.id == message_id, ChannelMessage.channel_id == channel_id
        )
        .first()
    )
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    rows = (
        db.query(MessageRevision)
        .filter(MessageRevision.message_id == message_id)
        .order_by(MessageRevision.created_at.asc(), MessageRevision.id.asc())
        .all()
    )
    users = _users_map(db, [r.actor_id for r in rows])
    return [
        MessageRevisionResponse(
            id=r.id,
            kind=r.kind,
            body=r.body,
            subject=r.subject,
            actor=_user_mini(users.get(r.actor_id)),
            created_at=r.created_at,
        )
        for r in rows
    ]
