"""Search across every conversation a person is in (ADR 0001 D8).

ILIKE through ``core.search.ilike_any`` (so ``%`` and ``_`` match literally,
CB-15), backed by the trigram indexes on the message body and subject. Only chats the
searcher is a member of are searched; deleted messages never match.
"""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import exists
from sqlalchemy.orm import Session

from core.search import ilike_any
from core.validators import company_zone, field_error

from .models import (
    Channel,
    ChannelMember,
    ChannelMessage,
    ChannelType,
    MessageAttachment,
)
from .schemas import SearchHit


def search_query(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    q: str,
    channel_id: UUID | None = None,
    author_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    has_file: bool | None = None,
):
    """The filtered query, newest first, for fastapi-pagination to page."""
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "To must be on or after From.")
    match = ilike_any(q, ChannelMessage.body, ChannelMessage.subject)
    if match is None:
        raise field_error("q", "Enter something to search for.")
    query = (
        db.query(ChannelMessage)
        .join(Channel, Channel.id == ChannelMessage.channel_id)
        .join(
            ChannelMember,
            (ChannelMember.channel_id == Channel.id)
            & (ChannelMember.user_id == user_id),
        )
        .filter(
            Channel.company_id == company_id,
            ChannelMessage.deleted_at.is_(None),
            match,
        )
    )
    if channel_id is not None:
        query = query.filter(ChannelMessage.channel_id == channel_id)
    if author_id is not None:
        query = query.filter(ChannelMessage.author_id == author_id)
    if date_from or date_to:
        # Whole days in the company's time zone (CB-05), not UTC.
        zone = company_zone(db, company_id)
        if date_from:
            query = query.filter(
                ChannelMessage.created_at >= datetime.combine(date_from, time.min, zone)
            )
        if date_to:
            query = query.filter(
                ChannelMessage.created_at
                < datetime.combine(date_to + timedelta(days=1), time.min, zone)
            )
    if has_file:
        query = query.filter(
            exists().where(MessageAttachment.message_id == ChannelMessage.id)
        )
    return query.order_by(ChannelMessage.created_at.desc(), ChannelMessage.id.desc())


def hits(db: Session, *, user_id: UUID, rows: list[ChannelMessage]) -> list[SearchHit]:
    """Turn a page of matching messages into hits with each chat's title."""
    from .services import _build_messages, _user_mini, _users_map

    if not rows:
        return []
    messages = _build_messages(db, rows, viewer_id=user_id)
    channels = {
        c.id: c
        for c in db.query(Channel).filter(Channel.id.in_({m.channel_id for m in rows}))
    }
    dm_ids = [cid for cid, c in channels.items() if c.channel_type == ChannelType.dm]
    others = (
        dict(
            db.query(ChannelMember.channel_id, ChannelMember.user_id)
            .filter(
                ChannelMember.channel_id.in_(dm_ids), ChannelMember.user_id != user_id
            )
            .all()
        )
        if dm_ids
        else {}
    )
    users = _users_map(db, others.values())

    def title(c: Channel) -> str:
        if c.name:
            return c.name
        if c.id in others:
            mini = _user_mini(users.get(others[c.id]))
            if mini:
                return mini.full_name or mini.email or "Direct message"
        return "Direct message" if c.channel_type == ChannelType.dm else "Group chat"

    return [
        SearchHit(
            message=msg,
            channel_id=row.channel_id,
            channel_type=channels[row.channel_id].channel_type,
            channel_title=title(channels[row.channel_id]),
        )
        for row, msg in zip(rows, messages, strict=True)
    ]
