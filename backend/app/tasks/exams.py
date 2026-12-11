"""Exams background work: emailing report cards to guardians."""

import logging
from uuid import UUID

from app.celery_app import celery
from core.db import SessionLocal

_log = logging.getLogger(__name__)


@celery.task(name="app.tasks.exams.email_report_cards")
def email_report_cards(report_ids: list[str], company_id: str) -> int:
    """Render each published report card and email it to the student's
    guardians (``api.v1.exams.services.notices.send_report_cards``)."""
    from api.v1.exams.services.notices import send_report_cards

    db = SessionLocal()
    try:
        return send_report_cards(db, [UUID(r) for r in report_ids], UUID(company_id))
    finally:
        db.close()
