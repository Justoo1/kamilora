"""@mentions (ADR 0001 D15).

The composer sends the ids of the people it mentioned; only members of the
chat are kept (and never the author). A mention reaches the person's inbox —
even when they've muted the chat — until their read cursor for that chat or
thread passes it, so there's no second "read" state to keep in step. In a
thread reply it also subscribes them to the thread.
"""

from uuid import UUID

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, aliased

from core.cache import publish_to_user

from .models import (
    Channel,
    ChannelMember,
    ChannelMessage,
    MessageMention,
    ThreadFollow,
)
from .schemas import MentionInboxItem, UserMini


def record_mentions(
    db: Session, *, message: ChannelMessage, mention_ids: list[UUID]
) -> set[UUID]:
    """Store the valid mentions of ``message`` (caller's transaction) and
    return who they are."""
    wanted = set(mention_ids) - {message.author_id}
    if not wanted:
        return set()
    members = {
        uid
        for (uid,) in db.query(ChannelMember.user_id).filter(
            ChannelMember.channel_id == message.channel_id,
            ChannelMember.user_id.in_(wanted),
        )
    }
    for uid in members:
        db.add(
            MessageMention(
                company_id=message.company_id, message_id=message.id, user_id=uid
            )
        )
    return members


def notify(message: ChannelMessage, user_ids: set[UUID]) -> None:
    """Live ``mention`` event to each person mentioned (after commit)."""
    for uid in user_ids:
        publish_to_user(
            uid,
            "mention",
            {
                "channel_id": str(message.channel_id),
                "message_id": str(message.id),
                "thread_root_id": str(message.thread_root_id)
                if message.thread_root_id
                else None,
            },
        )


def mentions_for_messages(
    db: Session, message_ids: list[UUID]
) -> dict[UUID, list[UserMini]]:
    """Who each message on a page mentions, in one query (D13)."""
    from .services import _user_mini, _users_map

    out: dict[UUID, list[UserMini]] = {}
    if not message_ids:
        return out
    rows = (
        db.query(MessageMention.message_id, MessageMention.user_id)
        .filter(MessageMention.message_id.in_(message_ids))
        .all()
    )
    users = _users_map(db, [uid for _, uid in rows])
    for mid, uid in rows:
        mini = _user_mini(users.get(uid))
        if mini is not None:
            out.setdefault(mid, []).append(mini)
    return out


def unread_mentions(
    db: Session, *, user_id: UUID, company_id: UUID, limit: int = 50
) -> list[tuple[MentionInboxItem, bool]]:
    """Unread messages mentioning the user, newest first, each with whether
    the chat is muted (the inbox total counts only those — everything else is
    already counted by its chat or thread)."""
    from .services import _preview, _user_mini, _users_map

    follow = aliased(ThreadFollow)
    rows = (
        db.query(ChannelMessage, Channel, ChannelMember.is_muted)
        .join(MessageMention, MessageMention.message_id == ChannelMessage.id)
        .join(Channel, Channel.id == ChannelMessage.channel_id)
        .join(
            ChannelMember,
            and_(
                ChannelMember.channel_id == Channel.id,
                ChannelMember.user_id == user_id,
            ),
        )
        .outerjoin(
            follow,
            and_(
                follow.root_id == ChannelMessage.thread_root_id,
                follow.user_id == user_id,
            ),
        )
        .filter(
            MessageMention.user_id == user_id,
            Channel.company_id == company_id,
            ChannelMessage.deleted_at.is_(None),
            or_(
                # Top-level: unread until the chat's read cursor passes it.
                and_(
                    ChannelMessage.thread_root_id.is_(None),
                    or_(
                        ChannelMember.last_read_at.is_(None),
                        ChannelMessage.created_at > ChannelMember.last_read_at,
                    ),
                ),
                # Thread reply: until the thread's read cursor passes it.
                and_(
                    ChannelMessage.thread_root_id.isnot(None),
                    or_(
                        follow.last_read_at.is_(None),
                        ChannelMessage.created_at > follow.last_read_at,
                    ),
                ),
            ),
        )
        .order_by(ChannelMessage.created_at.desc())
        .limit(limit)
        .all()
    )
    users = _users_map(db, [m.author_id for m, _, _ in rows])
    return [
        (
            MentionInboxItem(
                message_id=m.id,
                channel_id=c.id,
                channel_name=c.name,
                channel_type=c.channel_type,
                thread_root_id=m.thread_root_id,
                author=_user_mini(users.get(m.author_id)),
                preview=_preview(m.body),
                created_at=m.created_at,
            ),
            bool(muted) and m.thread_root_id is None,
        )
        for m, c, muted in rows
    ]
