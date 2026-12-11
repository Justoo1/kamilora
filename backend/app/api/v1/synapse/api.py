"""Synapse's public API for other modules (ADR 0001 D10).

This is the ONLY Synapse module another module may import. Dependency
direction: business modules → ``synapse.api``; Synapse imports nothing from
them. Everything here is best-effort for the caller: posting into chat must
never break the caller's own work (an alarm sweep, a status change).

    from api.v1.synapse.api import publish_feed_event, register_feed

    register_feed("environmental.alarm", label="Environmental alarms", app_name="environmental")
    publish_feed_event(db, company_id=..., key="environmental.alarm", body="…",
                       record_ref=("env_alarm_event", alarm.id))
"""

import logging
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.orm import Session

from core.cache import publish_to_user

from .feeds import register_feed
from .linked_channels import sync_linked_channel
from .models import (
    Channel,
    ChannelFeed,
    ChannelMember,
    ChannelMessage,
    MessageKind,
    MessageRecordRef,
)

__all__ = [
    "post_system_message",
    "publish_feed_event",
    "register_feed",
    "sync_linked_channel",
]

logger = logging.getLogger(__name__)

MAX_SYSTEM_BODY = 4000


def _after_commit(db: Session, fn) -> None:
    """Run ``fn`` once the caller's transaction commits — so nobody is told
    about a post that a rollback then removes."""
    event.listen(db, "after_commit", lambda _session: fn(), once=True)


def post_system_message(
    db: Session,
    *,
    channel_id: UUID,
    body: str,
    source_app: str,
    record_ref: tuple[str, UUID] | None = None,
) -> UUID:
    """Add a system post to one channel in the caller's transaction (flushed,
    not committed). Members are told after the caller commits."""
    from .services import _build_messages

    channel = db.get(Channel, channel_id)
    if channel is None:
        raise ValueError(f"Synapse channel {channel_id} not found")
    message = ChannelMessage(
        company_id=channel.company_id,
        channel_id=channel.id,
        author_id=None,
        kind=MessageKind.system,
        source_app=source_app,
        body=body[:MAX_SYSTEM_BODY],
    )
    db.add(message)
    db.flush()
    if record_ref is not None:
        db.add(
            MessageRecordRef(
                company_id=channel.company_id,
                message_id=message.id,
                res_model=record_ref[0],
                res_id=record_ref[1],
            )
        )
        db.flush()
    message_id = message.id

    # Build the payload and look up who to tell now: no SQL can run inside the
    # after-commit hook, which only publishes.
    payload = _build_messages(db, [message])[0].model_dump(mode="json")
    payload["channel_type"] = channel.channel_type.value
    member_ids = [
        uid
        for (uid,) in db.query(ChannelMember.user_id).filter(
            ChannelMember.channel_id == channel.id
        )
    ]

    def announce() -> None:
        for uid in member_ids:
            publish_to_user(uid, "message", payload)

    _after_commit(db, announce)
    return message_id


def publish_feed_event(
    db: Session,
    *,
    company_id: UUID,
    key: str,
    body: str,
    record_ref: tuple[str, UUID] | None = None,
) -> int:
    """Post ``body`` into every channel subscribed to feed ``key``. Each post
    runs in a savepoint, and any failure is logged and swallowed — the
    caller's transaction is never put at risk. Returns how many were posted."""
    posted = 0
    try:
        channel_ids = [
            cid
            for (cid,) in db.query(ChannelFeed.channel_id)
            .join(Channel, Channel.id == ChannelFeed.channel_id)
            .filter(ChannelFeed.feed_key == key, Channel.company_id == company_id)
        ]
    except Exception:
        logger.exception("synapse feed lookup failed for %s", key)
        return 0
    for channel_id in channel_ids:
        try:
            with db.begin_nested():
                post_system_message(
                    db,
                    channel_id=channel_id,
                    body=body,
                    source_app=key.split(".", 1)[0],
                    record_ref=record_ref,
                )
            posted += 1
        except Exception:
            logger.exception("synapse feed post failed for %s → %s", key, channel_id)
    return posted
