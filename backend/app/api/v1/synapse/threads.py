"""Threads (ADR 0001 D4): one level deep, Teams/Slack style.

A reply carries ``thread_root_id``; it stays out of the main timeline and out of
the channel's unread count. The root keeps ``thread_reply_count`` and
``thread_last_reply_at`` so the timeline shows "3 replies" without counting.
Followers (the starter, everyone who replies, and anyone who follows by hand)
get unread replies in their inbox, tracked by ``ThreadFollow.last_read_at``.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from .models import Channel, ChannelMember, ChannelMessage, ThreadFollow
from .schemas import ThreadInboxItem, ThreadResponse, ThreadSummary

THREAD_PAGE_SIZE = 50
FOLLOWED_THREADS_LIMIT = 50


def require_thread_root(
    db: Session, *, channel: Channel, root_id: UUID
) -> ChannelMessage:
    root = (
        db.query(ChannelMessage)
        .filter(ChannelMessage.id == root_id, ChannelMessage.channel_id == channel.id)
        .first()
    )
    if root is None:
        raise field_error("thread_root_id", "That message isn't in this conversation.")
    if root.thread_root_id is not None:
        raise field_error(
            "thread_root_id", "Replies can only start from a top-level message."
        )
    return root


def follow(
    db: Session, *, root: ChannelMessage, user_id: UUID, read_now: bool = False
) -> None:
    """Idempotent follow in the caller's transaction. ``ON CONFLICT DO NOTHING``
    so two people replying at once can't make each other's reply fail on the
    (root, user) unique key."""
    db.execute(
        pg_insert(ThreadFollow)
        .values(
            id=uuid4(), company_id=root.company_id, root_id=root.id, user_id=user_id
        )
        .on_conflict_do_nothing(constraint="uq_synapse_thread_follow")
    )
    if read_now:
        db.query(ThreadFollow).filter(
            ThreadFollow.root_id == root.id, ThreadFollow.user_id == user_id
        ).update(
            {ThreadFollow.last_read_at: datetime.now(UTC)}, synchronize_session=False
        )


def on_reply_posted(
    db: Session, *, root: ChannelMessage, reply: ChannelMessage
) -> None:
    """Bump the root's counters and auto-follow (D4). Same transaction as the reply."""
    db.query(ChannelMessage).filter(ChannelMessage.id == root.id).update(
        {
            ChannelMessage.thread_reply_count: ChannelMessage.thread_reply_count + 1,
            ChannelMessage.thread_last_reply_at: reply.created_at or datetime.now(UTC),
        },
        synchronize_session=False,
    )
    # Once per person: the starter replying in their own thread must not add a
    # second (unflushed) follow row for the same pair.
    if root.author_id is not None and root.author_id != reply.author_id:
        follow(db, root=root, user_id=root.author_id)
    follow(db, root=root, user_id=reply.author_id, read_now=True)


def followed_roots(db: Session, *, user_id: UUID, root_ids: list[UUID]) -> set[UUID]:
    if not root_ids:
        return set()
    return {
        rid
        for (rid,) in db.query(ThreadFollow.root_id).filter(
            ThreadFollow.user_id == user_id, ThreadFollow.root_id.in_(root_ids)
        )
    }


def list_thread(
    db: Session,
    *,
    channel_id: UUID,
    root_id: UUID,
    company_id: UUID,
    user_id: UUID,
    before: datetime | None = None,
    before_id: UUID | None = None,
    limit: int = THREAD_PAGE_SIZE,
) -> ThreadResponse:
    from .services import _assert_readable, _build_messages, _require_channel

    channel = _require_channel(db, channel_id, company_id)
    _assert_readable(db, channel, user_id)
    root = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.id == root_id,
            ChannelMessage.channel_id == channel.id,
            ChannelMessage.thread_root_id.is_(None),
        )
        .first()
    )
    if root is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Thread not found")
    q = db.query(ChannelMessage).filter(ChannelMessage.thread_root_id == root.id)
    if before is not None:
        key = tuple_(ChannelMessage.created_at, ChannelMessage.id)
        q = q.filter(
            key < tuple_(before, before_id)
            if before_id is not None
            else ChannelMessage.created_at < before
        )
    replies = (
        q.order_by(ChannelMessage.created_at.desc(), ChannelMessage.id.desc())
        .limit(limit + 1)
        .all()
    )
    has_older = len(replies) > limit
    replies = list(reversed(replies[:limit]))
    built = _build_messages(db, [root, *replies], viewer_id=user_id)
    following = bool(followed_roots(db, user_id=user_id, root_ids=[root.id]))
    return ThreadResponse(
        root=built[0], replies=built[1:], has_older=has_older, following=following
    )


def set_following(
    db: Session,
    *,
    channel_id: UUID,
    root_id: UUID,
    company_id: UUID,
    user_id: UUID,
    following: bool,
) -> None:
    from .services import _require_channel, _require_member

    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, user_id)
    root = require_thread_root(db, channel=channel, root_id=root_id)
    if following:
        follow(db, root=root, user_id=user_id, read_now=True)
    else:
        db.query(ThreadFollow).filter(
            ThreadFollow.root_id == root.id, ThreadFollow.user_id == user_id
        ).delete(synchronize_session=False)
    safe_commit(db)


def mark_thread_read(
    db: Session, *, channel_id: UUID, root_id: UUID, company_id: UUID, user_id: UUID
) -> None:
    from .services import _require_channel

    channel = _require_channel(db, channel_id, company_id)
    db.query(ThreadFollow).filter(
        ThreadFollow.root_id == root_id,
        ThreadFollow.user_id == user_id,
        ThreadFollow.root_id.in_(
            db.query(ChannelMessage.id).filter(ChannelMessage.channel_id == channel.id)
        ),
    ).update({ThreadFollow.last_read_at: datetime.now(UTC)}, synchronize_session=False)
    safe_commit(db)


def unread_threads(
    db: Session, *, user_id: UUID, company_id: UUID
) -> list[ThreadInboxItem]:
    """Followed threads with replies by others since the user last read them —
    one grouped query, whatever the number of threads followed (D13)."""
    from .services import _preview, _user_mini, _users_map

    reply = ChannelMessage
    rows = (
        db.query(ThreadFollow.root_id, func.count(reply.id))
        .join(reply, reply.thread_root_id == ThreadFollow.root_id)
        .join(
            ChannelMember,
            and_(
                ChannelMember.channel_id == reply.channel_id,
                ChannelMember.user_id == user_id,
            ),
        )
        .filter(
            ThreadFollow.user_id == user_id,
            ThreadFollow.company_id == company_id,
            or_(reply.author_id.is_(None), reply.author_id != user_id),
            reply.deleted_at.is_(None),
            or_(
                ThreadFollow.last_read_at.is_(None),
                reply.created_at > ThreadFollow.last_read_at,
            ),
        )
        .group_by(ThreadFollow.root_id)
        .all()
    )
    if not rows:
        return []
    counts = dict(rows)
    roots = (
        db.query(ChannelMessage, Channel)
        .join(Channel, Channel.id == ChannelMessage.channel_id)
        .filter(ChannelMessage.id.in_(list(counts)))
        .all()
    )
    users = _users_map(db, [m.author_id for m, _ in roots])
    items = [
        ThreadInboxItem(
            root_id=m.id,
            channel_id=c.id,
            channel_name=c.name,
            channel_type=c.channel_type,
            root_author=_user_mini(users.get(m.author_id)),
            root_preview=None if m.deleted_at else _preview(m.subject or m.body),
            unread_count=counts[m.id],
            last_reply_at=m.thread_last_reply_at,
        )
        for m, c in roots
    ]
    items.sort(
        key=lambda i: i.last_reply_at or datetime.min.replace(tzinfo=UTC), reverse=True
    )
    return items


def followed_threads(
    db: Session,
    *,
    user_id: UUID,
    company_id: UUID,
    limit: int = FOLLOWED_THREADS_LIMIT,
) -> list[ThreadSummary]:
    """Threads the user follows in chats they're still in, newest reply first,
    read or not — the top-bar chat list's "Thread" filter. A fixed number of
    queries whatever the number of threads (D13)."""
    from .services import _preview, _user_mini, _users_map

    root = ChannelMessage
    rows = (
        db.query(root, Channel)
        .join(ThreadFollow, ThreadFollow.root_id == root.id)
        .join(Channel, Channel.id == root.channel_id)
        .join(
            ChannelMember,
            and_(
                ChannelMember.channel_id == Channel.id,
                ChannelMember.user_id == user_id,
            ),
        )
        .filter(
            ThreadFollow.user_id == user_id,
            ThreadFollow.company_id == company_id,
            Channel.company_id == company_id,
            root.thread_reply_count > 0,
        )
        .order_by(root.thread_last_reply_at.desc().nulls_last(), root.id.desc())
        .limit(limit)
        .all()
    )
    if not rows:
        return []
    root_ids = [m.id for m, _ in rows]

    reply = ChannelMessage
    last_replies = {
        r.thread_root_id: r
        for r in db.query(reply)
        .filter(reply.thread_root_id.in_(root_ids), reply.deleted_at.is_(None))
        .distinct(reply.thread_root_id)
        .order_by(reply.thread_root_id, reply.created_at.desc())
    }
    unread = dict(
        db.query(reply.thread_root_id, func.count(reply.id))
        .join(
            ThreadFollow,
            and_(
                ThreadFollow.root_id == reply.thread_root_id,
                ThreadFollow.user_id == user_id,
            ),
        )
        .filter(
            reply.thread_root_id.in_(root_ids),
            or_(reply.author_id.is_(None), reply.author_id != user_id),
            reply.deleted_at.is_(None),
            or_(
                ThreadFollow.last_read_at.is_(None),
                reply.created_at > ThreadFollow.last_read_at,
            ),
        )
        .group_by(reply.thread_root_id)
        .all()
    )
    users = _users_map(
        db,
        [m.author_id for m, _ in rows] + [r.author_id for r in last_replies.values()],
    )
    items = []
    for m, c in rows:
        last = last_replies.get(m.id)
        items.append(
            ThreadSummary(
                root_id=m.id,
                channel_id=c.id,
                channel_name=c.name,
                channel_type=c.channel_type,
                root_author=_user_mini(users.get(m.author_id)),
                root_preview=None if m.deleted_at else _preview(m.subject or m.body),
                reply_count=m.thread_reply_count or 0,
                last_reply=_preview(last.body) if last else None,
                last_reply_author=_user_mini(users.get(last.author_id))
                if last and last.author_id
                else None,
                last_reply_at=m.thread_last_reply_at,
                unread_count=unread.get(m.id, 0),
            )
        )
    return items
