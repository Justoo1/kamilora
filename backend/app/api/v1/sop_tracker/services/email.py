"""Email dispatch helper for SOP reminder and archive/unarchive messages.

Reuses the project's existing Celery email task — does NOT introduce new
SMTP infrastructure. The Celery task itself is mocked in tests via the
autouse `mock_send_email_fn` fixture in tests/conftest.py.
"""

from uuid import UUID

from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.users.models import User
from core.config import config
from core.email_settings import SOP_TRACKER

from .email_templates import render_template
from .sop_chatter import user_display_name


def send_sop_reminder(
    *,
    recipient_email: str,
    subject: str,
    template: str,
    context: dict,
    company_id: UUID | None,
) -> None:
    """Render `template` with `context` and queue an HTML email to recipient_email.

    Does not block — the Celery task takes over. In tests, the underlying
    email-send is mocked.
    """
    body = render_template(template, **context)
    send_email_task.delay(
        recipient_email,
        subject,
        body,
        category=SOP_TRACKER,
        company_id=str(company_id) if company_id else None,
    )


def _actor_name(db: Session, actor_id: UUID | None) -> str:
    actor = db.query(User).filter(User.id == actor_id).first() if actor_id else None
    return user_display_name(actor, fallback="a user")


def _document_url(doc) -> str:
    # Must be absolute — email clients (Gmail's link-scanner included) can't
    # resolve a relative path with no host, and silently mangle it instead
    # of erroring (observed as "http:///sop-tracker/documents/<id>").
    return f"{config.FRONTEND_URL}/sop-tracker/documents/{doc.id}"


def send_document_archived_email(
    db: Session, *, doc, reason: str, actor_id: UUID | None
) -> None:
    owner = db.query(User).filter(User.id == doc.owner_id).first()
    if not owner or not owner.email:
        return
    send_sop_reminder(
        recipient_email=owner.email,
        company_id=doc.company_id,
        subject=f"Document archived: {doc.name}",
        template="document_archived.html",
        context={
            "document_name": doc.name,
            "reason": reason,
            "actor_name": _actor_name(db, actor_id),
            "document_url": _document_url(doc),
        },
    )


def send_document_unarchive_requested_email(
    db: Session, *, doc, reason: str, actor_id: UUID | None
) -> None:
    owner = db.query(User).filter(User.id == doc.owner_id).first()
    if not owner or not owner.email:
        return
    send_sop_reminder(
        recipient_email=owner.email,
        company_id=doc.company_id,
        subject=f"Unarchive requested: {doc.name}",
        template="document_unarchive_requested.html",
        context={
            "document_name": doc.name,
            "reason": reason,
            "actor_name": _actor_name(db, actor_id),
            "document_url": _document_url(doc),
        },
    )


def send_document_unarchive_approved_email(
    db: Session, *, doc, requester_id: UUID, actor_id: UUID | None
) -> None:
    requester = db.query(User).filter(User.id == requester_id).first()
    if not requester or not requester.email:
        return
    send_sop_reminder(
        recipient_email=requester.email,
        company_id=doc.company_id,
        subject=f"Unarchive approved: {doc.name}",
        template="document_unarchive_approved.html",
        context={
            "document_name": doc.name,
            "actor_name": _actor_name(db, actor_id),
            "document_url": _document_url(doc),
        },
    )


def send_document_unarchive_rejected_email(
    db: Session, *, doc, requester_id: UUID, reason: str, actor_id: UUID | None
) -> None:
    requester = db.query(User).filter(User.id == requester_id).first()
    if not requester or not requester.email:
        return
    send_sop_reminder(
        recipient_email=requester.email,
        company_id=doc.company_id,
        subject=f"Unarchive request rejected: {doc.name}",
        template="document_unarchive_rejected.html",
        context={
            "document_name": doc.name,
            "reason": reason,
            "actor_name": _actor_name(db, actor_id),
            "document_url": _document_url(doc),
        },
    )
