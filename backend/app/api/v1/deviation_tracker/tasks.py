"""Celery beat task for Deviation Tracker (ERP-613/614).

deviation_tracker.escalation_sweep (daily)
    One task sweeping both overdue/approaching-due Deviations and CAPAs —
    not two copies of the same throttle-and-alert logic, which is exactly
    how the legacy module's CAPA cron ended up un-throttled while its
    Deviation cron wasn't: the two were separately maintained and drifted.
    Both entities are throttled via their own ``last_escalation_sent_at``
    from day one here.

    Tiered (50%/80%/90%/elapsed/overdue) messaging is computed fresh each
    run from the record's own dates — not separate cron entries per tier —
    so the once-per-day throttle caps alert volume regardless of how many
    tiers exist.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, time
from typing import TypeVar
from uuid import UUID

from celery import shared_task
from sqlalchemy import or_
from sqlalchemy.orm import Session

from core.cache import publish_to_user
from core.db import SessionLocal

from .domain.state_machine import CAPA_TERMINAL_STATES, DEVIATION_TERMINAL_STATES
from .models import Capa, Deviation, DeviationResponsible
from .services import chatter_log

_log = logging.getLogger(__name__)

T = TypeVar("T")

_TIER_LABELS: dict[str, str] = {
    "50pct": "50% of SLA elapsed",
    "80pct": "80% of SLA elapsed",
    "90pct": "90% of SLA elapsed — due soon",
    "overdue": "OVERDUE",
}


def _escalation_tier(created_on: date, due: date, today: date) -> str | None:
    if today > due:
        return "overdue"
    total_days = (due - created_on).days
    elapsed_days = (today - created_on).days
    fraction = 1.0 if total_days <= 0 else elapsed_days / total_days
    if fraction >= 0.9:
        return "90pct"
    if fraction >= 0.8:
        return "80pct"
    if fraction >= 0.5:
        return "50pct"
    return None


def _deviation_recipients(db: Session, deviation: Deviation) -> list[UUID]:
    responsible_ids = [
        row.user_id
        for row in db.query(DeviationResponsible)
        .filter(DeviationResponsible.deviation_id == deviation.id)
        .all()
        if row.user_id
    ]
    if responsible_ids:
        return responsible_ids
    return [deviation.reported_by_id] if deviation.reported_by_id else []


def _capa_recipients(_db: Session, capa: Capa) -> list[UUID]:
    return [capa.owner_id] if capa.owner_id else []


def _sweep(
    db: Session,
    *,
    now: datetime,
    today: date,
    rows: Iterable[T],
    due_date_getter: Callable[[T], date | None],
    entity_type: str,
    label_getter: Callable[[T], str],
    recipients_getter: Callable[[Session, T], list[UUID]],
) -> int:
    notified = 0
    for row in rows:
        due = due_date_getter(row)
        if due is None:
            continue
        tier = _escalation_tier(row.created_at.date(), due, today)
        if tier is None:
            continue

        label = label_getter(row)
        body = f"⚠ Escalation ({_TIER_LABELS[tier]}): {label}, due {due.isoformat()}."
        chatter_log.log(
            db,
            company_id=row.company_id,
            res_model=entity_type,
            res_id=row.id,
            body=body,
        )
        for user_id in recipients_getter(db, row):
            publish_to_user(
                user_id,
                "deviation_tracker_escalation",
                {
                    "entity_type": entity_type,
                    "entity_id": str(row.id),
                    "tier": tier,
                    "due_date": due.isoformat(),
                },
            )
        row.last_escalation_sent_at = now
        notified += 1
    return notified


@shared_task(name="deviation_tracker.link_pending_studies")
def link_pending_studies() -> dict:
    """Link deviations that named a study by number to that study, now it is
    in Study Radar (``services/study_links.py``)."""
    from .services import study_links

    db: Session = SessionLocal()
    try:
        linked = study_links.link_pending_studies(db)
        db.commit()
        if linked:
            _log.info(
                "Linked %d deviations to their studies: %s",
                len(linked),
                ", ".join(f"{x.deviation_number}→{x.study_number}" for x in linked),
            )
        return {"linked": len(linked)}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@shared_task(name="deviation_tracker.escalation_sweep")
def escalation_sweep() -> dict:
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        today = now.date()
        start_of_today = datetime.combine(today, time.min, tzinfo=UTC)
        not_yet_notified_today = lambda col: or_(  # noqa: E731
            col.is_(None), col < start_of_today
        )

        deviations = (
            db.query(Deviation)
            .filter(
                Deviation.due_date.isnot(None),
                Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES)),
                Deviation.notify_on_overdue.is_(True),
                Deviation.is_active.is_(True),
                not_yet_notified_today(Deviation.last_escalation_sent_at),
            )
            .all()
        )
        capas = (
            db.query(Capa)
            .filter(
                Capa.target_completion_date.isnot(None),
                Capa.state.notin_(list(CAPA_TERMINAL_STATES)),
                not_yet_notified_today(Capa.last_escalation_sent_at),
            )
            .all()
        )

        deviations_notified = _sweep(
            db,
            now=now,
            today=today,
            rows=deviations,
            due_date_getter=lambda d: d.due_date,
            entity_type="dvt_deviation",
            label_getter=lambda d: f"Deviation {d.deviation_number}",
            recipients_getter=_deviation_recipients,
        )
        capas_notified = _sweep(
            db,
            now=now,
            today=today,
            rows=capas,
            due_date_getter=lambda c: c.target_completion_date,
            entity_type="dvt_capa",
            label_getter=lambda c: f"CAPA {c.capa_number}",
            recipients_getter=_capa_recipients,
        )

        db.commit()
        return {
            "deviations_notified": deviations_notified,
            "capas_notified": capas_notified,
        }
    finally:
        db.close()
