"""Business logic for support tickets.

The ticket conversation is entirely a Chatter thread on ``res_model=RES_MODEL``
— every message operation delegates to ``api.v1.chatter.services``, which
already handles follower fan-out, notification rows, and the realtime SSE push
that lights up the notification bell. This module only owns ticket
identity/status and the Slack-sync bookkeeping.
"""

from datetime import UTC, datetime
from uuid import UUID

import httpx
from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.v1.chatter import services as chatter_services
from api.v1.chatter.models import Message as ChatterMessage
from api.v1.chatter.schemas import MessageCreate, MessageResponse
from core.config import config
from core.db import safe_commit
from core.file_validation import validate_file_size, validate_upload
from core.loggers import logger
from core.search import ilike_any
from core.sorting import apply_sort
from core.storage import public_url_for, store_upload

from .models import (
    SlackSyncStatus,
    SupportSlackInboundEvent,
    SupportSlackUserCache,
    SupportTicket,
    SupportTicketStatus,
)
from .schemas import TicketCreate, TicketMessageCreate

RES_MODEL = "support_tickets"
SLACK_API_BASE = "https://slack.com/api"
SLACK_USER_CACHE_TTL_HOURS = 24
FALLBACK_DISPLAY_NAME = "Support Team"

_ATTACHMENT_ALLOWED_MIMES = {"image/jpeg", "image/png"}
# SEC-007: 5 MB limit — matches the profile-picture upload limit.
_ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024


def save_ticket_attachment(file: UploadFile) -> str:
    """Validate via magic bytes, enforce size limit, and persist a screenshot
    attached to a ticket/reply — matches save_profile_picture's pipeline."""
    validate_file_size(file, _ATTACHMENT_MAX_BYTES)
    _, ext = validate_upload(file, _ATTACHMENT_ALLOWED_MIMES)
    backend, key, _size = store_upload(file, subdir="support_attachments", ext=ext)
    return public_url_for(backend, key)


def create_ticket(
    db: Session, *, company_id: UUID, author_id: UUID, data: TicketCreate
) -> SupportTicket:
    ticket = SupportTicket(
        company_id=company_id,
        created_by=author_id,
        subject=data.subject,
        status=SupportTicketStatus.open,
        slack_sync_status=SlackSyncStatus.pending,
    )
    db.add(ticket)
    safe_commit(db)
    db.refresh(ticket)

    # The first message on the thread doubles as the ticket description — it
    # isn't duplicated onto the ticket row. This also auto-follows the author,
    # which is what makes every later inbound Slack reply notify them for free.
    chatter_services.post_message(
        db,
        res_model=RES_MODEL,
        res_id=ticket.id,
        company_id=company_id,
        author_id=author_id,
        data=MessageCreate(body=data.body),
        auto_follow=True,
    )
    return ticket


# Click-a-heading sort keys for the ticket list (``?sort=subject`` /
# ``?sort=-created_at``). Text sorts case-insensitively (SR-BUG-27).
TICKET_SORT_COLUMNS = {
    "subject": func.lower(SupportTicket.subject),
    "status": SupportTicket.status,
    "created_at": SupportTicket.created_at,
    "updated_at": SupportTicket.updated_at,
}


def list_my_tickets_query(
    db: Session,
    *,
    user_id: UUID,
    company_id: UUID,
    status_filter: SupportTicketStatus | None = None,
    search: str | None = None,
    sort: str | None = None,
):
    """The caller's own tickets, filtered/searched/sorted, as a query for the
    paginator. ``search`` matches the subject or the description — the
    description is the thread's first message, so match any of the ticket's
    own (non-tracking) thread messages."""
    q = db.query(SupportTicket).filter(
        SupportTicket.created_by == user_id, SupportTicket.company_id == company_id
    )
    if status_filter is not None:
        q = q.filter(SupportTicket.status == status_filter)
    body_match = ilike_any(search, ChatterMessage.body)
    if body_match is not None:
        in_thread = (
            db.query(ChatterMessage.id)
            .filter(
                ChatterMessage.res_model == RES_MODEL,
                ChatterMessage.res_id == SupportTicket.id,
                body_match,
            )
            .exists()
        )
        subject_match = ilike_any(search, SupportTicket.subject)
        q = q.filter(
            in_thread if subject_match is None else or_(subject_match, in_thread)
        )
    return apply_sort(
        q,
        sort,
        TICKET_SORT_COLUMNS,
        default=SupportTicket.created_at.desc(),
        tiebreak=SupportTicket.id,
    )


def get_own_ticket(
    db: Session, *, ticket_id: UUID, user_id: UUID, company_id: UUID
) -> SupportTicket:
    ticket = (
        db.query(SupportTicket)
        .filter(
            SupportTicket.id == ticket_id,
            SupportTicket.created_by == user_id,
            SupportTicket.company_id == company_id,
        )
        .first()
    )
    if ticket is None:
        # Never 403 here — matches chatter's own require_record convention of
        # not confirming another user's record exists.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return ticket


def update_status(
    db: Session, *, ticket: SupportTicket, new_status: SupportTicketStatus
) -> SupportTicket:
    ticket.status = new_status
    safe_commit(db)
    db.refresh(ticket)
    return ticket


def post_reply(
    db: Session,
    *,
    ticket: SupportTicket,
    author_id: UUID,
    company_id: UUID,
    data: TicketMessageCreate,
) -> MessageResponse:
    return chatter_services.post_message(
        db,
        res_model=RES_MODEL,
        res_id=ticket.id,
        company_id=company_id,
        author_id=author_id,
        data=MessageCreate(body=data.body),
        auto_follow=True,
    )


def list_messages(
    db: Session,
    *,
    ticket: SupportTicket,
    company_id: UUID,
    limit: int = 50,
    before: datetime | None = None,
) -> list[MessageResponse]:
    return chatter_services.list_thread(
        db,
        res_model=RES_MODEL,
        res_id=ticket.id,
        company_id=company_id,
        limit=limit,
        before=before,
    )


# ── Inbound Slack reply ingestion ───────────────────────────────────────────


def _fetch_slack_display_name(slack_user_id: str) -> str | None:
    if not config.SLACK_BOT_TOKEN:
        return None
    try:
        resp = httpx.get(
            f"{SLACK_API_BASE}/users.info",
            params={"user": slack_user_id},
            headers={"Authorization": f"Bearer {config.SLACK_BOT_TOKEN}"},
            timeout=5.0,
        )
        payload = resp.json()
    except httpx.HTTPError:
        logger.warning(
            "Slack users.info request failed for %s", slack_user_id, exc_info=True
        )
        return None
    if not payload.get("ok"):
        logger.warning(
            "Slack users.info error for %s: %s", slack_user_id, payload.get("error")
        )
        return None
    profile = payload.get("user", {}).get("profile", {})
    return (
        profile.get("display_name")
        or profile.get("real_name")
        or payload.get("user", {}).get("name")
    )


def _get_or_fetch_slack_display_name(db: Session, slack_user_id: str) -> str:
    cache = (
        db.query(SupportSlackUserCache)
        .filter(SupportSlackUserCache.slack_user_id == slack_user_id)
        .first()
    )
    now = datetime.now(UTC)
    if cache is not None and cache.fetched_at is not None:
        age_hours = (now - cache.fetched_at).total_seconds() / 3600
        if age_hours < SLACK_USER_CACHE_TTL_HOURS and cache.display_name:
            return cache.display_name

    fetched = _fetch_slack_display_name(slack_user_id)
    display_name = (
        fetched or (cache.display_name if cache else None) or FALLBACK_DISPLAY_NAME
    )

    if cache is None:
        cache = SupportSlackUserCache(slack_user_id=slack_user_id)
        db.add(cache)
    cache.display_name = display_name
    cache.fetched_at = now
    safe_commit(db)
    return display_name


def ingest_slack_reply(db: Session, *, event: dict, event_id: str) -> dict:
    """Turn a verified Slack ``message`` event into a Chatter reply, if (and
    only if) it's a threaded reply to a ticket this region's DB owns.

    Every region receives every channel event (all 4 regions' bots are members
    of the one shared channel) — a "no matching ticket" result is the expected,
    silent outcome on 3 of the 4 regions for any given reply.
    """
    inbound = SupportSlackInboundEvent(
        slack_event_id=event_id, processed_at=datetime.now(UTC)
    )
    db.add(inbound)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate"}

    # Our own outbound posts (and Slack's other bot-message subtypes) must
    # never be re-ingested — that would create an infinite echo loop.
    if event.get("bot_id") or event.get("subtype") == "bot_message":
        return {"status": "skipped", "reason": "bot_message"}

    thread_ts = event.get("thread_ts")
    if not thread_ts:
        return {"status": "skipped", "reason": "not_a_reply"}

    ticket = (
        db.query(SupportTicket)
        .filter(
            SupportTicket.slack_channel_id == event.get("channel"),
            SupportTicket.slack_thread_ts == thread_ts,
        )
        .first()
    )
    if ticket is None:
        return {"status": "skipped", "reason": "no_matching_ticket"}

    slack_user_id = event.get("user")
    display_name = (
        _get_or_fetch_slack_display_name(db, slack_user_id)
        if slack_user_id
        else FALLBACK_DISPLAY_NAME
    )

    message = chatter_services.post_message(
        db,
        res_model=RES_MODEL,
        res_id=ticket.id,
        company_id=ticket.company_id,
        author_id=None,
        data=MessageCreate(
            body=f"**{display_name} ({FALLBACK_DISPLAY_NAME}):** {event.get('text', '')}"
        ),
        # The Slack-side "author" isn't an app user and must never become a
        # permanent follower of the thread (mirrors chatter's own rationale
        # for auto_follow=False on workflow/system posts).
        auto_follow=False,
    )

    inbound.ticket_id = ticket.id
    safe_commit(db)
    return {"status": "ok", "ticket_id": str(ticket.id), "message_id": str(message.id)}
