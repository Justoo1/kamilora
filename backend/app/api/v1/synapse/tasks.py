"""Celery beat tasks for Synapse: message-retention purge and reply/read
reminder emails.

Both mirror calendar/tasks.py's plain SessionLocal()-in-try/finally pattern
(not the request-scoped DbSession), since they run outside any request.
"""

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from celery import shared_task
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from api.v1.company.models import Company
from api.v1.users.models import User
from core.config import config
from core.db import SessionLocal
from core.email_settings import SYNAPSE_REMINDERS, email_enabled
from core.mail_engines import send_email
from core.storage import delete_stored

from .attachments import purge_staged, storage_keys_for_messages
from .email_templates import synapse_reminder_email
from .models import Channel, ChannelMember, ChannelMessage, ChannelType, MessageReminder
from .services import _preview, _user_mini, broadcast_purge

# Delete in chunks so the first sweep after an admin turns auto-delete on (or
# shortens the period) never loads a whole history of ids into memory or holds
# one long-running delete transaction over the message table (D13/D14).
PURGE_BATCH_SIZE = 1000


def _purge_company(db: Session, company_id, cutoff: datetime) -> int:
    deleted = 0
    while True:
        batch = (
            db.query(ChannelMessage.id, ChannelMessage.channel_id)
            .join(Channel, Channel.id == ChannelMessage.channel_id)
            .filter(
                ChannelMessage.company_id == company_id,
                ChannelMessage.created_at < cutoff,
                # Channels on legal hold are exempt from auto-delete (D1/D14).
                Channel.legal_hold_at.is_(None),
                # A thread root goes only once its newest reply has expired too;
                # deleting it earlier would cascade away replies still in date.
                or_(
                    ChannelMessage.thread_last_reply_at.is_(None),
                    ChannelMessage.thread_last_reply_at < cutoff,
                ),
            )
            .order_by(ChannelMessage.created_at.asc())
            .limit(PURGE_BATCH_SIZE)
            .all()
        )
        if not batch:
            return deleted
        by_channel: dict = defaultdict(list)
        for mid, cid in batch:
            by_channel[cid].append(mid)
        ids = [mid for mid, _ in batch]
        stored = storage_keys_for_messages(db, ids)
        roots = {
            rid
            for (rid,) in db.query(ChannelMessage.thread_root_id).filter(
                ChannelMessage.id.in_(ids), ChannelMessage.thread_root_id.isnot(None)
            )
        }
        # Delete first, then broadcast — so a mid-loop crash never tells a
        # client about a purge that didn't actually happen.
        db.query(ChannelMessage).filter(ChannelMessage.id.in_(ids)).delete(
            synchronize_session=False
        )
        _recount_threads(db, roots - set(ids))
        db.commit()
        for backend, key in stored:  # rows are gone; remove the bytes too
            delete_stored(backend, key)
        for channel_id, message_ids in by_channel.items():
            broadcast_purge(db, channel_id=channel_id, message_ids=message_ids)
        deleted += len(batch)
        if len(batch) < PURGE_BATCH_SIZE:
            return deleted


def _recount_threads(db: Session, root_ids: set) -> None:
    """Keep "N replies" true after old replies are purged."""
    if not root_ids:
        return
    reply = aliased(ChannelMessage)
    count = (
        select(func.count(reply.id))
        .where(reply.thread_root_id == ChannelMessage.id)
        .scalar_subquery()
    )
    last = (
        select(func.max(reply.created_at))
        .where(reply.thread_root_id == ChannelMessage.id)
        .scalar_subquery()
    )
    db.query(ChannelMessage).filter(ChannelMessage.id.in_(root_ids)).update(
        {
            ChannelMessage.thread_reply_count: count,
            ChannelMessage.thread_last_reply_at: last,
        },
        synchronize_session=False,
    )


@shared_task(name="synapse.purge_staged_attachments")
def purge_staged_attachments() -> dict:
    db: Session = SessionLocal()
    try:
        return {"attachments_purged": purge_staged(db)}
    finally:
        db.close()


@shared_task(name="synapse.purge_expired_messages")
def purge_expired_messages() -> dict:
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        companies = (
            db.query(Company.id, Company.synapse_message_retention_days)
            .filter(Company.synapse_message_retention_days.isnot(None))
            .all()
        )
        total_deleted = 0
        for company_id, days in companies:
            total_deleted += _purge_company(db, company_id, now - timedelta(days=days))
        return {"messages_purged": total_deleted, "companies_scanned": len(companies)}
    finally:
        db.close()


# Bound the sweep's scan window: with beat running every 5 minutes, a message
# crosses its reminder deadline once and should be caught within minutes — 24h
# of headroom absorbs any brief scheduler downtime without scanning unbounded
# history every run (same class of trade-off the purge task above accepts).
_LOOKBACK = timedelta(hours=24)


def _conversation_title(channel: Channel, sender_name: str) -> str:
    if channel.name:
        return channel.name
    if channel.channel_type == ChannelType.dm:
        return f"Direct message from {sender_name}"
    return "Group conversation"


def _process_company_candidates(
    db: Session, candidates: list[ChannelMessage], company_id
) -> int:
    channel_ids = {m.channel_id for m in candidates}
    earliest = min(m.created_at for m in candidates)

    # "Has replied" index: earliest later message per (channel, author).
    later_msgs = (
        db.query(
            ChannelMessage.channel_id,
            ChannelMessage.author_id,
            ChannelMessage.created_at,
        )
        .filter(
            ChannelMessage.channel_id.in_(channel_ids),
            ChannelMessage.created_at > earliest,
            ChannelMessage.deleted_at.is_(None),
        )
        .all()
    )
    replied_after: dict = defaultdict(dict)
    for cid, author_id, created in later_msgs:
        if author_id is None:
            continue
        existing = replied_after[cid].get(author_id)
        if existing is None or created < existing:
            replied_after[cid][author_id] = created

    members = (
        db.query(ChannelMember)
        .filter(
            ChannelMember.channel_id.in_(channel_ids),
            # A muted chat sends no reminder emails (D6).
            ChannelMember.is_muted.is_(False),
        )
        .all()
    )
    members_by_channel = defaultdict(list)
    for m in members:
        members_by_channel[m.channel_id].append(m)

    channels_by_id = {
        c.id: c for c in db.query(Channel).filter(Channel.id.in_(channel_ids)).all()
    }

    message_ids = [m.id for m in candidates]
    already_reminded = {
        (mid, rid)
        for mid, rid in db.query(
            MessageReminder.message_id, MessageReminder.recipient_id
        )
        .filter(MessageReminder.message_id.in_(message_ids))
        .all()
    }

    all_user_ids = {m.author_id for m in candidates if m.author_id} | {
        m.user_id for ms in members_by_channel.values() for m in ms
    }
    users_map = {
        u.id: u for u in db.query(User).filter(User.id.in_(all_user_ids)).all()
    }

    sent = 0
    for message in candidates:
        recipients = [
            m
            for m in members_by_channel.get(message.channel_id, [])
            if m.user_id != message.author_id
        ]
        if not recipients:
            continue
        sender = users_map.get(message.author_id)
        sender_mini = _user_mini(sender)
        sender_name = (sender_mini.full_name if sender_mini else None) or "someone"
        channel = channels_by_id.get(message.channel_id)
        for member in recipients:
            if (message.id, member.user_id) in already_reminded:
                continue
            if (
                member.last_read_at is not None
                and member.last_read_at >= message.created_at
            ):
                continue
            replied_at = replied_after.get(message.channel_id, {}).get(member.user_id)
            if replied_at is not None and replied_at > message.created_at:
                continue
            recipient = users_map.get(member.user_id)
            if recipient is None or not recipient.email:
                continue
            conversation_url = (
                f"{config.FRONTEND_URL}/synapse/channels/{message.channel_id}"
            )
            html = synapse_reminder_email(
                sender_name=sender_name,
                conversation_title=_conversation_title(channel, sender_name)
                if channel
                else "Conversation",
                message_preview=_preview(message.body) or "",
                conversation_url=conversation_url,
            )
            # Send first, then record — a crash between the two risks one
            # extra email on the next sweep, never a silent permanent miss
            # (which insert-then-send would risk instead).
            send_email(recipient.email, f"New message from {sender_name}", html)
            db.add(
                MessageReminder(
                    company_id=company_id,
                    message_id=message.id,
                    recipient_id=member.user_id,
                )
            )
            db.commit()
            sent += 1
    return sent


@shared_task(name="synapse.send_reply_reminders")
def send_reply_reminders() -> dict:
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        companies = (
            db.query(Company.id, Company.synapse_reply_reminder_minutes)
            .filter(Company.synapse_reply_reminder_minutes.isnot(None))
            .all()
        )
        total_sent = 0
        for company_id, minutes in companies:
            # Switched off on Settings → Technical → Email Configuration: no
            # email, and nothing recorded, so the sweep has nothing to catch up.
            if not email_enabled(SYNAPSE_REMINDERS, company_id, db=db):
                continue
            cutoff = now - timedelta(minutes=minutes)
            lookback_floor = cutoff - _LOOKBACK
            candidates = (
                db.query(ChannelMessage)
                .filter(
                    ChannelMessage.company_id == company_id,
                    ChannelMessage.deleted_at.is_(None),
                    ChannelMessage.created_at <= cutoff,
                    ChannelMessage.created_at > lookback_floor,
                )
                .all()
            )
            if not candidates:
                continue
            total_sent += _process_company_candidates(db, candidates, company_id)
        return {"reminders_sent": total_sent, "companies_scanned": len(companies)}
    finally:
        db.close()


# ── AI catch-up (ADR 0001 D12) ────────────────────────────────────────────────

# Flush streamed text to the browser about this often, not per token.
_CATCHUP_FLUSH_CHARS = 120


@shared_task(
    name="synapse.catchup",
    soft_time_limit=config.AI_TURN_SOFT_TIMEOUT,
    time_limit=config.AI_TURN_SOFT_TIMEOUT + 30,
    max_retries=0,
)
def run_catchup(
    *,
    request_id: str,
    channel_id: str,
    user_id: str,
    transcript: str,
    mode: str = "unread",
) -> dict:
    """Stream a catch-up summary to one user. Runs on the ``ai`` queue; the
    transcript was built (and access checked) in the request. Stores nothing."""
    import asyncio

    from api.v1.ai_assistant.llm.factory import resolve_chain, stream_with_fallback
    from api.v1.ai_assistant.llm.types import StreamDone, StreamError, TextDelta
    from core.cache import publish_to_user

    from .catchup import prompt_messages

    base = {"request_id": request_id, "channel_id": channel_id}

    async def run() -> str:
        buffer = ""
        text = ""
        async for event in stream_with_fallback(
            resolve_chain(), prompt_messages(transcript, mode), max_tokens=900
        ):
            if isinstance(event, TextDelta):
                buffer += event.text
                text += event.text
                if len(buffer) >= _CATCHUP_FLUSH_CHARS:
                    publish_to_user(user_id, "catchup", {**base, "delta": buffer})
                    buffer = ""
            elif isinstance(event, StreamError):
                raise RuntimeError(event.message)
            elif isinstance(event, StreamDone):
                text = event.result.text or text
        if buffer:
            publish_to_user(user_id, "catchup", {**base, "delta": buffer})
        return text

    try:
        text = asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 — report, never crash the worker
        logging.getLogger(__name__).warning("synapse catch-up failed: %s", exc)
        publish_to_user(
            user_id,
            "catchup",
            {
                **base,
                "error": "The AI couldn't summarise this chat right now. Try again later.",
            },
        )
        return {"status": "error", "detail": str(exc)[:300]}
    publish_to_user(user_id, "catchup", {**base, "done": True, "text": text})
    return {"status": "ok", "chars": len(text)}
