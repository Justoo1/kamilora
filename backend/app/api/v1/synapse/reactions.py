"""Emoji reactions (ADR 0001 D3): a curated set, at most 20 distinct per message."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from .constants import MAX_DISTINCT_REACTIONS, REACTION_EMOJI
from .models import ChannelMessage, MessageReaction
from .schemas import ReactionSummary

_NAMES_SHOWN = 10


def reaction_summaries(
    db: Session, message_ids: list[UUID]
) -> dict[UUID, list[ReactionSummary]]:
    """Reactions for a page of messages in one query (D13), grouped by emoji in
    the order each emoji was first used."""
    from .services import _user_mini, _users_map

    out: dict[UUID, list[ReactionSummary]] = {}
    if not message_ids:
        return out
    rows = (
        db.query(MessageReaction)
        .filter(MessageReaction.message_id.in_(message_ids))
        .order_by(MessageReaction.created_at.asc(), MessageReaction.id.asc())
        .all()
    )
    users = _users_map(db, [r.user_id for r in rows])
    grouped: dict[UUID, dict[str, ReactionSummary]] = {}
    for r in rows:
        per_message = grouped.setdefault(r.message_id, {})
        summary = per_message.get(r.emoji)
        if summary is None:
            summary = per_message[r.emoji] = ReactionSummary(emoji=r.emoji, count=0)
        summary.count += 1
        summary.user_ids.append(r.user_id)
        if len(summary.user_names) < _NAMES_SHOWN:
            mini = _user_mini(users.get(r.user_id))
            summary.user_names.append(mini.full_name if mini else "Former member")
    for message_id, per_message in grouped.items():
        out[message_id] = list(per_message.values())
    return out


def toggle_reaction(
    db: Session,
    *,
    channel_id: UUID,
    message_id: UUID,
    company_id: UUID,
    user_id: UUID,
    emoji: str,
) -> list[ReactionSummary]:
    from .services import _broadcast_raw, _require_channel, _require_member

    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, user_id)
    if emoji not in REACTION_EMOJI:
        raise field_error("emoji", "Emoji isn't supported.")
    message = (
        db.query(ChannelMessage)
        .filter(
            ChannelMessage.id == message_id, ChannelMessage.channel_id == channel.id
        )
        .first()
    )
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    if message.deleted_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You can't react to a deleted message."
        )

    existing = (
        db.query(MessageReaction)
        .filter(
            MessageReaction.message_id == message.id,
            MessageReaction.user_id == user_id,
            MessageReaction.emoji == emoji,
        )
        .first()
    )
    if existing is not None:
        db.delete(existing)
    else:
        used = {
            e
            for (e,) in db.query(MessageReaction.emoji)
            .filter(MessageReaction.message_id == message.id)
            .distinct()
        }
        if emoji not in used and len(used) >= MAX_DISTINCT_REACTIONS:
            raise field_error(
                "emoji",
                f"A message can have up to {MAX_DISTINCT_REACTIONS} different reactions.",
            )
        db.add(
            MessageReaction(
                company_id=company_id,
                message_id=message.id,
                user_id=user_id,
                emoji=emoji,
            )
        )
    safe_commit(db)
    summaries = reaction_summaries(db, [message.id]).get(message.id, [])
    _broadcast_raw(
        db,
        channel,
        "reaction_changed",
        {
            "channel_id": str(channel.id),
            "message_id": str(message.id),
            "thread_root_id": str(message.thread_root_id)
            if message.thread_root_id
            else None,
            "reactions": [s.model_dump(mode="json") for s in summaries],
        },
        exclude_user_id=user_id,
    )
    return summaries
