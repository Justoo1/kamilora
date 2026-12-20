"""Business logic for the Synapse messaging app.

Access model: a user can read/post in a channel they are a member of. Public
(non-private) channels of type ``channel`` are discoverable and joinable; DMs and
groups require membership. Every realtime side effect (a new message, a read
receipt) is published to the recipients' per-user Redis channel via
``publish_to_user`` and forwarded over SSE.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_, tuple_
from sqlalchemy.orm import Session, joinedload

from api.v1.company.services import get_company, installed_apps_for
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User
from core.cache import get_online_user_ids, publish_to_user
from core.db import safe_commit
from core.search import ilike_any
from core.storage import delete_stored
from core.validators import field_error

from .attachments import (
    attachments_for_messages,
    bind_attachments,
    storage_keys_for_channel,
)
from .legal_hold import hold_info
from .linked_channels import linked_info
from .mentions import mentions_for_messages, record_mentions, unread_mentions
from .mentions import notify as notify_mentions
from .models import (
    Channel,
    ChannelInvite,
    ChannelInviteStatus,
    ChannelMember,
    ChannelMessage,
    ChannelType,
    MessageKind,
    MessageRecordRef,
    RevisionKind,
)
from .posts import (
    NOT_ALLOWED_TO_POST,
    can_start_post,
    check_new_message,
    check_subject_edit,
    posts_layout_roots,
    recent_replies,
)
from .reactions import reaction_summaries
from .record_links import extract_refs
from .revisions import record_revision
from .schemas import (
    AdminSettingsResponse,
    AdminSettingsUpdate,
    AttachmentResponse,
    ChannelCreate,
    ChannelDetail,
    ChannelInviteItem,
    ChannelMemberInfo,
    ChannelMessageResponse,
    ChannelSummary,
    ChatterNotificationItem,
    InboxItem,
    InboxResponse,
    MessageCreate,
    PendingInviteInfo,
    PresenceResponse,
    ReactionSummary,
    RecordRef,
    ReminderSettingsResponse,
    ReplyPreview,
    RetentionSettingsResponse,
    ShareCheckResponse,
    ThreadInfo,
    ThreadReplyPreview,
    UserMini,
)
from .threads import follow as follow_thread
from .threads import (
    followed_roots,
    on_reply_posted,
    require_thread_root,
    unread_threads,
)

_MIN_DT = datetime.min.replace(tzinfo=UTC)


# ── Small helpers ─────────────────────────────────────────────────────────────


def _preview(text: str | None, length: int = 140) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    return text if len(text) <= length else text[: length - 1] + "…"


def _user_mini(user: User | None) -> UserMini | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return UserMini(
        id=user.id,
        full_name=(profile.full_name if profile else None) or user.email,
        email=user.email,
        picture=profile.picture if profile else None,
    )


def _users_map(db: Session, ids) -> dict[UUID, User]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    users = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(wanted))
        .all()
    )
    return {u.id: u for u in users}


def _membership(db: Session, channel_id: UUID, user_id: UUID) -> ChannelMember | None:
    return (
        db.query(ChannelMember)
        .filter(
            ChannelMember.channel_id == channel_id,
            ChannelMember.user_id == user_id,
        )
        .first()
    )


def _require_channel(db: Session, channel_id: UUID, company_id: UUID) -> Channel:
    channel = (
        db.query(Channel)
        .filter(Channel.id == channel_id, Channel.company_id == company_id)
        .first()
    )
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    return channel


def _require_member(db: Session, channel: Channel, user_id: UUID) -> ChannelMember:
    member = _membership(db, channel.id, user_id)
    if member is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You are not a member of this channel"
        )
    return member


def _assert_readable(
    db: Session, channel: Channel, user_id: UUID
) -> ChannelMember | None:
    """Members can always read; non-members only public named channels."""
    member = _membership(db, channel.id, user_id)
    if member is None and (
        channel.is_private or channel.channel_type != ChannelType.channel
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You do not have access to this channel"
        )
    return member


@dataclass
class _ChannelStats:
    member_count: int = 0
    unread_count: int = 0
    last: ChannelMessage | None = None
    counterpart_id: UUID | None = None


def _channel_stats(
    db: Session,
    channels: list[Channel],
    user_id: UUID,
    member_by_channel: dict[UUID, ChannelMember],
) -> dict[UUID, _ChannelStats]:
    """Member counts, last message, unread count and DM counterpart for many
    channels in a fixed number of queries (D13) — never one round per channel,
    which is what made the inbox badge and the chat list scale with the number
    of conversations a user is in."""
    ids = [c.id for c in channels]
    stats = {cid: _ChannelStats() for cid in ids}
    if not ids:
        return stats

    for cid, count in (
        db.query(ChannelMember.channel_id, func.count(ChannelMember.id))
        .filter(ChannelMember.channel_id.in_(ids))
        .group_by(ChannelMember.channel_id)
    ):
        stats[cid].member_count = count

    # Postgres DISTINCT ON walks ix_synapse_messages_channel_created once per
    # channel and keeps the newest row.
    for last in (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.channel_id.in_(ids),
            ChannelMessage.thread_root_id.is_(None),
        )
        .distinct(ChannelMessage.channel_id)
        .order_by(ChannelMessage.channel_id, ChannelMessage.created_at.desc())
    ):
        stats[last.channel_id].last = last

    joined = [cid for cid in ids if cid in member_by_channel]
    if joined:
        unread_rows = (
            db.query(ChannelMember.channel_id, func.count(ChannelMessage.id))
            .join(ChannelMessage, ChannelMessage.channel_id == ChannelMember.channel_id)
            .filter(
                ChannelMember.user_id == user_id,
                ChannelMember.channel_id.in_(joined),
                # System posts have no author and still count as unread (D10).
                or_(
                    ChannelMessage.author_id.is_(None),
                    ChannelMessage.author_id != user_id,
                ),
                # Thread replies count in the thread's own unread, not here (D4).
                ChannelMessage.thread_root_id.is_(None),
                or_(
                    ChannelMember.last_read_at.is_(None),
                    ChannelMessage.created_at > ChannelMember.last_read_at,
                ),
            )
            .group_by(ChannelMember.channel_id)
        )
        for cid, count in unread_rows:
            stats[cid].unread_count = count

    dm_ids = [c.id for c in channels if c.channel_type == ChannelType.dm]
    if dm_ids:
        for cid, other_id in db.query(
            ChannelMember.channel_id, ChannelMember.user_id
        ).filter(
            ChannelMember.channel_id.in_(dm_ids),
            ChannelMember.user_id != user_id,
        ):
            stats[cid].counterpart_id = other_id
    return stats


def _summary_from_stats(
    channel: Channel,
    st: _ChannelStats,
    users: dict[UUID, User],
    member: ChannelMember | None = None,
) -> ChannelSummary:
    return ChannelSummary(
        is_muted=bool(member and member.is_muted),
        is_pinned=bool(member and member.pinned_at),
        has_draft=bool(member and member.draft_body),
        id=channel.id,
        name=channel.name,
        channel_type=channel.channel_type,
        is_private=channel.is_private,
        description=channel.description,
        member_count=st.member_count,
        unread_count=st.unread_count,
        last_message=_preview(st.last.body) if st.last else None,
        last_author=_user_mini(users.get(st.last.author_id))
        if st.last and st.last.author_id
        else None,
        last_activity_at=(st.last.created_at if st.last else channel.created_at),
        counterpart=_user_mini(users.get(st.counterpart_id))
        if st.counterpart_id
        else None,
    )


def _channel_summaries(
    db: Session,
    channels: list[Channel],
    user_id: UUID,
    member_by_channel: dict[UUID, ChannelMember],
) -> list[ChannelSummary]:
    stats = _channel_stats(db, channels, user_id, member_by_channel)
    users = _users_map(
        db,
        [st.counterpart_id for st in stats.values()]
        + [st.last.author_id for st in stats.values() if st.last],
    )
    return [
        _summary_from_stats(c, stats[c.id], users, member_by_channel.get(c.id))
        for c in channels
    ]


def _message_response(
    message: ChannelMessage,
    users: dict[UUID, User],
    reply_previews: dict[UUID, ReplyPreview] | None = None,
    attachments: dict[UUID, list[AttachmentResponse]] | None = None,
    reactions: dict[UUID, list[ReactionSummary]] | None = None,
    followed: set[UUID] | None = None,
    refs: dict[UUID, list[RecordRef]] | None = None,
    mentioned: dict[UUID, list[UserMini]] | None = None,
    recent: dict[UUID, list[ThreadReplyPreview]] | None = None,
) -> ChannelMessageResponse:
    deleted = message.deleted_at is not None
    reply_to = None
    if message.reply_to_id and reply_previews:
        reply_to = reply_previews.get(message.reply_to_id)
    thread = None
    if message.thread_reply_count:
        thread = ThreadInfo(
            reply_count=message.thread_reply_count,
            last_reply_at=message.thread_last_reply_at,
            following=(message.id in followed) if followed is not None else None,
            recent_replies=(recent or {}).get(message.id, []),
        )
    return ChannelMessageResponse(
        id=message.id,
        channel_id=message.channel_id,
        author=_user_mini(users.get(message.author_id)),
        body=None if deleted else message.body,
        reply_to_id=message.reply_to_id,
        reply_to=reply_to,
        edited_at=message.edited_at,
        deleted_at=message.deleted_at,
        created_at=message.created_at,
        # A deleted message shows no files or reactions (they stay stored, D1).
        attachments=[] if deleted else (attachments or {}).get(message.id, []),
        reactions=[] if deleted else (reactions or {}).get(message.id, []),
        thread_root_id=message.thread_root_id,
        thread=thread,
        pinned_at=message.pinned_at,
        pinned_by=_user_mini(users.get(message.pinned_by))
        if message.pinned_by
        else None,
        kind=message.kind or MessageKind.user,
        source_app=message.source_app,
        record_refs=[] if deleted else (refs or {}).get(message.id, []),
        mentions=[] if deleted else (mentioned or {}).get(message.id, []),
        subject=None if deleted else message.subject,
        is_announcement=bool(message.is_announcement),
    )


def _build_messages(
    db: Session, messages: list[ChannelMessage], *, viewer_id: UUID | None = None
) -> list[ChannelMessageResponse]:
    """Responses for a page of messages. Authors, quoted replies, attachments,
    reactions and thread-follow state each load in one query for the whole
    page — never per message (D13)."""
    if not messages:
        return []
    umap = _users_map(
        db, [m.author_id for m in messages] + [m.pinned_by for m in messages]
    )
    previews = _build_reply_previews(db, messages, umap)
    live = [m.id for m in messages if m.deleted_at is None]
    files = attachments_for_messages(db, live)
    reacts = reaction_summaries(db, live)
    followed = (
        followed_roots(
            db,
            user_id=viewer_id,
            root_ids=[m.id for m in messages if m.thread_reply_count],
        )
        if viewer_id is not None
        else None
    )
    refs: dict[UUID, list[RecordRef]] = {}
    if live:
        for mid, res_model, res_id in (
            db.query(
                MessageRecordRef.message_id,
                MessageRecordRef.res_model,
                MessageRecordRef.res_id,
            )
            .filter(MessageRecordRef.message_id.in_(live))
            .order_by(MessageRecordRef.created_at.asc(), MessageRecordRef.id.asc())
        ):
            refs.setdefault(mid, []).append(
                RecordRef(res_model=res_model, res_id=res_id)
            )
    mentioned = mentions_for_messages(db, live)
    # Posts layout: each post shows its latest replies under it.
    recent = recent_replies(db, posts_layout_roots(db, messages))
    return [
        _message_response(
            m, umap, previews, files, reacts, followed, refs, mentioned, recent
        )
        for m in messages
    ]


def _store_refs(db: Session, message: ChannelMessage) -> None:
    """(Re)write the record links a message's text names (D9)."""
    db.query(MessageRecordRef).filter(MessageRecordRef.message_id == message.id).delete(
        synchronize_session=False
    )
    for res_model, res_id in extract_refs(
        db, company_id=message.company_id, body=message.body
    ):
        db.add(
            MessageRecordRef(
                company_id=message.company_id,
                message_id=message.id,
                res_model=res_model,
                res_id=res_id,
            )
        )


def _build_reply_previews(
    db: Session, messages: list[ChannelMessage], users: dict[UUID, User]
) -> dict[UUID, ReplyPreview]:
    """Batch-load the messages referenced by reply_to_id into preview objects."""
    target_ids = {m.reply_to_id for m in messages if m.reply_to_id}
    if not target_ids:
        return {}
    targets = db.query(ChannelMessage).filter(ChannelMessage.id.in_(target_ids)).all()
    extra_authors = _users_map(db, [t.author_id for t in targets])
    previews: dict[UUID, ReplyPreview] = {}
    for t in targets:
        author = users.get(t.author_id) or extra_authors.get(t.author_id)
        mini = _user_mini(author)
        previews[t.id] = ReplyPreview(
            id=t.id,
            author_name=(mini.full_name if mini else None),
            snippet=None if t.deleted_at else _preview(t.body, 80),
            is_deleted=t.deleted_at is not None,
        )
    return previews


def _channel_summary(
    db: Session, channel: Channel, member: ChannelMember | None, user_id: UUID
) -> ChannelSummary:
    members = {channel.id: member} if member is not None else {}
    return _channel_summaries(db, [channel], user_id, members)[0]


def _broadcast_raw(
    db: Session,
    channel: Channel,
    event_type: str,
    payload: dict,
    *,
    exclude_user_id: UUID | None,
) -> None:
    """Publish ``payload`` to every member of ``channel`` except one."""
    member_ids = (
        db.query(ChannelMember.user_id)
        .filter(ChannelMember.channel_id == channel.id)
        .all()
    )
    for (uid,) in member_ids:
        if uid == exclude_user_id:
            continue
        publish_to_user(uid, event_type, payload)


def _broadcast_event(
    db: Session,
    channel: Channel,
    event_type: str,
    response: ChannelMessageResponse,
    *,
    exclude_user_id: UUID,
) -> None:
    payload = response.model_dump(mode="json")
    payload["channel_type"] = channel.channel_type.value
    _broadcast_raw(db, channel, event_type, payload, exclude_user_id=exclude_user_id)


def _broadcast_message(
    db: Session,
    channel: Channel,
    response: ChannelMessageResponse,
    *,
    exclude_user_id: UUID,
) -> None:
    _broadcast_event(db, channel, "message", response, exclude_user_id=exclude_user_id)


def broadcast_purge(db: Session, *, channel_id: UUID, message_ids: list[UUID]) -> None:
    """Tell every member of a channel that these (now hard-deleted) messages are
    gone. Unlike ``message_deleted`` this carries no message payload — the rows
    no longer exist to fetch/patch with, so clients must remove them by id.
    Called by the retention-purge Celery task, not from request handling.
    """
    member_ids = (
        db.query(ChannelMember.user_id)
        .filter(ChannelMember.channel_id == channel_id)
        .all()
    )
    payload = {
        "channel_id": str(channel_id),
        "message_ids": [str(m) for m in message_ids],
    }
    for (uid,) in member_ids:
        publish_to_user(uid, "messages_purged", payload)


# ── Channels ──────────────────────────────────────────────────────────────────


def list_channels(
    db: Session, *, user_id: UUID, company_id: UUID, discover: bool = False
) -> list[ChannelSummary]:
    if discover:
        joined = db.query(ChannelMember.channel_id).filter(
            ChannelMember.user_id == user_id
        )
        channels = (
            db.query(Channel)
            .filter(
                Channel.company_id == company_id,
                Channel.channel_type == ChannelType.channel,
                Channel.is_private.is_(False),
                ~Channel.id.in_(joined),
            )
            .order_by(Channel.name.asc())
            .all()
        )
        return _channel_summaries(db, channels, user_id, {})

    rows = (
        db.query(ChannelMember, Channel)
        .join(Channel, Channel.id == ChannelMember.channel_id)
        .filter(ChannelMember.user_id == user_id, Channel.company_id == company_id)
        .all()
    )
    summaries = _channel_summaries(
        db, [c for _, c in rows], user_id, {c.id: m for m, c in rows}
    )
    # Pinned chats first (D6), then most recent activity.
    summaries.sort(key=lambda s: s.last_activity_at or _MIN_DT, reverse=True)
    summaries.sort(key=lambda s: not s.is_pinned)
    return summaries


def get_channel(
    db: Session, *, channel_id: UUID, user_id: UUID, company_id: UUID
) -> ChannelDetail:
    channel = _require_channel(db, channel_id, company_id)
    member = _assert_readable(db, channel, user_id)
    members = (
        db.query(ChannelMember).filter(ChannelMember.channel_id == channel.id).all()
    )
    invites = (
        db.query(ChannelInvite)
        .filter(
            ChannelInvite.channel_id == channel.id,
            ChannelInvite.status == ChannelInviteStatus.pending,
        )
        .order_by(ChannelInvite.updated_at.desc(), ChannelInvite.id.desc())
        .all()
        if member is not None  # only members see who's been invited
        else []
    )
    umap = _users_map(
        db,
        [m.user_id for m in members]
        + [channel.legal_hold_by]
        + [i.invited_user_id for i in invites]
        + [i.invited_by for i in invites],
    )
    member_infos = []
    for m in members:
        mini = _user_mini(umap.get(m.user_id))
        member_infos.append(
            ChannelMemberInfo(
                id=m.user_id,
                full_name=mini.full_name if mini else None,
                email=mini.email if mini else None,
                picture=mini.picture if mini else None,
                is_admin=m.is_admin,
                managed=bool(m.managed),
            )
        )
    summary = _channel_summary(db, channel, member, user_id)
    return ChannelDetail(
        **summary.model_dump(),
        members=member_infos,
        is_member=member is not None,
        legal_hold=hold_info(channel, umap),
        draft_body=member.draft_body if member is not None else None,
        linked=linked_info(channel),
        pending_invites=[
            PendingInviteInfo(
                invite_id=i.id,
                user=mini,
                invited_by=_user_mini(umap.get(i.invited_by)),
                invited_at=i.updated_at or i.created_at,
            )
            for i in invites
            if (mini := _user_mini(umap.get(i.invited_user_id))) is not None
        ],
        last_read_at=member.last_read_at if member is not None else None,
        posting_policy=channel.posting_policy,
        layout=channel.layout,
        can_post=can_start_post(channel, member),
    )


def create_channel(
    db: Session, data: ChannelCreate, *, user_id: UUID, company_id: UUID
) -> ChannelDetail:
    channel = Channel(
        name=data.name,
        channel_type=ChannelType.channel,
        is_private=data.is_private,
        description=data.description,
        created_by=user_id,
        company_id=company_id,
    )
    db.add(channel)
    db.flush()

    valid_ids = {
        uid
        for (uid,) in db.query(User.id).filter(
            User.id.in_(set(data.member_ids)),
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    }
    valid_ids.add(user_id)  # creator is always a member
    for uid in valid_ids:
        db.add(
            ChannelMember(
                channel_id=channel.id,
                user_id=uid,
                is_admin=(uid == user_id),
                company_id=company_id,
            )
        )
    safe_commit(db)
    return get_channel(
        db, channel_id=channel.id, user_id=user_id, company_id=company_id
    )


def get_or_create_dm(
    db: Session, *, user_id: UUID, other_user_id: UUID, company_id: UUID
) -> ChannelDetail:
    if other_user_id == user_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Cannot start a direct message with yourself",
        )
    other = (
        db.query(User)
        .filter(
            User.id == other_user_id,
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
        .first()
    )
    if other is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    my_channels = db.query(ChannelMember.channel_id).filter(
        ChannelMember.user_id == user_id
    )
    existing = (
        db.query(Channel)
        .join(ChannelMember, ChannelMember.channel_id == Channel.id)
        .filter(
            Channel.channel_type == ChannelType.dm,
            Channel.company_id == company_id,
            ChannelMember.user_id == other_user_id,
            Channel.id.in_(my_channels),
        )
        .first()
    )
    if existing is not None:
        return get_channel(
            db, channel_id=existing.id, user_id=user_id, company_id=company_id
        )

    channel = Channel(
        channel_type=ChannelType.dm,
        is_private=True,
        created_by=user_id,
        company_id=company_id,
    )
    db.add(channel)
    db.flush()
    db.add(ChannelMember(channel_id=channel.id, user_id=user_id, company_id=company_id))
    db.add(
        ChannelMember(
            channel_id=channel.id, user_id=other_user_id, company_id=company_id
        )
    )
    safe_commit(db)
    return get_channel(
        db, channel_id=channel.id, user_id=user_id, company_id=company_id
    )


def delete_channel(
    db: Session,
    *,
    channel_id: UUID,
    actor_id: UUID,
    company_id: UUID,
) -> None:
    channel = _require_channel(db, channel_id, company_id)
    if channel.channel_type == ChannelType.dm:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Cannot delete a direct message"
        )
    member = _require_member(db, channel, actor_id)
    if not member.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only channel admins can delete this channel"
        )
    if channel.legal_hold_at is not None:
        # Deleting cascades to every message — that would defeat the hold.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This channel is on legal hold and can't be deleted. "
            "A Synapse administrator must release the hold first.",
        )
    stored = storage_keys_for_channel(db, channel.id)
    db.delete(channel)
    safe_commit(db)
    for backend, key in stored:  # rows are gone; remove the bytes too
        delete_stored(backend, key)


# ── Membership ────────────────────────────────────────────────────────────────


def join_channel(
    db: Session, *, channel_id: UUID, user_id: UUID, company_id: UUID
) -> ChannelDetail:
    channel = _require_channel(db, channel_id, company_id)
    if channel.is_private or channel.channel_type != ChannelType.channel:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This channel is private")
    if _membership(db, channel.id, user_id) is None:
        db.add(
            ChannelMember(channel_id=channel.id, user_id=user_id, company_id=company_id)
        )
        safe_commit(db)
    return get_channel(
        db, channel_id=channel.id, user_id=user_id, company_id=company_id
    )


def add_members(
    db: Session,
    *,
    channel_id: UUID,
    actor_id: UUID,
    company_id: UUID,
    user_ids: list[UUID],
) -> ChannelDetail:
    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, actor_id)
    if channel.channel_type == ChannelType.dm:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Cannot add members to a direct message",
        )
    existing = {
        m.user_id
        for m in db.query(ChannelMember).filter(ChannelMember.channel_id == channel.id)
    }
    valid_ids = {
        uid
        for (uid,) in db.query(User.id).filter(
            User.id.in_(set(user_ids)),
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    }
    for uid in valid_ids - existing:
        db.add(ChannelMember(channel_id=channel.id, user_id=uid, company_id=company_id))
    safe_commit(db)
    return get_channel(
        db, channel_id=channel.id, user_id=actor_id, company_id=company_id
    )


def remove_member(
    db: Session,
    *,
    channel_id: UUID,
    actor_id: UUID,
    target_user_id: UUID,
    company_id: UUID,
) -> None:
    channel = _require_channel(db, channel_id, company_id)
    actor = _require_member(db, channel, actor_id)
    if target_user_id != actor_id and not actor.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only channel admins can remove other members",
        )
    target = _membership(db, channel.id, target_user_id)
    if target is not None and target.managed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This person is on the record's team, so the chat follows the record. "
            "Change the team on the record instead.",
        )
    if target is not None:
        db.delete(target)
        safe_commit(db)


# ── Invites ────────────────────────────────────────────────────────────────────


def invite_users(
    db: Session,
    *,
    channel_id: UUID,
    actor_id: UUID,
    company_id: UUID,
    user_ids: list[UUID],
) -> ChannelDetail:
    """Invite users to a channel/group. Creates (or re-arms) a pending invite that
    appears in each invitee's inbox; they join by accepting it."""
    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, actor_id)
    if channel.channel_type == ChannelType.dm:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Cannot invite people to a DM"
        )
    existing_members = {
        m.user_id
        for m in db.query(ChannelMember).filter(ChannelMember.channel_id == channel.id)
    }
    valid_ids = {
        uid
        for (uid,) in db.query(User.id).filter(
            User.id.in_(set(user_ids)),
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    }
    channel_name = channel.name
    for uid in valid_ids:
        if uid == actor_id or uid in existing_members:
            continue
        invite = (
            db.query(ChannelInvite)
            .filter(
                ChannelInvite.channel_id == channel.id,
                ChannelInvite.invited_user_id == uid,
            )
            .first()
        )
        if invite is not None and invite.status == ChannelInviteStatus.pending:
            continue  # already invited and waiting — don't notify them twice
        if invite is None:
            invite = ChannelInvite(
                channel_id=channel.id,
                invited_user_id=uid,
                invited_by=actor_id,
                status=ChannelInviteStatus.pending,
                company_id=company_id,
            )
            db.add(invite)
        else:
            invite.status = ChannelInviteStatus.pending
            invite.invited_by = actor_id
        publish_to_user(
            uid,
            "invite",
            {"channel_id": str(channel.id), "channel_name": channel_name},
        )
    safe_commit(db)
    return get_channel(
        db, channel_id=channel.id, user_id=actor_id, company_id=company_id
    )


def cancel_invite(
    db: Session, *, channel_id: UUID, invite_id: UUID, actor_id: UUID, company_id: UUID
) -> ChannelDetail:
    """Withdraw a pending invite. The person who sent it, or a channel admin."""
    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, actor_id)
    invite = (
        db.query(ChannelInvite)
        .filter(
            ChannelInvite.id == invite_id,
            ChannelInvite.channel_id == channel.id,
            ChannelInvite.status == ChannelInviteStatus.pending,
        )
        .first()
    )
    if invite is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "That invite was already accepted, declined or cancelled.",
        )
    if invite.invited_by != actor_id and not member.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the person who sent this invite or a channel admin can cancel it.",
        )
    invitee = invite.invited_user_id
    db.delete(invite)
    safe_commit(db)
    # The invite leaves the invitee's inbox straight away.
    publish_to_user(
        invitee, "invite", {"channel_id": str(channel.id), "cancelled": True}
    )
    return get_channel(
        db, channel_id=channel.id, user_id=actor_id, company_id=company_id
    )


def list_pending_invites(
    db: Session, *, user_id: UUID, company_id: UUID
) -> list[ChannelInviteItem]:
    invites = (
        db.query(ChannelInvite)
        .filter(
            ChannelInvite.invited_user_id == user_id,
            ChannelInvite.status == ChannelInviteStatus.pending,
            ChannelInvite.company_id == company_id,
        )
        .order_by(ChannelInvite.created_at.desc())
        .all()
    )
    if not invites:
        return []
    inviter_map = _users_map(db, [i.invited_by for i in invites])
    channel_ids = [i.channel_id for i in invites]
    channels = {
        c.id: c
        for c in db.query(Channel).filter(
            Channel.id.in_(channel_ids), Channel.company_id == company_id
        )
    }
    member_counts = dict(
        db.query(ChannelMember.channel_id, func.count(ChannelMember.id))
        .filter(ChannelMember.channel_id.in_(channel_ids))
        .group_by(ChannelMember.channel_id)
        .all()
    )
    items: list[ChannelInviteItem] = []
    for inv in invites:
        channel = channels.get(inv.channel_id)
        if channel is None:
            continue
        items.append(
            ChannelInviteItem(
                invite_id=inv.id,
                channel_id=channel.id,
                channel_name=channel.name,
                channel_type=channel.channel_type,
                is_private=channel.is_private,
                member_count=member_counts.get(channel.id, 0),
                invited_by=_user_mini(inviter_map.get(inv.invited_by)),
                created_at=inv.created_at,
            )
        )
    return items


def accept_invite(
    db: Session, *, invite_id: UUID, user_id: UUID, company_id: UUID
) -> ChannelDetail:
    invite = (
        db.query(ChannelInvite)
        .filter(
            ChannelInvite.id == invite_id,
            ChannelInvite.invited_user_id == user_id,
            ChannelInvite.company_id == company_id,
        )
        .first()
    )
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite not found")
    channel = _require_channel(db, invite.channel_id, company_id)
    invite.status = ChannelInviteStatus.accepted
    if _membership(db, channel.id, user_id) is None:
        db.add(
            ChannelMember(channel_id=channel.id, user_id=user_id, company_id=company_id)
        )
    safe_commit(db)
    return get_channel(
        db, channel_id=channel.id, user_id=user_id, company_id=company_id
    )


def decline_invite(
    db: Session, *, invite_id: UUID, user_id: UUID, company_id: UUID
) -> None:
    invite = (
        db.query(ChannelInvite)
        .filter(
            ChannelInvite.id == invite_id,
            ChannelInvite.invited_user_id == user_id,
            ChannelInvite.company_id == company_id,
        )
        .first()
    )
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite not found")
    invite.status = ChannelInviteStatus.declined
    safe_commit(db)


# ── Messages ──────────────────────────────────────────────────────────────────


MESSAGE_PAGE_SIZE = 30


def list_messages(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    limit: int = MESSAGE_PAGE_SIZE,
    before: datetime | None = None,
    before_id: UUID | None = None,
    after: datetime | None = None,
    after_id: UUID | None = None,
) -> list[ChannelMessageResponse]:
    """One page of a channel's timeline, oldest first.

    No cursor → the newest ``limit`` messages (what a conversation opens on).
    ``before`` (+ ``before_id``) → the page just older than that message, for
    scrolling up. ``after`` (+ ``after_id``) → messages newer than that one, for
    catching up after a reconnect without reloading the window. The id breaks
    ties between messages created in the same instant, so a page boundary
    never skips or repeats a row (D13). A full page means there may be more.
    """
    channel = _require_channel(db, channel_id, company_id)
    _assert_readable(db, channel, user_id)
    key = tuple_(ChannelMessage.created_at, ChannelMessage.id)
    # Thread replies live in their thread, not the main timeline (D4).
    q = db.query(ChannelMessage).filter(
        ChannelMessage.channel_id == channel_id,
        ChannelMessage.thread_root_id.is_(None),
    )
    if after is not None:
        q = q.filter(
            key > tuple_(after, after_id)
            if after_id is not None
            else ChannelMessage.created_at > after
        )
        messages = (
            q.order_by(ChannelMessage.created_at.asc(), ChannelMessage.id.asc())
            .limit(limit)
            .all()
        )
    else:
        if before is not None:
            q = q.filter(
                key < tuple_(before, before_id)
                if before_id is not None
                else ChannelMessage.created_at < before
            )
        messages = (
            q.order_by(ChannelMessage.created_at.desc(), ChannelMessage.id.desc())
            .limit(limit)
            .all()
        )
        messages.reverse()  # return chronological (oldest first)
    return _build_messages(db, messages, viewer_id=user_id)


def search_messages(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    query: str,
    limit: int = 50,
) -> list[ChannelMessageResponse]:
    channel = _require_channel(db, channel_id, company_id)
    _assert_readable(db, channel, user_id)
    # CB-15: escape % _ \ so a search for "%" matches only a literal "%".
    match = ilike_any(query, ChannelMessage.body, ChannelMessage.subject)
    if match is None:
        return []
    messages = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.channel_id == channel_id,
            ChannelMessage.deleted_at.is_(None),
            match,
        )
        .order_by(ChannelMessage.created_at.desc())
        .limit(limit)
        .all()
    )
    return _build_messages(db, messages, viewer_id=user_id)


def post_message(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    data: MessageCreate,
) -> ChannelMessageResponse:
    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, user_id)
    # A reply may only target a message in THIS channel — otherwise the reply preview
    # would leak another channel's (or tenant's) content, and an unknown id would hit
    # a raw FK violation. Validate up front.
    if data.reply_to_id is not None:
        target = (
            db.query(ChannelMessage.id)
            .filter(
                ChannelMessage.id == data.reply_to_id,
                ChannelMessage.channel_id == channel.id,
            )
            .first()
        )
        if target is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "reply_to_id must reference a message in this channel",
            )
    root = (
        require_thread_root(db, channel=channel, root_id=data.thread_root_id)
        if data.thread_root_id is not None
        else None
    )
    if root is not None and root.deleted_at is not None:
        raise field_error("thread_root_id", "You can't reply to a deleted message.")
    check_new_message(
        channel,
        member,
        top_level=root is None,
        subject=data.subject,
        is_announcement=data.is_announcement,
    )
    message = ChannelMessage(
        channel_id=channel.id,
        author_id=user_id,
        body=data.body,
        reply_to_id=data.reply_to_id,
        thread_root_id=root.id if root is not None else None,
        subject=data.subject,
        is_announcement=data.is_announcement,
        company_id=company_id,
        created_at=datetime.now(UTC),
    )
    db.add(message)
    db.flush()
    bind_attachments(
        db, message=message, attachment_ids=data.attachment_ids, user_id=user_id
    )
    _store_refs(db, message)
    mentioned = record_mentions(db, message=message, mention_ids=data.mention_ids)
    if root is not None:
        on_reply_posted(db, root=root, reply=message)
        # Mentioned in a thread → following it (D15).
        for uid in mentioned:
            follow_thread(db, root=root, user_id=uid)
    else:
        member.last_read_at = datetime.now(UTC)  # author has read their own message
        member.draft_body = None  # sent — the draft is done (D6)
        member.draft_updated_at = None
    safe_commit(db)
    db.refresh(message)
    response = _build_messages(db, [message], viewer_id=user_id)[0]
    if root is not None:
        # The thread's followers and the timeline's reply counter both update
        # from this one event; it never lands in the main timeline (D4).
        db.refresh(root)
        payload = response.model_dump(mode="json")
        payload["channel_type"] = channel.channel_type.value
        payload["root_thread"] = ThreadInfo(
            reply_count=root.thread_reply_count,
            last_reply_at=root.thread_last_reply_at,
            recent_replies=recent_replies(db, posts_layout_roots(db, [root])).get(
                root.id, []
            ),
        ).model_dump(mode="json")
        _broadcast_raw(db, channel, "thread_reply", payload, exclude_user_id=user_id)
    else:
        _broadcast_message(db, channel, response, exclude_user_id=user_id)
    notify_mentions(message, mentioned)
    return response


def edit_message(
    db: Session,
    *,
    channel_id: UUID,
    message_id: UUID,
    user_id: UUID,
    company_id: UUID,
    body: str,
    subject: str | None = None,
    change_subject: bool = False,
) -> ChannelMessageResponse:
    """Edit a message's text and, when ``change_subject``, its subject (a
    channel post's; ``None`` clears it)."""
    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, user_id)
    message = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.id == message_id,
            ChannelMessage.channel_id == channel_id,
        )
        .first()
    )
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    if message.deleted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot edit a deleted message")
    if message.author_id != user_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only the author can edit this message"
        )
    if change_subject:
        check_subject_edit(message, channel, subject)
    else:
        subject = message.subject
    if body == message.body and subject == message.subject:
        # Nothing changed — no revision, no "(edited)" marker.
        return _build_messages(db, [message], viewer_id=user_id)[0]
    record_revision(
        db,
        message=message,
        kind=RevisionKind.original if message.edited_at is None else RevisionKind.edit,
        actor_id=user_id,
    )
    message.body = body
    message.subject = subject
    message.edited_at = datetime.now(UTC)
    _store_refs(db, message)
    safe_commit(db)
    db.refresh(message)
    response = _build_messages(db, [message])[0]
    _broadcast_event(db, channel, "message_edited", response, exclude_user_id=user_id)
    return response


def delete_message(
    db: Session,
    *,
    channel_id: UUID,
    message_id: UUID,
    user_id: UUID,
    company_id: UUID,
) -> None:
    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, user_id)
    message = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.id == message_id,
            ChannelMessage.channel_id == channel_id,
        )
        .first()
    )
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    # Author can delete their own; a channel admin can delete anyone's.
    if message.author_id != user_id and not member.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the author or a channel admin can delete this message",
        )
    if message.deleted_at is None:
        # Keep what was said (D1) before clearing the live row.
        record_revision(db, message=message, kind=RevisionKind.delete, actor_id=user_id)
        message.deleted_at = datetime.now(UTC)
        message.body = ""  # clear content; row kept so replies stay intact
        message.subject = None
        safe_commit(db)
        db.refresh(message)
        response = _build_messages(db, [message])[0]
        _broadcast_event(
            db, channel, "message_deleted", response, exclude_user_id=user_id
        )


def mark_read(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    read_at: datetime | None = None,
) -> None:
    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, user_id)
    member.last_read_at = read_at or datetime.now(UTC)
    safe_commit(db)
    publish_to_user(
        user_id,
        "read",
        {
            "channel_id": str(channel_id),
            "read_at": member.last_read_at.isoformat(),
        },
    )


# ── Inbox & directory ─────────────────────────────────────────────────────────


def get_inbox(db: Session, *, user_id: UUID, company_id: UUID) -> InboxResponse:
    rows = (
        db.query(ChannelMember, Channel)
        .join(Channel, Channel.id == ChannelMember.channel_id)
        .filter(ChannelMember.user_id == user_id, Channel.company_id == company_id)
        .all()
    )
    channels = [c for _, c in rows]
    stats = _channel_stats(db, channels, user_id, {c.id: m for m, c in rows})
    muted = {c.id for m, c in rows if m.is_muted}
    # A muted chat stays out of the inbox and its badge (D6).
    unread_channels = [
        c for c in channels if stats[c.id].unread_count > 0 and c.id not in muted
    ]
    users = _users_map(
        db,
        [stats[c.id].counterpart_id for c in unread_channels]
        + [stats[c.id].last.author_id for c in unread_channels if stats[c.id].last],
    )
    items: list[InboxItem] = []
    total = 0
    for channel in unread_channels:
        st = stats[channel.id]
        items.append(
            InboxItem(
                channel_id=channel.id,
                channel_name=channel.name,
                channel_type=channel.channel_type,
                counterpart=_user_mini(users.get(st.counterpart_id))
                if st.counterpart_id
                else None,
                unread_count=st.unread_count,
                last_message=_preview(st.last.body) if st.last else None,
                last_author=_user_mini(users.get(st.last.author_id))
                if st.last
                else None,
                last_activity_at=st.last.created_at if st.last else None,
            )
        )
        total += st.unread_count
    items.sort(key=lambda i: i.last_activity_at or _MIN_DT, reverse=True)

    # Second source: unread Chatter notifications (mentions / followed-record
    # activity). The inbox is the one place the two messaging worlds reunite — this
    # is an additive merge, the channel `items` above are untouched.
    notifications = _chatter_notifications(db, user_id=user_id, company_id=company_id)
    total += len(notifications)

    # Pending channel invites are actionable items shown in the inbox; counted toward
    # the unread total so the user sees a badge prompting them to respond.
    invites = list_pending_invites(db, user_id=user_id, company_id=company_id)
    total += len(invites)

    threads = unread_threads(db, user_id=user_id, company_id=company_id)
    total += sum(t.unread_count for t in threads)

    # A mention in a muted chat is the one place nothing else counts it (D15).
    mention_rows = unread_mentions(db, user_id=user_id, company_id=company_id)
    total += sum(1 for _, extra in mention_rows if extra)

    return InboxResponse(
        total_unread=total,
        items=items,
        notifications=notifications,
        invites=invites,
        threads=threads,
        muted_channel_ids=sorted(muted),
        mentions=[item for item, _ in mention_rows],
    )


def _chatter_notifications(
    db: Session, *, user_id: UUID, company_id: UUID
) -> list[ChatterNotificationItem]:
    # Local import: chatter is an independent module; synapse only reads from it here.
    from api.v1.chatter.models import Message, MessageNotification

    rows = (
        db.query(MessageNotification, Message)
        .join(Message, MessageNotification.message_id == Message.id)
        .filter(
            MessageNotification.user_id == user_id,
            MessageNotification.is_read.is_(False),
            MessageNotification.company_id == company_id,
        )
        .order_by(Message.created_at.desc())
        .limit(50)
        .all()
    )
    author_map = _users_map(db, [m.author_id for _, m in rows])
    return [
        ChatterNotificationItem(
            notification_id=n.id,
            res_model=m.res_model,
            res_id=m.res_id,
            message_type=m.message_type.value,
            preview=_preview(m.body) if m.body else None,
            author=_user_mini(author_map.get(m.author_id)),
            created_at=m.created_at,
        )
        for n, m in rows
    ]


def mark_notification_read(
    db: Session, *, notification_id: UUID, user_id: UUID, company_id: UUID
) -> None:
    from api.v1.chatter.models import MessageNotification

    notification = (
        db.query(MessageNotification)
        .filter(
            MessageNotification.id == notification_id,
            MessageNotification.user_id == user_id,
            MessageNotification.company_id == company_id,
        )
        .first()
    )
    if notification is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    notification.is_read = True
    safe_commit(db)


def list_directory(
    db: Session, *, user_id: UUID, company_id: UUID, search: str | None = None
) -> list[UserMini]:
    query = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(
            User.company_id == company_id,
            User.id != user_id,
            User.active.is_(True),
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    )
    # Filter in SQL (before the limit) so search spans the whole tenant, not
    # just the first 200 alphabetical users. Match on email or the profile's
    # full name; ilike_any escapes % _ \ (CB-15).
    match = ilike_any(search, User.email, UserProfile.full_name)
    if match is not None:
        query = query.outerjoin(UserProfile, UserProfile.user_id == User.id).filter(
            match
        )
    users = query.order_by(User.email.asc()).limit(200).all()
    return [u for u in (_user_mini(u) for u in users) if u is not None]


# ── Settings ──────────────────────────────────────────────────────────────────


def get_retention_settings(db: Session, company_id: UUID) -> RetentionSettingsResponse:
    company = get_company(db, company_id)
    return RetentionSettingsResponse(
        message_retention_days=company.synapse_message_retention_days
    )


def update_retention_settings(
    db: Session, company_id: UUID, *, days: int | None
) -> RetentionSettingsResponse:
    company = get_company(db, company_id)
    company.synapse_message_retention_days = days
    safe_commit(db)
    db.refresh(company)
    return RetentionSettingsResponse(message_retention_days=days)


def get_admin_settings(db: Session, company_id: UUID) -> AdminSettingsResponse:
    from core.config import config

    from .catchup import ai_available

    company = get_company(db, company_id)
    installed = installed_apps_for(db, company_id)
    return AdminSettingsResponse(
        message_retention_days=company.synapse_message_retention_days,
        reply_reminder_minutes=company.synapse_reply_reminder_minutes,
        ai_catchup_enabled=bool(company.synapse_ai_catchup_enabled),
        ai_available=ai_available(installed),
        ai_provider=(config.AI_PROVIDER if ai_available(installed) else None),
    )


def update_admin_settings(
    db: Session, company_id: UUID, payload: AdminSettingsUpdate
) -> AdminSettingsResponse:
    """Partial: only fields sent change. A null period turns that feature off."""
    from .catchup import ai_available

    company = get_company(db, company_id)
    changes = payload.model_dump(exclude_unset=True)
    if "message_retention_days" in changes:
        company.synapse_message_retention_days = changes["message_retention_days"]
    if "reply_reminder_minutes" in changes:
        company.synapse_reply_reminder_minutes = changes["reply_reminder_minutes"]
    if changes.get("ai_catchup_enabled") is not None:
        # Can't be switched on where the AI module isn't enabled for the region
        # (the page hides it; this stops it being turned on behind the page's
        # back). Switching it off is always allowed.
        if changes["ai_catchup_enabled"] and not ai_available(
            installed_apps_for(db, company_id)
        ):
            raise field_error(
                "ai_catchup_enabled",
                "AI isn't enabled for this region, so AI catch-up can't be turned on.",
            )
        company.synapse_ai_catchup_enabled = changes["ai_catchup_enabled"]
    safe_commit(db)
    db.refresh(company)
    return get_admin_settings(db, company_id)


def get_reminder_settings(db: Session, company_id: UUID) -> ReminderSettingsResponse:
    company = get_company(db, company_id)
    return ReminderSettingsResponse(
        reply_reminder_minutes=company.synapse_reply_reminder_minutes
    )


def update_reminder_settings(
    db: Session, company_id: UUID, *, minutes: int | None
) -> ReminderSettingsResponse:
    company = get_company(db, company_id)
    company.synapse_reply_reminder_minutes = minutes
    safe_commit(db)
    db.refresh(company)
    return ReminderSettingsResponse(reply_reminder_minutes=minutes)


# ── Presence ──────────────────────────────────────────────────────────────────


def get_presence(
    db: Session, *, company_id: UUID, user_ids: list[UUID] | None = None
) -> PresenceResponse:
    query = db.query(User.id).filter(User.company_id == company_id)
    if user_ids:
        query = query.filter(User.id.in_(user_ids))
    ids = [str(u.id) for u in query.all()]
    return PresenceResponse(online_user_ids=list(get_online_user_ids(ids)))


# ── Share to Synapse (ADR 0001 D9) ───────────────────────────────────────────


def _share_audience(
    db: Session,
    *,
    channel: Channel,
    user_id: UUID,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
) -> ShareCheckResponse:
    from .record_links import members_without_access, share_blocked_message

    blocked = members_without_access(
        db,
        channel_id=channel.id,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        exclude_user_id=user_id,
    )
    return ShareCheckResponse(
        allowed=not blocked,
        blocked=[_user_mini(u) for u in blocked],
        message=share_blocked_message(
            blocked, is_dm=channel.channel_type == ChannelType.dm
        ),
    )


def check_share(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
) -> ShareCheckResponse:
    """Who in the chat could not open the record, before it is shared — so
    the dialog can say so the moment a chat is picked. The sharer must be a
    member able to read the record, as for the share itself."""
    from .record_links import can_read_record

    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, user_id)
    if not can_read_record(
        db, user_id=user_id, company_id=company_id, res_model=res_model, res_id=res_id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")
    return _share_audience(
        db,
        channel=channel,
        user_id=user_id,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
    )


def share_record(
    db: Session,
    *,
    channel_id: UUID,
    user_id: UUID,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    comment: str,
) -> ChannelMessageResponse:
    """Post a record card (with an optional comment) into a chat. The sharer
    must be able to read the record; each viewer then sees the card through
    their own permissions."""
    from .record_links import can_read_record

    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, user_id)
    if not can_start_post(channel, member):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED_TO_POST)
    if not can_read_record(
        db, user_id=user_id, company_id=company_id, res_model=res_model, res_id=res_id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")
    refusal = _share_audience(
        db,
        channel=channel,
        user_id=user_id,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
    ).message
    if refusal:
        raise field_error("channel_id", refusal)
    message = ChannelMessage(
        channel_id=channel.id,
        author_id=user_id,
        body=comment,
        company_id=company_id,
        created_at=datetime.now(UTC),
    )
    db.add(message)
    db.flush()
    _store_refs(db, message)
    db.flush()
    already = (
        db.query(MessageRecordRef.id)
        .filter(
            MessageRecordRef.message_id == message.id,
            MessageRecordRef.res_model == res_model,
            MessageRecordRef.res_id == res_id,
        )
        .first()
    )
    if already is None:
        db.add(
            MessageRecordRef(
                company_id=company_id,
                message_id=message.id,
                res_model=res_model,
                res_id=res_id,
            )
        )
    member.last_read_at = datetime.now(UTC)
    safe_commit(db)
    db.refresh(message)
    response = _build_messages(db, [message], viewer_id=user_id)[0]
    _broadcast_message(db, channel, response, exclude_user_id=user_id)
    return response
