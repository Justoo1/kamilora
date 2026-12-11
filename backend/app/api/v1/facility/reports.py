"""Facility report queries (ERP-532).

Per the CLAUDE.md convention (`accounting/reports.py` is the reference), report
query-aggregation logic lives here rather than in `services.py`. Functions are
pure service-layer helpers: session in, plain dicts/schemas out, no FastAPI
concerns.

Report functions:
  get_activity_analytics   — reservation activity (duration-hours + count),
                             bucketed by study / sponsor / study type / room /
                             week / month
  get_activity_detail_rows — the individual FacilityTask occurrences behind
                             those buckets, for a drill-down view
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Numeric, String, cast, func
from sqlalchemy.orm import Session, joinedload

from api.v1.partners.models import Partner

from .models import FacilityReservation, FacilityTask, Room
from .schemas import (
    ActivityAnalyticsResponse,
    ActivityAnalyticsRow,
    ActivityDetailResponse,
    ActivityDetailRow,
    ActivityGroupBy,
)
from .services import _names_by_id, _task_type_names_by_id

D0 = Decimal("0")

_UNSPECIFIED = "Unspecified"

# ── "Activity" definition ─────────────────────────────────────────────────────
#
# ERP-532 does not pin down what an "activity" is, so this report fixes it as:
#
#   one activity = one FacilityTask occurrence linked to a reservation
#   duration     = FacilityTask.scheduled_end - FacilityTask.scheduled_start
#
# Rationale:
#   * FacilityTask is the only occurrence table with its own start/end columns
#     (a schedule detail is a *template*; a child task borrows its times from
#     its calendar event), so it is the one row shape a duration can be summed
#     from without joining Calendar.
#   * Every schedule-pattern occurrence materializes exactly one FacilityTask
#     (`_materialize_schedule_detail_tasks`), so recurring work is counted once
#     per occurrence — which is what "activity count" means operationally.
#   * FacilityChildTask rows are deliberately excluded: they are sub-records of
#     a dosing occurrence (blood draws at T+30, T+60 …) whose time sits inside
#     or alongside the parent occurrence's window. Summing both would
#     double-count the same block of facility time.
#
# The date-range filter and the week/month buckets both key off
# FacilityReservation.checkin_date — the same column, so "what's in the range"
# and "which bucket" can never disagree — and it is the leading date column of
# ix_facility_reservations_company_dates, which the range scan uses.


def _group_expression(group_by: ActivityGroupBy):
    """The (key, label) SQL expression pair for one grouping mode.

    A dispatch table rather than four near-duplicate report functions: the
    aggregate, the join and the date filter are identical in every mode; only
    the grouped column differs.
    """
    if group_by == "study":
        return FacilityReservation.study_number, FacilityReservation.study_number
    if group_by == "sponsor":
        return cast(FacilityReservation.partner_id, String), Partner.name
    if group_by == "study_type":
        return FacilityReservation.study_type, FacilityReservation.study_type
    if group_by == "room":
        return cast(FacilityTask.room_id, String), Room.name
    # week / month — bucket by the period's first day, as a date.
    period = "week" if group_by == "week" else "month"
    bucket = func.date_trunc(period, FacilityReservation.checkin_date)
    return bucket, bucket


def _group_columns(key_expr, label_expr) -> tuple:
    """GROUP BY both expressions, unless they are literally the same one (the
    study / study_type / week / month modes, where key and label coincide)."""
    if key_expr is label_expr:
        return (key_expr,)
    return (key_expr, label_expr)


def get_activity_analytics(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    group_by: ActivityGroupBy,
) -> ActivityAnalyticsResponse:
    """Aggregate facility activity between two dates, bucketed by `group_by`.

    See the "Activity definition" note above for what is counted and why.
    `date_from`/`date_to` are inclusive and filter on the reservation's
    check-in date.

    Returns one row per bucket with `activity_count` (number of FacilityTask
    occurrences) and `duration_hours` (their summed scheduled duration, in
    hours, rounded to 2dp). Buckets whose grouping value is null collapse into
    a single "Unspecified" row.
    """
    key_expr, label_expr = _group_expression(group_by)

    duration_seconds = func.sum(
        func.extract("epoch", FacilityTask.scheduled_end)
        - func.extract("epoch", FacilityTask.scheduled_start)
    )

    query = (
        db.query(
            key_expr.label("group_key"),
            label_expr.label("group_label"),
            func.count(FacilityTask.id).label("activity_count"),
            cast(func.coalesce(duration_seconds, 0) / 3600.0, Numeric(18, 4)).label(
                "duration_hours"
            ),
        )
        .join(
            FacilityReservation,
            FacilityTask.reservation_id == FacilityReservation.id,
        )
        .filter(
            FacilityTask.company_id == company_id,
            # Redundant with the task-side scope given the join, but stated
            # anyway: without it EXPLAIN shows a seq scan on
            # facility_reservations; with it the planner drives from a
            # company-scoped index (ix_facility_reservations_company_dates /
            # _company_active) and the join uses
            # ix_facility_tasks_company_reservation.
            FacilityReservation.company_id == company_id,
            FacilityReservation.checkin_date >= date_from,
            FacilityReservation.checkin_date <= date_to,
        )
        .group_by(*_group_columns(key_expr, label_expr))
        .order_by(key_expr)
    )
    if group_by == "sponsor":
        # OUTER, not inner: a non-study-related reservation can have no sponsor
        # at all (partner_id is nullable since the "Is Study Related" toggle),
        # and an inner join would drop its activity from the report entirely
        # rather than bucketing it under "Unspecified" like every other mode's
        # null group.
        query = query.outerjoin(Partner, FacilityReservation.partner_id == Partner.id)
    elif group_by == "room":
        # INNER is fine here — FacilityTask.room_id is non-nullable, so every
        # task has exactly one room and no row is ever dropped.
        query = query.join(Room, FacilityTask.room_id == Room.id)

    rows: list[ActivityAnalyticsRow] = []
    total_count = 0
    total_hours = D0
    for group_key, group_label, activity_count, duration_hours in query.all():
        hours = Decimal(str(duration_hours or 0)).quantize(Decimal("0.01"))
        rows.append(
            ActivityAnalyticsRow(
                group_key=_format_key(group_key),
                group_label=_format_label(group_label),
                activity_count=activity_count,
                duration_hours=hours,
            )
        )
        total_count += activity_count
        total_hours += hours

    return ActivityAnalyticsResponse(
        group_by=group_by,
        date_from=date_from,
        date_to=date_to,
        total_activity_count=total_count,
        total_duration_hours=total_hours,
        rows=rows,
    )


def _format_key(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "value"):  # a StudyType enum instance
        return value.value
    if hasattr(value, "isoformat"):  # a week/month bucket (date/datetime)
        return value.date().isoformat() if hasattr(value, "date") else value.isoformat()
    return str(value)


def _format_label(value) -> str:
    key = _format_key(value)
    if key is None:
        return _UNSPECIFIED
    if hasattr(value, "value"):
        # in_life → "In Life", histo → "Histo"
        return value.value.replace("_", " ").title()
    return key


def get_activity_detail_rows(
    db: Session, *, company_id: UUID, date_from: date, date_to: date
) -> ActivityDetailResponse:
    """Individual scheduled activities in the range — the drill-down level
    beneath get_activity_analytics' aggregated buckets (legacy parity: the
    reservation.activity.analytics tree view).

    Deliberately the exact same universe as get_activity_analytics: one row
    per FacilityTask occurrence, filtered on the same FacilityReservation
    checkin_date range, so a bucket's count and the rows a coordinator
    expands to explain it always agree. FacilityChildTask occurrences (a
    dosing schedule's own blood-draw/sub-task rows) are excluded here for the
    identical reason they're excluded from the aggregate — see this module's
    docstring — not an oversight; a richer per-child-task view already exists
    on the reservation detail page's schedule/child-task sections, and mixing
    the two here would make a bucket's row count stop matching its own
    summary number.
    """
    rows_query = (
        db.query(FacilityTask, FacilityReservation)
        .join(
            FacilityReservation, FacilityTask.reservation_id == FacilityReservation.id
        )
        .options(joinedload(FacilityReservation.partner))
        .filter(
            FacilityTask.company_id == company_id,
            FacilityReservation.company_id == company_id,
            FacilityReservation.checkin_date >= date_from,
            FacilityReservation.checkin_date <= date_to,
        )
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    if not rows_query:
        return ActivityDetailResponse(
            date_from=date_from, date_to=date_to, total_activity_count=0, rows=[]
        )

    tasks = [task for task, _ in rows_query]
    task_type_names = _task_type_names_by_id(db, {t.task_type_id for t in tasks})
    room_names = _names_by_id(db, Room, {t.room_id for t in tasks}, "name")

    rows = [
        ActivityDetailRow(
            id=task.id,
            reservation_id=reservation.id,
            reservation_no=reservation.reservation_no,
            study_number=reservation.study_number,
            sponsor_id=reservation.partner_id,
            sponsor_name=reservation.partner.name if reservation.partner else None,
            study_type=reservation.study_type.value if reservation.study_type else None,
            room_id=task.room_id,
            room_name=room_names.get(task.room_id),
            reservation_checkin=reservation.checkin_date,
            reservation_checkout=reservation.checkout_date,
            activity_name=task_type_names.get(task.task_type_id, ""),
            activity_date=task.scheduled_start.date(),
            day_of_week=task.scheduled_start.strftime("%A"),
            start_time=task.scheduled_start,
            end_time=task.scheduled_end,
            duration_hours=Decimal(
                str((task.scheduled_end - task.scheduled_start).total_seconds() / 3600)
            ).quantize(Decimal("0.01")),
        )
        for task, reservation in rows_query
    ]
    return ActivityDetailResponse(
        date_from=date_from,
        date_to=date_to,
        total_activity_count=len(rows),
        rows=rows,
    )
