"""Pinned messages (ADR 0001 D7): up to 25 per channel, shown in its Pinned panel.

Any member pins. In a named channel only the person who pinned it or a channel
admin unpins; in DMs and groups any member can.
"""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from .models import ChannelMessage, ChannelType
from .schemas import MAX_PINNED_MESSAGES, ChannelMessageResponse


def _target(
    db: Session, channel_id: UUID, message_id: UUID, company_id: UUID, user_id: UUID
):
    from .services import _require_channel, _require_member

    channel = _require_channel(db, channel_id, company_id)
    member = _require_member(db, channel, user_id)
    message = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.id == message_id, ChannelMessage.channel_id == channel.id
        )
        .first()
    )
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    return channel, member, message


def pin_message(
    db: Session, *, channel_id: UUID, message_id: UUID, company_id: UUID, user_id: UUID
) -> ChannelMessageResponse:
    from .services import _broadcast_event, _build_messages

    channel, _, message = _target(db, channel_id, message_id, company_id, user_id)
    if message.deleted_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You can't pin a deleted message."
        )
    if message.pinned_at is None:
        pinned = (
            db.query(ChannelMessage)
            .filter(
                ChannelMessage.channel_id == channel.id,
                ChannelMessage.pinned_at.isnot(None),
            )
            .count()
        )
        if pinned >= MAX_PINNED_MESSAGES:
            raise field_error(
                "message_id",
                f"A conversation can have up to {MAX_PINNED_MESSAGES} pinned messages. "
                "Unpin one first.",
            )
        message.pinned_at = datetime.now(UTC)
        message.pinned_by = user_id
        safe_commit(db)
    response = _build_messages(db, [message])[0]
    _broadcast_event(db, channel, "message_edited", response, exclude_user_id=user_id)
    return response


def unpin_message(
    db: Session, *, channel_id: UUID, message_id: UUID, company_id: UUID, user_id: UUID
) -> ChannelMessageResponse:
    from .services import _broadcast_event, _build_messages

    channel, member, message = _target(db, channel_id, message_id, company_id, user_id)
    if message.pinned_at is not None:
        if (
            channel.channel_type == ChannelType.channel
            and message.pinned_by != user_id
            and not member.is_admin
        ):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Only the person who pinned this or a channel admin can unpin it.",
            )
        message.pinned_at = None
        message.pinned_by = None
        safe_commit(db)
    response = _build_messages(db, [message])[0]
    _broadcast_event(db, channel, "message_edited", response, exclude_user_id=user_id)
    return response


def list_pinned(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID
) -> list[ChannelMessageResponse]:
    from .services import _assert_readable, _build_messages, _require_channel

    channel = _require_channel(db, channel_id, company_id)
    _assert_readable(db, channel, user_id)
    messages = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.channel_id == channel.id,
            ChannelMessage.pinned_at.isnot(None),
            ChannelMessage.deleted_at.is_(None),
        )
        .order_by(ChannelMessage.pinned_at.desc(), ChannelMessage.id.desc())
        .all()
    )
    return _build_messages(db, messages, viewer_id=user_id)
