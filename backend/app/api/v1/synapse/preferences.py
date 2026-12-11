"""A person's own chat state and Synapse settings (ADR 0001 D6): mute, pin a
chat, the unsent draft, mark everything read, Enter-to-send."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from .models import Channel, ChannelMember, ThreadFollow, UserSettings
from .schemas import (
    MAX_PINNED_CHATS,
    ChannelSummary,
    DraftItem,
    UserSettingsResponse,
    UserSettingsUpdate,
)


def _member(db: Session, channel_id: UUID, company_id: UUID, user_id: UUID):
    from .services import _require_channel, _require_member

    channel = _require_channel(db, channel_id, company_id)
    return channel, _require_member(db, channel, user_id)


def set_muted(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID, muted: bool
) -> ChannelSummary:
    from .services import _channel_summary

    channel, member = _member(db, channel_id, company_id, user_id)
    member.is_muted = muted
    safe_commit(db)
    return _channel_summary(db, channel, member, user_id)


def set_pinned(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID, pinned: bool
) -> ChannelSummary:
    from .services import _channel_summary

    channel, member = _member(db, channel_id, company_id, user_id)
    if pinned and member.pinned_at is None:
        count = (
            db.query(ChannelMember)
            .filter(
                ChannelMember.user_id == user_id, ChannelMember.pinned_at.isnot(None)
            )
            .count()
        )
        if count >= MAX_PINNED_CHATS:
            raise field_error("pinned", f"You can pin up to {MAX_PINNED_CHATS} chats.")
        member.pinned_at = datetime.now(UTC)
    elif not pinned:
        member.pinned_at = None
    safe_commit(db)
    return _channel_summary(db, channel, member, user_id)


def save_draft(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID, body: str | None
) -> None:
    _, member = _member(db, channel_id, company_id, user_id)
    text = body if body and body.strip() else None
    member.draft_body = text
    member.draft_updated_at = datetime.now(UTC) if text else None
    safe_commit(db)


def list_drafts(db: Session, *, company_id: UUID, user_id: UUID) -> list[DraftItem]:
    from .services import _preview, _user_mini, _users_map

    rows = (
        db.query(ChannelMember, Channel)
        .join(Channel, Channel.id == ChannelMember.channel_id)
        .filter(
            ChannelMember.user_id == user_id,
            Channel.company_id == company_id,
            ChannelMember.draft_body.isnot(None),
        )
        .order_by(ChannelMember.draft_updated_at.desc())
        .all()
    )
    dm_ids = [c.id for _, c in rows if c.channel_type.value == "dm"]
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
    return [
        DraftItem(
            channel_id=c.id,
            channel_name=c.name,
            channel_type=c.channel_type,
            counterpart=_user_mini(users.get(others.get(c.id)))
            if c.id in others
            else None,
            preview=_preview(m.draft_body),
            updated_at=m.draft_updated_at,
        )
        for m, c in rows
    ]


def mark_all_read(db: Session, *, company_id: UUID, user_id: UUID) -> None:
    """Every chat and every followed thread read as of now (Teams' Shift+Esc)."""
    now = datetime.now(UTC)
    channel_ids = db.query(Channel.id).filter(Channel.company_id == company_id)
    db.query(ChannelMember).filter(
        ChannelMember.user_id == user_id, ChannelMember.channel_id.in_(channel_ids)
    ).update({ChannelMember.last_read_at: now}, synchronize_session=False)
    db.query(ThreadFollow).filter(
        ThreadFollow.user_id == user_id, ThreadFollow.company_id == company_id
    ).update({ThreadFollow.last_read_at: now}, synchronize_session=False)
    safe_commit(db)


def get_user_settings(db: Session, *, user_id: UUID) -> UserSettingsResponse:
    row = db.query(UserSettings).filter(UserSettings.user_id == user_id).first()
    return UserSettingsResponse(enter_to_send=row.enter_to_send if row else True)


def update_user_settings(
    db: Session, *, user_id: UUID, company_id: UUID, payload: UserSettingsUpdate
) -> UserSettingsResponse:
    row = db.query(UserSettings).filter(UserSettings.user_id == user_id).first()
    if row is None:
        row = UserSettings(user_id=user_id, company_id=company_id)
        db.add(row)
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(row, key, value)
    safe_commit(db)
    return UserSettingsResponse(enter_to_send=row.enter_to_send)
