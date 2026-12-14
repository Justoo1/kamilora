"""Payroll background work: emailing payslips to employees."""

import logging
from uuid import UUID

from app.celery_app import celery
from core.db import SessionLocal

_log = logging.getLogger(__name__)


@celery.task(name="app.tasks.payroll.email_payslips")
def email_payslips(payslip_ids: list[str], company_id: str) -> int:
    """Render each payslip and email it to the employee
    (``api.v1.payroll.services.notices.send_payslips``)."""
    from api.v1.payroll.services.notices import send_payslips

    db = SessionLocal()
    try:
        return send_payslips(db, [UUID(p) for p in payslip_ids], UUID(company_id))
    finally:
        db.close()
