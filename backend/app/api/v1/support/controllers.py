"""Support ticket HTTP API.

Ticket creation/viewing has no RBAC gate — same accessibility tier as the
notification bell, since this is a "contact support" feature rather than a
business app. The Slack Events webhook is authenticated separately, by Slack's
own request-signing scheme (see ``_verify_slack_signature``), not by user auth.
"""

import hashlib
import hmac
import time
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query

from api.v1.auth.dependencies import CurrentUser
from api.v1.chatter.schemas import MessageResponse
from core.config import config
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter

from . import services, tasks
from .models import SupportTicketStatus
from .schemas import (
    AttachmentUploadResponse,
    TicketCreate,
    TicketDetail,
    TicketListItem,
    TicketMessageCreate,
    TicketStatusUpdate,
)

router = APIRouter()


@router.get("/tickets", response_model=Page[TicketListItem])
def list_tickets_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    status_filter: SupportTicketStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None),
):
    query = services.list_my_tickets_query(
        db,
        user_id=current_user.user_id,
        company_id=company_id,
        status_filter=status_filter,
        search=q,
        sort=sort,
    )
    return paginate_query(query)


@router.post(
    "/tickets", response_model=TicketDetail, status_code=status.HTTP_201_CREATED
)
def create_ticket_endpoint(
    data: TicketCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    ticket = services.create_ticket(
        db, company_id=company_id, author_id=current_user.user_id, data=data
    )
    tasks.post_ticket_to_slack.delay(str(ticket.id))
    return ticket


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
def get_ticket_endpoint(
    ticket_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.get_own_ticket(
        db, ticket_id=ticket_id, user_id=current_user.user_id, company_id=company_id
    )


@router.patch("/tickets/{ticket_id}", response_model=TicketDetail)
def update_ticket_status_endpoint(
    ticket_id: UUID,
    data: TicketStatusUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    ticket = services.get_own_ticket(
        db, ticket_id=ticket_id, user_id=current_user.user_id, company_id=company_id
    )
    return services.update_status(db, ticket=ticket, new_status=data.status)


@router.get("/tickets/{ticket_id}/messages", response_model=list[MessageResponse])
def list_ticket_messages_endpoint(
    ticket_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    limit: int = Query(default=50, ge=1, le=200),
    before: datetime | None = Query(default=None),
):
    ticket = services.get_own_ticket(
        db, ticket_id=ticket_id, user_id=current_user.user_id, company_id=company_id
    )
    return services.list_messages(
        db, ticket=ticket, company_id=company_id, limit=limit, before=before
    )


@router.post(
    "/tickets/{ticket_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_ticket_message_endpoint(
    ticket_id: UUID,
    data: TicketMessageCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    ticket = services.get_own_ticket(
        db, ticket_id=ticket_id, user_id=current_user.user_id, company_id=company_id
    )
    message = services.post_reply(
        db,
        ticket=ticket,
        author_id=current_user.user_id,
        company_id=company_id,
        data=data,
    )
    tasks.sync_reply_to_slack.delay(str(ticket.id), str(message.id))
    return message


@router.post("/attachments", response_model=AttachmentUploadResponse)
def upload_attachment_endpoint(
    current_user: CurrentUser,
    file: UploadFile = File(...),
):
    """Upload a screenshot to attach to a ticket or reply. Returns a URL to
    embed as `![...](url)` markdown in the message body — attachments aren't
    tracked as their own DB rows, matching how chatter messages are plain text."""
    return AttachmentUploadResponse(url=services.save_ticket_attachment(file))


# ── Slack Events webhook ────────────────────────────────────────────────────
# Identical code runs in every region, each verifying against its own Slack
# app's signing secret — only the region(s) with SLACK_SIGNING_SECRET set can
# ever pass verification, so this is a safe no-op everywhere else.

_SLACK_SIGNATURE_MAX_AGE_SECONDS = 5 * 60


def _verify_slack_signature(raw_body: bytes, timestamp: str, signature: str) -> bool:
    if not config.SLACK_SIGNING_SECRET or not timestamp or not signature:
        return False
    try:
        if abs(time.time() - int(timestamp)) > _SLACK_SIGNATURE_MAX_AGE_SECONDS:
            return False
    except ValueError:
        return False
    base_string = f"v0:{timestamp}:{raw_body.decode('utf-8')}"
    computed = (
        "v0="
        + hmac.new(
            config.SLACK_SIGNING_SECRET.encode("utf-8"),
            base_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
    )
    return hmac.compare_digest(computed, signature)


@router.post("/slack/events")
@limiter.limit("60/minute")
async def slack_events_endpoint(request: Request):
    raw_body = await request.body()
    timestamp = request.headers.get("x-slack-request-timestamp", "")
    signature = request.headers.get("x-slack-signature", "")

    if not _verify_slack_signature(raw_body, timestamp, signature):
        # 404, not 401/403 — this region either isn't the Slack app's target or
        # the request doesn't check out; give an attacker nothing to learn from.
        raise HTTPException(status.HTTP_404_NOT_FOUND)

    payload = await request.json()

    if payload.get("type") == "url_verification":
        return PlainTextResponse(payload.get("challenge", ""))

    if payload.get("type") == "event_callback":
        tasks.ingest_slack_event.delay(
            payload.get("event", {}), payload.get("event_id", "")
        )

    return JSONResponse({"ok": True})
