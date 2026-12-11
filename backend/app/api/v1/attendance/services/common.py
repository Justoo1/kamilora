"""Helpers every attendance service uses: labels, the roster of a class on a
day, the "can a register be taken on this day" rule, counts and rates."""

from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.school.models import (
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchStudent,
    SchTerm,
)
from api.v1.school.services.closures import register_closure_check
from api.v1.school.services.common import WEEKDAY_LABELS, closure_on, school_days
from api.v1.users.models import User
from core.validators import company_today

from ..models import AttendanceStatus, AttRegister
from ..schemas import Ref, StatusCounts

STATUS_LABELS = {
    AttendanceStatus.present: "Present",
    AttendanceStatus.absent: "Absent",
    AttendanceStatus.late: "Late",
    AttendanceStatus.excused: "Excused",
}

STATUS_ORDER = (
    AttendanceStatus.present,
    AttendanceStatus.absent,
    AttendanceStatus.late,
    AttendanceStatus.excused,
)


def fmt_day(value: date | None) -> str:
    """15 Jan 2026 — the date as notes and messages print it."""
    return f"{value.day} {value:%b %Y}" if value else "—"


def today(db: Session, company_id: UUID) -> date:
    return company_today(db, company_id)


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    if profile is not None and profile.full_name:
        return profile.full_name
    return user.email


def user_ref(user: User | None) -> Ref | None:
    name = user_name(user)
    return Ref(id=user.id, name=name) if user is not None and name else None


# ── Roster ────────────────────────────────────────────────────────────────────


def in_class_on(day: date):
    """The enrollment rule: in the class on ``day`` when the enrollment began
    on or before it and had not ended by it (the day a student moves or
    leaves, they are in their new class, or gone)."""
    return (
        SchEnrollment.enrolled_on <= day,
        or_(SchEnrollment.ended_on.is_(None), SchEnrollment.ended_on > day),
    )


def student_order():
    return (
        func.lower(SchStudent.last_name),
        func.lower(SchStudent.first_name),
        SchStudent.student_number,
    )


def roster(db: Session, class_id: UUID, day: date) -> list[SchStudent]:
    """The students in the class on ``day``, by surname."""
    return (
        db.query(SchStudent)
        .join(SchEnrollment, SchEnrollment.student_id == SchStudent.id)
        .filter(SchEnrollment.class_id == class_id, *in_class_on(day))
        .order_by(*student_order())
        .all()
    )


def roster_counts(db: Session, class_ids: list[UUID], day: date) -> dict[UUID, int]:
    if not class_ids:
        return {}
    return dict(
        db.query(SchEnrollment.class_id, func.count(SchEnrollment.id))
        .filter(SchEnrollment.class_id.in_(class_ids), *in_class_on(day))
        .group_by(SchEnrollment.class_id)
        .all()
    )


# ── Calendar ──────────────────────────────────────────────────────────────────


def term_on(db: Session, year_id: UUID, day: date) -> SchTerm | None:
    return (
        db.query(SchTerm)
        .filter(
            SchTerm.academic_year_id == year_id,
            SchTerm.start_date <= day,
            SchTerm.end_date >= day,
        )
        .first()
    )


def day_problem(
    db: Session,
    *,
    company_id: UUID,
    year: SchAcademicYear,
    day: date,
    today: date,
    days: Iterable[int] | None = None,
) -> tuple[SchTerm | None, str | None]:
    """``(term, None)`` when a register can be taken on ``day`` for a class of
    ``year``, else ``(term or None, why not)``. Terms include both ends; a
    school closure (``sch_closures``) takes no register."""
    term = term_on(db, year.id, day)
    if day > today:
        return term, f"{fmt_day(day)} is in the future."
    if term is None:
        return None, f"{fmt_day(day)} is not in a term of {year.name}."
    teaching = list(days) if days is not None else school_days(db, company_id)
    if day.weekday() not in teaching:
        return term, f"{WEEKDAY_LABELS[day.weekday()]} is not a school day."
    closure = closure_on(db, company_id, day)
    if closure is not None:
        return term, f"{fmt_day(day)} is a school closure: {closure.name}."
    return term, None


def registers_in_closure(
    db: Session, company_id: UUID, start: date, end: date
) -> str | None:
    """School's closure check: a closure may not cover days that already have
    registers, or those registers would sit on days the school was shut."""
    taken_days = (
        db.query(func.count(func.distinct(AttRegister.date)))
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.date >= start,
            AttRegister.date <= end,
        )
        .scalar()
    )
    if not taken_days:
        return None
    first = (
        db.query(AttRegister.date, SchClass.name)
        .join(SchClass, SchClass.id == AttRegister.class_id)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.date >= start,
            AttRegister.date <= end,
        )
        .order_by(AttRegister.date, func.lower(SchClass.name))
        .first()
    )
    where = f"{first.name} on {fmt_day(first.date)}"
    if taken_days == 1:
        return (
            f"A register was taken on one of these days ({where}). "
            "Delete it first or choose other dates."
        )
    return (
        f"Registers were taken on {taken_days} of these days (first: {where}). "
        "Delete them first or choose other dates."
    )


register_closure_check(registers_in_closure)


# ── Counts and rates ──────────────────────────────────────────────────────────


def counts_of(statuses: Iterable[AttendanceStatus]) -> StatusCounts:
    counts = StatusCounts()
    for status in statuses:
        setattr(counts, status.value, getattr(counts, status.value) + 1)
        counts.total += 1
    return counts


def add_counts(into: StatusCounts, other: StatusCounts) -> None:
    for status in STATUS_ORDER:
        setattr(
            into,
            status.value,
            getattr(into, status.value) + getattr(other, status.value),
        )
    into.total += other.total


def rate(counts: StatusCounts) -> float | None:
    """Present and late over the days marked, as a percentage to 1 dp."""
    if not counts.total:
        return None
    value = Decimal(counts.present + counts.late) * 100 / Decimal(counts.total)
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def counts_text(counts: StatusCounts) -> str:
    """ "24 present, 2 absent, 1 late": present always, the others when any."""
    parts = [f"{counts.present} present"]
    for status in STATUS_ORDER[1:]:
        n = getattr(counts, status.value)
        if n:
            parts.append(f"{n} {status.value}")
    return ", ".join(parts)
