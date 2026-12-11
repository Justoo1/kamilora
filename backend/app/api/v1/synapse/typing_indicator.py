"""Typing indicator (ADR 0001 D5): relayed over SSE, never stored.

The client calls at most once every few seconds while typing; Redis
``SET NX EX`` drops anything closer together, so a misbehaving client can't
flood a channel. Best-effort like every other realtime side effect.
"""

import logging
from uuid import UUID

from sqlalchemy.orm import Session

from core.cache import get_redis

logger = logging.getLogger(__name__)

TYPING_DEDUPE_SECONDS = 3


def signal_typing(
    db: Session,
    *,
    channel_id: UUID,
    company_id: UUID,
    user_id: UUID,
    thread_root_id: UUID | None = None,
) -> None:
    from .services import (
        _broadcast_raw,
        _require_channel,
        _require_member,
        _user_mini,
        _users_map,
    )

    channel = _require_channel(db, channel_id, company_id)
    _require_member(db, channel, user_id)
    try:
        fresh = get_redis().set(
            f"synapse:typing:{channel.id}:{user_id}",
            "1",
            nx=True,
            ex=TYPING_DEDUPE_SECONDS,
        )
    except Exception as exc:  # Redis down: no indicator, never an error
        logger.warning("typing dedupe failed: %s", exc)
        return
    if not fresh:
        return
    user = _user_mini(_users_map(db, [user_id]).get(user_id))
    _broadcast_raw(
        db,
        channel,
        "typing",
        {
            "channel_id": str(channel.id),
            "thread_root_id": str(thread_root_id) if thread_root_id else None,
            "user": user.model_dump(mode="json") if user else None,
        },
        exclude_user_id=user_id,
    )
