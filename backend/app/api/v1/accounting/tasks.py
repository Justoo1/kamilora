"""Celery tasks for the reconciliation engine (spec 6.4).

A nightly job that only reports: it compares ``matching_number`` against the
partials and residuals that are supposed to justify it and logs what doesn't
add up. It never writes a fix itself -- a wrong matching code or an
over-matched line is exactly the kind of thing a human should look at once
before anything touches it, not something to paper over silently at 02:00.
"""

from __future__ import annotations

import logging

from celery import shared_task
from sqlalchemy.orm import Session

from core.db import SessionLocal

from . import reconciliation

logger = logging.getLogger(__name__)


@shared_task(name="accounting.reconciliation_consistency_check")
def reconciliation_consistency_check() -> dict:
    from api.v1.company.models import Company

    db: Session = SessionLocal()
    results: list[dict] = []
    try:
        for company in db.query(Company).all():
            try:
                findings = reconciliation.consistency_check(db, company_id=company.id)
                if findings:
                    logger.warning(
                        "accounting reconciliation consistency check: %d finding(s) "
                        "for company %s",
                        len(findings),
                        company.id,
                    )
                results.append(
                    {"company_id": str(company.id), "finding_count": len(findings)}
                )
            except Exception:
                # One company's bad data must not stop the rest being checked.
                db.rollback()
                logger.exception(
                    "accounting reconciliation consistency check failed for company %s",
                    company.id,
                )
        return {"companies": results}
    finally:
        db.close()
