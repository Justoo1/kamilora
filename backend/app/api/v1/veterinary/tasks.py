"""Celery beat jobs for Veterinary Care.

Each owns its own DB session and loops every company, the same shape as
`maintenance/tasks.py`. All are idempotent: generation inserts on conflict do
nothing, and sweep notices are de-duplicated through `VetNotificationLog`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from celery import shared_task

from core.db import SessionLocal

_log = logging.getLogger(__name__)


def _each_company(fn: Callable) -> int:
    from api.v1.company.models import Company

    db = SessionLocal()
    total = 0
    try:
        for (company_id,) in db.query(Company.id).all():
            try:
                total += fn(db, company_id=company_id) or 0
            except Exception:
                _log.exception("veterinary task failed for company %s", company_id)
                db.rollback()
    finally:
        db.close()
    return total


@shared_task(name="veterinary.generate_health_rounds")
def generate_health_rounds() -> dict:
    from .services.rounds import generate_for_day

    return {"created": _each_company(generate_for_day)}


@shared_task(name="veterinary.generate_doses")
def generate_doses() -> dict:
    from .services.treatments import generate_all

    return {"created": _each_company(generate_all)}


@shared_task(name="veterinary.missed_dose_sweep")
def missed_dose_sweep() -> dict:
    from .services.treatments import missed_dose_sweep as sweep

    return {"missed": _each_company(sweep)}


@shared_task(name="veterinary.overdue_case_sweep")
def overdue_case_sweep() -> dict:
    from .services.cases import overdue_sweep

    return {"sent": _each_company(overdue_sweep)}


@shared_task(name="veterinary.missed_round_sweep")
def missed_round_sweep() -> dict:
    from .services.rounds import missed_round_sweep as sweep

    return {"sent": _each_company(sweep)}
