"""Fees background work: emailing bills, receipts and fee reminders to
guardians (``api.v1.fees.services.notices``)."""

from uuid import UUID

from app.celery_app import celery
from core.db import SessionLocal


@celery.task(name="app.tasks.fees.email_bills")
def email_bills(bill_ids: list[str], company_id: str) -> int:
    from api.v1.fees.services.notices import send_bills

    db = SessionLocal()
    try:
        return send_bills(db, [UUID(b) for b in bill_ids], UUID(company_id))
    finally:
        db.close()


@celery.task(name="app.tasks.fees.email_receipts")
def email_receipts(receipt_ids: list[str], company_id: str) -> int:
    from api.v1.fees.services.notices import send_receipts

    db = SessionLocal()
    try:
        return send_receipts(db, [UUID(r) for r in receipt_ids], UUID(company_id))
    finally:
        db.close()


@celery.task(name="app.tasks.fees.send_reminders")
def send_reminders(
    company_id: str, student_ids: list[str], kind: str, actor_id: str | None
) -> int:
    """Reminders chosen by hand on the outstanding report."""
    from api.v1.fees.models import ReminderKind
    from api.v1.fees.services.notices import send_reminder_emails

    db = SessionLocal()
    try:
        return send_reminder_emails(
            db,
            UUID(company_id),
            kind=ReminderKind(kind),
            student_ids=[UUID(s) for s in student_ids],
            actor_id=UUID(actor_id) if actor_id else None,
        )
    finally:
        db.close()


@celery.task(name="app.tasks.fees.daily_reminders")
def daily_reminders() -> int:
    """Hourly from beat; each company's reminders go at 08:00 its time."""
    from api.v1.fees.services.notices import run_daily_reminders

    db = SessionLocal()
    try:
        return run_daily_reminders(db)
    finally:
        db.close()
