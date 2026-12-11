"""Channel posts — Teams' "Posts" features on top of Synapse's threads (ADR 0001
D4/D7 amendment, 2026-11-23).

- A top-level message in a named channel may carry a subject; an announcement
  is a post shown under a headline banner and always has one. Thread replies,
  DMs and group chats carry neither.
- Moderation: a channel admin can let only admins start new posts. Everyone can
  still reply in a thread. System posts from modules (D10) never pass through
  here, so a moderated channel still gets its feeds.
- Layout: chat bubbles or one card per post. In the Posts layout every post
  carries its latest replies so the card shows them without another request.
- Channel admins can make other members admins (Teams' moderators). The admins
  a record's team names (D11) keep the role while they're on that team.
"""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from core.cache import publish_to_user
from core.db import safe_commit
from core.validators import field_error

from .constants import POST_PREVIEW_REPLIES
from .linked_channels import record_team_admins
from .models import (
    Channel,
    ChannelLayout,
    ChannelMember,
    ChannelMessage,
    ChannelType,
    PostingPolicy,
)
from .schemas import ChannelSettingsUpdate, ThreadReplyPreview

NOT_ALLOWED_TO_POST = (
    "Only channel admins can start a new post in this channel. "
    "You can still reply in a thread."
)


def can_start_post(channel: Channel, member: ChannelMember | None) -> bool:
    """May this member start a new top-level post? Moderation applies to named
    channels only; a DM or group chat has no such setting."""
    if member is None:
        return False
    if channel.channel_type != ChannelType.channel:
        return True
    return channel.posting_policy != PostingPolicy.admins or bool(member.is_admin)


def check_new_message(
    channel: Channel,
    member: ChannelMember,
    *,
    top_level: bool,
    subject: str | None,
    is_announcement: bool,
) -> None:
    """Refuse a subject/announcement where it doesn't belong, and a new post
    from a member a moderated channel doesn't let start one."""
    if subject or is_announcement:
        if channel.channel_type != ChannelType.channel:
            raise field_error("subject", "Only a post in a channel can have a subject.")
        if not top_level:
            raise field_error("subject", "A reply in a thread can't have a subject.")
    if top_level and not can_start_post(channel, member):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED_TO_POST)


def check_subject_edit(message: ChannelMessage, channel: Channel, subject) -> None:
    """A subject can be changed or cleared on a channel post, but an
    announcement keeps one."""
    if subject and (
        channel.channel_type != ChannelType.channel
        or message.thread_root_id is not None
    ):
        raise field_error("subject", "Only a post in a channel can have a subject.")
    if not subject and message.is_announcement:
        raise field_error("subject", "An announcement needs a subject.")


def recent_replies(
    db: Session, root_ids: list[UUID]
) -> dict[UUID, list[ThreadReplyPreview]]:
    """The latest few replies of each root, oldest first, in one query."""
    if not root_ids:
        return {}
    # Local import: services imports this module.
    from .services import _preview, _user_mini, _users_map

    ranked = (
        db.query(
            ChannelMessage,
            func.row_number()
            .over(
                partition_by=ChannelMessage.thread_root_id,
                order_by=(ChannelMessage.created_at.desc(), ChannelMessage.id.desc()),
            )
            .label("rank"),
        )
        .filter(ChannelMessage.thread_root_id.in_(root_ids))
        .subquery()
    )
    reply = aliased(ChannelMessage, ranked)
    rows = (
        db.query(reply)
        .filter(ranked.c.rank <= POST_PREVIEW_REPLIES)
        .order_by(reply.created_at.asc(), reply.id.asc())
        .all()
    )
    users = _users_map(db, [r.author_id for r in rows])
    out: dict[UUID, list[ThreadReplyPreview]] = {}
    for r in rows:
        deleted = r.deleted_at is not None
        out.setdefault(r.thread_root_id, []).append(
            ThreadReplyPreview(
                id=r.id,
                author=_user_mini(users.get(r.author_id)),
                snippet=None if deleted else _preview(r.body, 280),
                is_deleted=deleted,
                created_at=r.created_at,
            )
        )
    return out


def posts_layout_roots(db: Session, messages: list[ChannelMessage]) -> list[UUID]:
    """Of these messages, the roots with replies in a Posts-layout channel."""
    with_replies = [m for m in messages if m.thread_reply_count]
    if not with_replies:
        return []
    channel_ids = {m.channel_id for m in with_replies}
    posts_channels = {
        cid
        for (cid,) in db.query(Channel.id).filter(
            Channel.id.in_(channel_ids), Channel.layout == ChannelLayout.posts
        )
    }
    return [m.id for m in with_replies if m.channel_id in posts_channels]


def _broadcast_channel_updated(db: Session, channel: Channel, actor_id: UUID) -> None:
    """Members with the chat open re-read it (settings or admins changed)."""
    payload = {"channel_id": str(channel.id)}
    for (uid,) in db.query(ChannelMember.user_id).filter(
        ChannelMember.channel_id == channel.id
    ):
        if uid != actor_id:
            publish_to_user(uid, "channel_updated", payload)


def update_settings(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    data: ChannelSettingsUpdate,
):
    from .services import _require_channel, _require_member, get_channel

    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, user_id)
    if channel.channel_type != ChannelType.channel:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Only a channel has these settings, not a direct or group chat.",
        )
    if not member.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only channel admins can change its settings."
        )
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    changed = False
    for field, value in changes.items():
        if getattr(channel, field) != value:
            setattr(channel, field, value)
            changed = True
    if changed:
        safe_commit(db)
        _broadcast_channel_updated(db, channel, user_id)
    return get_channel(
        db, channel_id=channel.id, user_id=user_id, company_id=company_id
    )


def set_member_admin(
    db: Session,
    *,
    channel_id: UUID,
    actor_id: UUID,
    target_user_id: UUID,
    company_id: UUID,
    is_admin: bool,
):
    from .services import _membership, _require_channel, _require_member, get_channel

    channel = _require_channel(db, channel_id, company_id)
    actor = _require_member(db, channel, actor_id)
    if channel.channel_type == ChannelType.dm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A direct chat has no admins.")
    if not actor.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only channel admins can change who is admin."
        )
    target = _membership(db, channel.id, target_user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This person isn't a member.")
    if bool(target.is_admin) == is_admin:
        return get_channel(
            db, channel_id=channel.id, user_id=actor_id, company_id=company_id
        )
    if not is_admin:
        if target.managed and target_user_id in record_team_admins(db, channel):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This person administers the chat through the record's team. "
                "Change the team on the record instead.",
            )
        admins = (
            db.query(func.count(ChannelMember.id))
            .filter(
                ChannelMember.channel_id == channel.id,
                ChannelMember.is_admin.is_(True),
            )
            .scalar()
        )
        if admins <= 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A channel needs at least one admin. Make someone else an admin first.",
            )
    target.is_admin = is_admin
    safe_commit(db)
    _broadcast_channel_updated(db, channel, actor_id)
    return get_channel(
        db, channel_id=channel.id, user_id=actor_id, company_id=company_id
    )
