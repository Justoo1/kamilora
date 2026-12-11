"""The revenue read path (spec 5.3).

Every figure this module returns is computed at the moment it is asked for.
There is no cache, and deliberately no column to hold one — see the docstring on
``models.StudyFinancials``. That is the fix for defect 3: the legacy system
cached ``revenue_recognized`` and ``revenue_invoiced``, and their declared
dependencies did not include the dates that bucket them, so editing a milestone
date left the totals silently wrong and nothing existed to invalidate.

The shape here is deliberately thin. All the arithmetic is in
``domain/revenue.py``, which takes dataclasses and returns dataclasses; all the
document filtering is in ``services/accounting_bridge.py``. This module's only
job is to gather the facts and hand them over.

If sorting a study list by variance ever misses the 500 ms p95 target, the
answer is a materialised view refreshed nightly — not a cached column. The
column is the bug.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..domain.revenue import (
    EXPERIMENTAL_CODE,
    ExperimentalWindow,
    RevenueResult,
    StatusFact,
    compute_revenue,
    percent_complete,
    signed_invoiced_total,
)
from ..models import (
    ChangeOrderStatus,
    Study,
    StudyChangeOrder,
    StudyMilestone,
    StudyStatus,
)
from . import accounting_bridge, chatter_log, sales_bridge
from ._scope import get_or_404, scoped

ZERO = Decimal("0.00")


def _status_facts(db: Session, *, company_id: UUID) -> list[StatusFact]:
    """The status ladder as the revenue engine sees it."""
    statuses = (
        scoped(db, StudyStatus, company_id)
        .filter(StudyStatus.is_active.is_(True))
        .order_by(StudyStatus.sequence)
        .all()
    )
    return [
        StatusFact(
            status_id=status.id,
            code=status.code,
            sequence=status.sequence,
            percentage=Decimal(status.percentage or 0),
        )
        for status in statuses
    ]


def _experimental_window(
    db: Session, study_id: UUID, *, company_id: UUID
) -> ExperimentalWindow:
    """The in-life window, read from the milestones every time.

    This is the reason the figures cannot be cached and must not be. The window
    is the min estimated start and max estimated completion across the study's
    Experimental milestones, so editing any one of those dates moves the
    prorated slice of that stage — and therefore recognised revenue — with
    nothing in between to go stale.
    """
    row = (
        db.query(
            func.min(StudyMilestone.date_estimated_start),
            func.max(StudyMilestone.date_estimated_completion),
            func.min(StudyMilestone.date_actual_start),
        )
        .join(StudyStatus, StudyMilestone.status_id == StudyStatus.id)
        .filter(
            StudyMilestone.study_id == study_id,
            StudyMilestone.company_id == company_id,
            StudyStatus.code == EXPERIMENTAL_CODE,
        )
        .one()
    )
    return ExperimentalWindow(
        estimated_start=row[0],
        estimated_completion=row[1],
        actual_start=row[2],
    )


def get_study_revenue(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    as_of: date_type | None = None,
) -> RevenueResult:
    """Recognised, invoiced and the variance between them, as of a date.

    ``as_of`` defaults to today. Report runs pass it explicitly and must, since
    a report that reads the clock is not reproducible (spec 9.6).
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    when = as_of or date_type.today()

    financials = study.financials
    study_value = Decimal(financials.study_value or 0) if financials else ZERO

    statuses = _status_facts(db, company_id=company_id)
    current_sequence = None
    if study.status_id is not None:
        current = next(
            (s for s in statuses if s.status_id == study.status_id),
            None,
        )
        current_sequence = current.sequence if current else None

    earned = percent_complete(
        statuses,
        current_status_sequence=current_sequence,
        experimental_window=_experimental_window(db, study_id, company_id=company_id),
        as_of=when,
    )

    invoiced = accounting_bridge.fetch_invoice_facts(
        db, study_id, company_id=company_id
    )

    return compute_revenue(
        study_value=study_value,
        percent_complete=earned,
        invoiced_total=signed_invoiced_total(invoiced),
    )


def log_revenue_change(
    db: Session,
    study: Study,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    before: RevenueResult,
    after: RevenueResult,
) -> None:
    """Audit a change in the figures ``get_study_revenue`` reports: percent
    complete, recognised/invoiced revenue, WIP and deferred revenue.

    Safe to call after any recompute that *might* have moved one of these --
    ``chatter_log.log_changes`` skips a field whose old and new render the
    same, so a call where nothing actually moved posts nothing (CB-24: one
    entry per real change, not a note every time something is re-evaluated).
    """
    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        what="Revenue",
        changes={
            "percent_complete": (before.percent_complete, after.percent_complete),
            "revenue_recognized": (before.revenue_recognized, after.revenue_recognized),
            "revenue_invoiced": (before.revenue_invoiced, after.revenue_invoiced),
            "wip": (before.wip, after.wip),
            "deferred": (before.deferred, after.deferred),
        },
        actor_id=actor_id,
    )


def resync_base_value(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> Study:
    """Re-read the study's value from its quotation.

    Deliberately an explicit, audited act rather than a live join. The value a
    study recognises against is what the sponsor agreed when the work was won;
    if it silently tracked the sale order, tidying a closed quotation would
    restate revenue for periods that were already reported.

    ``reason`` is required for the same reason it is required on a director
    change: this moves a number finance has signed off.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")

    if study.sale_order_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "financials.no_sale_order",
                "message": (
                    "This study has no quotation to read a value from. Set the "
                    "base value directly instead."
                ),
            },
        )

    fresh = sales_bridge.snapshot_base_value(
        db, study.sale_order_id, company_id=company_id
    )
    financials = study.financials
    old_base = Decimal(financials.base_study_value or 0)
    old_total = Decimal(financials.study_value or 0)

    if fresh is None or fresh == old_base:
        return study

    financials.base_study_value = fresh
    financials.study_value = fresh + Decimal(financials.change_order_value or 0)
    study.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        what="Financials",
        changes={
            "base_study_value": (old_base, fresh),
            "study_value": (old_total, financials.study_value),
        },
        actor_id=actor_id,
        reason=reason,
    )
    safe_commit(db)
    db.refresh(study)
    return study


def apply_change_order_total(
    db: Session,
    study: Study,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str | None = None,
) -> None:
    """Roll approved change orders into the study's value.

    Only approved ones count. A draft is a proposal, and a proposal that moved
    recognised revenue is exactly what the legacy model -- which had no status
    at all -- did on every half-finished change order.

    Caller commits: this runs inside the same transaction as the approval, so
    "the order was approved" and "the study's value moved" cannot come apart.
    """
    financials = study.financials
    if financials is None:
        return

    total = (
        db.query(func.coalesce(func.sum(StudyChangeOrder.total_value), 0))
        .filter(
            StudyChangeOrder.study_id == study.id,
            StudyChangeOrder.company_id == company_id,
            StudyChangeOrder.status == ChangeOrderStatus.approved,
        )
        .scalar()
    )
    total = Decimal(total or 0)

    old_change = Decimal(financials.change_order_value or 0)
    if old_change == total:
        return

    old_total = Decimal(financials.study_value or 0)
    financials.change_order_value = total
    financials.study_value = Decimal(financials.base_study_value or 0) + total

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        what="Financials",
        changes={
            "change_order_value": (old_change, total),
            "study_value": (old_total, financials.study_value),
        },
        actor_id=actor_id,
        reason=reason,
    )
