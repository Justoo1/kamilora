"""Deviation trend / Pareto analytics (ERP-615).

Application-level aggregation queries — not a materialized view, and not a
hand-maintained SQL view like the legacy module's, which silently went stale
when its ``category`` dimension was migrated from a raw column to a FK (see
docs/JIRA_DEVIATION_TRACKER_SPRINTS.md's "Key architectural decisions").
These queries read live typed columns directly, so there is nothing to drift.

One parametrized ``get_deviation_trend`` rather than six near-duplicate
functions — ``get_top_problem_areas`` reuses it rather than running its own
query, the same "don't duplicate the same logic twice" lesson applied
elsewhere in this module (the escalation sweep, severity-edit enforcement).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..domain.state_machine import DEVIATION_TERMINAL_STATES
from ..models import Deviation

TrendDimension = Literal[
    "functional_area",
    "department_impacted",
    "category_id",
    "severity",
    "month",
    "quarter",
]
ProblemAreaDimension = Literal[
    "functional_area", "department_impacted", "category_id", "severity"
]

_CATEGORICAL_COLUMNS = {
    "functional_area": Deviation.functional_area,
    "department_impacted": Deviation.department_impacted,
    "category_id": Deviation.category_id,
    "severity": Deviation.severity,
}


def _serialize_bucket(value: object, group_by: str) -> str | None:
    if value is None:
        return None
    if group_by in ("month", "quarter"):
        return value.date().isoformat() if isinstance(value, datetime) else str(value)
    return value.value if hasattr(value, "value") else str(value)


def get_deviation_trend(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    group_by: TrendDimension,
) -> list[dict]:
    """One row per bucket: ``deviation_count``, ``avg_resolution_days``
    (NULL-safe average over closed records only, via Postgres' ``FILTER``
    clause rather than a CASE-wrapped AVG), ``overdue_count``."""
    today = date.today()

    group_col = (
        func.date_trunc("month", Deviation.created_at)
        if group_by == "month"
        else func.date_trunc("quarter", Deviation.created_at)
        if group_by == "quarter"
        else _CATEGORICAL_COLUMNS[group_by]
    )

    resolution_days = (
        func.extract("epoch", Deviation.closed_at - Deviation.created_at) / 86400.0
    )
    is_overdue = (Deviation.due_date < today) & (
        Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES))
    )
    overdue_flag = case((is_overdue, 1), else_=0)

    rows = (
        db.query(
            group_col.label("bucket"),
            func.count(Deviation.id).label("deviation_count"),
            func.avg(resolution_days)
            .filter(Deviation.closed_at.isnot(None))
            .label("avg_resolution_days"),
            func.sum(overdue_flag).label("overdue_count"),
        )
        .filter(
            Deviation.company_id == company_id,
            # Compare calendar days, not raw timestamps: `created_at <= date_to`
            # would cast date_to to midnight-that-day and silently exclude
            # anything created later the same day — a real bug caught by the
            # Sprint 5 smoke test (today's rows were vanishing from the trend).
            func.date(Deviation.created_at) >= date_from,
            func.date(Deviation.created_at) <= date_to,
        )
        .group_by(group_col)
        .order_by(group_col)
        .all()
    )
    return [
        {
            "bucket": _serialize_bucket(row.bucket, group_by),
            "deviation_count": row.deviation_count,
            "avg_resolution_days": (
                round(row.avg_resolution_days, 1)
                if row.avg_resolution_days is not None
                else None
            ),
            "overdue_count": row.overdue_count or 0,
        }
        for row in rows
    ]


def get_top_problem_areas(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    dimension: ProblemAreaDimension,
    limit: int = 5,
) -> list[dict]:
    """Pareto-style "top N" — reuses :func:`get_deviation_trend`'s query
    rather than a second one, dropping unclassified (``bucket is None``)
    rows: an "Unclassified" bucket is informative on a trend chart but isn't
    an actionable problem area to flag."""
    buckets = get_deviation_trend(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        group_by=dimension,
    )
    classified = [b for b in buckets if b["bucket"] is not None]
    return sorted(classified, key=lambda b: b["deviation_count"], reverse=True)[:limit]
