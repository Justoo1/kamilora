"""Executive Dashboard: one server-aggregated endpoint (ERP-616).

Several small, targeted queries combined in Python — same precedent
``facility``'s activity dashboard and ``qadm``'s own Quality Dashboard both
follow — not one giant join. A normal endpoint computed on request, not an
Odoo TransientModel re-opened fresh every time (the legacy module's shape
for the same content).
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..domain.state_machine import DEVIATION_TERMINAL_STATES, DeviationSeverity
from ..models import Deviation
from . import analytics

#: Rolling window for "top problem area this period" — a sensible default
#: when the caller doesn't need to pick a custom range (the analytics
#: endpoints themselves take explicit date_from/date_to).
_TOP_PROBLEM_AREA_WINDOW_DAYS = 90


def get_dashboard(db: Session, *, company_id: UUID, today: date | None = None) -> dict:
    today = today or date.today()
    base_q = db.query(Deviation).filter(Deviation.company_id == company_id)

    total = base_q.count()
    active = base_q.filter(
        Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES))
    ).count()
    overdue = base_q.filter(
        Deviation.due_date.isnot(None),
        Deviation.due_date < today,
        Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES)),
    ).count()
    critical = base_q.filter(
        Deviation.severity == DeviationSeverity.critical,
        Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES)),
    ).count()

    avg_resolution_days = (
        db.query(
            func.avg(
                func.extract("epoch", Deviation.closed_at - Deviation.created_at)
                / 86400.0
            )
        )
        .filter(Deviation.company_id == company_id, Deviation.closed_at.isnot(None))
        .scalar()
    )

    this_month_start = today.replace(day=1)
    last_month_end = this_month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)

    this_month_count = base_q.filter(Deviation.created_at >= this_month_start).count()
    last_month_count = base_q.filter(
        Deviation.created_at >= last_month_start,
        Deviation.created_at < this_month_start,
    ).count()
    month_change_percent = (
        round((this_month_count - last_month_count) / last_month_count * 100, 1)
        if last_month_count
        else None
    )

    window_start = today - timedelta(days=_TOP_PROBLEM_AREA_WINDOW_DAYS)

    def _top(dimension: str) -> dict | None:
        areas = analytics.get_top_problem_areas(
            db,
            company_id=company_id,
            date_from=window_start,
            date_to=today,
            dimension=dimension,
            limit=1,
        )
        return areas[0] if areas else None

    return {
        "total_deviations": total,
        "active_deviations": active,
        "overdue_deviations": overdue,
        "critical_deviations": critical,
        "avg_resolution_days": (
            round(avg_resolution_days, 1) if avg_resolution_days is not None else None
        ),
        "this_month_count": this_month_count,
        "last_month_count": last_month_count,
        "month_change_percent": month_change_percent,
        "top_functional_area": _top("functional_area"),
        "top_department": _top("department_impacted"),
        "top_category": _top("category_id"),
    }
