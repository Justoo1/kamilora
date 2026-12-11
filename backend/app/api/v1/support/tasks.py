"""Celery tasks for the Support module — outbound Slack sync + inbound event
ingestion.

Every region runs an identical copy of this code against its own region's
Slack app credentials (see the module's setup docs) — ``ingest_slack_event``'s
local ticket lookup (in ``services.ingest_slack_reply``) is what makes only the
region that actually owns a given ticket act on any reply.
"""

from uuid import UUID

import httpx
from celery import shared_task

from core.config import config
from core.db import SessionLocal
from core.loggers import logger

from . import services
from .models import SlackSyncStatus, SupportTicket

SLACK_API_BASE = "https://slack.com/api"
_RETRY_BASE_SECONDS = 30


def _slack_configured() -> bool:
    return bool(config.SLACK_BOT_TOKEN and config.SLACK_SUPPORT_CHANNEL_ID)


def _post_to_slack(**payload) -> dict:
    resp = httpx.post(
        f"{SLACK_API_BASE}/chat.postMessage",
        json=payload,
        headers={"Authorization": f"Bearer {config.SLACK_BOT_TOKEN}"},
        timeout=10.0,
    )
    resp.raise_for_status()
    return resp.json()


@shared_task(name="support.post_ticket_to_slack", bind=True, max_retries=5)
def post_ticket_to_slack(self, ticket_id: str) -> dict:
    db = SessionLocal()
    try:
        ticket = (
            db.query(SupportTicket).filter(SupportTicket.id == UUID(ticket_id)).first()
        )
        if ticket is None:
            return {"status": "ticket_not_found"}

        if not _slack_configured():
            # A missing config is a deployment problem, not a transient one — no retry.
            ticket.slack_sync_status = SlackSyncStatus.failed
            ticket.slack_sync_error = "Slack is not configured for this region"
            db.commit()
            return {"status": "not_configured"}

        from api.v1.company.models import Company
        from api.v1.users.models import User

        company = db.query(Company).filter(Company.id == ticket.company_id).first()
        author = db.query(User).filter(User.id == ticket.created_by).first()
        messages = services.list_messages(
            db, ticket=ticket, company_id=ticket.company_id, limit=1
        )
        body_preview = messages[0].body if messages else ""

        text = (
            f"*New support ticket* — {config.REGION.upper()} · "
            f"{company.company_name if company else 'Unknown company'} · "
            f"{author.email if author else 'Unknown user'}\n"
            f"*{ticket.subject}*\n{body_preview}\n"
            f"<{config.FRONTEND_URL}/support/tickets/{ticket.id}|Open in {config.APP_NAME}>"
        )

        try:
            result = _post_to_slack(channel=config.SLACK_SUPPORT_CHANNEL_ID, text=text)
        except httpx.HTTPError as exc:
            logger.warning(
                "Slack chat.postMessage transport error for ticket %s",
                ticket_id,
                exc_info=True,
            )
            raise self.retry(
                exc=exc, countdown=_RETRY_BASE_SECONDS * 2**self.request.retries
            ) from exc

        if not result.get("ok"):
            error = result.get("error", "unknown_error")
            if self.request.retries < self.max_retries:
                raise self.retry(
                    countdown=_RETRY_BASE_SECONDS * 2**self.request.retries
                )
            ticket.slack_sync_status = SlackSyncStatus.failed
            ticket.slack_sync_error = error
            db.commit()
            return {"status": "failed", "error": error}

        ticket.slack_channel_id = result["channel"]
        ticket.slack_thread_ts = result["ts"]
        ticket.slack_sync_status = SlackSyncStatus.posted
        ticket.slack_sync_error = None
        db.commit()
        return {"status": "posted"}
    finally:
        db.close()


@shared_task(name="support.sync_reply_to_slack", bind=True, max_retries=5)
def sync_reply_to_slack(self, ticket_id: str, message_id: str) -> dict:
    db = SessionLocal()
    try:
        from api.v1.chatter.models import Message
        from api.v1.users.models import User

        message = db.query(Message).filter(Message.id == UUID(message_id)).first()
        if message is None or message.author_id is None:
            # A Slack-originated message (author_id is None) posted back to
            # Slack would create an infinite echo loop — never sync those.
            return {"status": "skipped"}

        ticket = (
            db.query(SupportTicket).filter(SupportTicket.id == UUID(ticket_id)).first()
        )
        if ticket is None:
            return {"status": "ticket_not_found"}

        if (
            not _slack_configured()
            or ticket.slack_sync_status == SlackSyncStatus.failed
        ):
            return {"status": "skipped"}

        if not ticket.slack_thread_ts:
            # The ticket's root post is probably still in flight — retry later.
            if self.request.retries < self.max_retries:
                raise self.retry(countdown=15 * 2**self.request.retries)
            return {"status": "parent_not_synced"}

        author = db.query(User).filter(User.id == message.author_id).first()
        text = f"{author.email if author else 'A user'}: {message.body}"

        try:
            result = _post_to_slack(
                channel=ticket.slack_channel_id,
                thread_ts=ticket.slack_thread_ts,
                text=text,
            )
        except httpx.HTTPError as exc:
            if self.request.retries < self.max_retries:
                raise self.retry(
                    exc=exc, countdown=_RETRY_BASE_SECONDS * 2**self.request.retries
                ) from exc
            return {"status": "failed"}

        if not result.get("ok"):
            if self.request.retries < self.max_retries:
                raise self.retry(
                    countdown=_RETRY_BASE_SECONDS * 2**self.request.retries
                )
            return {"status": "failed", "error": result.get("error")}

        return {"status": "posted"}
    finally:
        db.close()


@shared_task(name="support.ingest_slack_event")
def ingest_slack_event(event: dict, event_id: str) -> dict:
    db = SessionLocal()
    try:
        return services.ingest_slack_reply(db, event=event, event_id=event_id)
    finally:
        db.close()
