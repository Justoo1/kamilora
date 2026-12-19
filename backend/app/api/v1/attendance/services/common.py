"""Helpers every attendance service uses: labels, the roster of a class on a
day, the "can a register be taken on this day" rule, counts and rates."""

from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from starlette.status import HTTP_422_UNPROCESSABLE_ENTITY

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
from core.validators import company_today, company_zone

from ..models import AttendanceStatus, AttLessonRegister, AttRegister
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
    registers (a day's or a lesson's), or those registers would sit on days
    the school was shut."""
    found: dict[date, set[str]] = {}
    for model in (AttRegister, AttLessonRegister):
        rows = (
            db.query(model.date, SchClass.name)
            .join(SchClass, SchClass.id == model.class_id)
            .filter(
                model.company_id == company_id,
                model.date >= start,
                model.date <= end,
            )
            .distinct()
            .all()
        )
        for day, name in rows:
            found.setdefault(day, set()).add(name)
    if not found:
        return None
    first_day = min(found)
    where = f"{min(found[first_day], key=str.lower)} on {fmt_day(first_day)}"
    if len(found) == 1:
        return (
            f"A register was taken on one of these days ({where}). "
            "Delete it first or choose other dates."
        )
    return (
        f"Registers were taken on {len(found)} of these days (first: {where}). "
        "Delete them first or choose other dates."
    )


register_closure_check(registers_in_closure)


# ── Saving a register (day or lesson) ─────────────────────────────────────────


def mark_text(
    status_: AttendanceStatus, minutes: int | None, reason: str | None
) -> str:
    """ "Absent (Sick)", "Late (15 min, Bus)", "Present"."""
    extras = []
    if minutes is not None:
        extras.append(f"{minutes} min")
    if reason:
        extras.append(reason)
    label = STATUS_LABELS[status_]
    return f"{label} ({', '.join(extras)})" if extras else label


def check_lines(
    db: Session,
    students: list[SchStudent],
    lines: list,
    *,
    company_id: UUID,
    not_on: Callable[[str], str],
) -> dict[str, str]:
    """Every problem with a register's lines at once, ``{field: message}``:
    a student listed twice, one who doesn't belong on it (``not_on(name)``
    says why), minutes late on a mark that isn't Late, and anyone left off."""
    by_id = {s.id: s for s in students}
    errors: dict[str, str] = {}
    seen: set[UUID] = set()
    strangers = [ln.student_id for ln in lines if ln.student_id not in by_id]
    names = (
        {
            s.id: s.full_name
            for s in db.query(SchStudent).filter(
                SchStudent.company_id == company_id, SchStudent.id.in_(strangers)
            )
        }
        if strangers
        else {}
    )
    for i, line in enumerate(lines):
        if line.student_id in seen:
            errors[f"lines.{i}.student_id"] = "This student is listed twice."
            continue
        seen.add(line.student_id)
        if line.student_id not in by_id:
            name = names.get(line.student_id)
            errors[f"lines.{i}.student_id"] = (
                not_on(name) if name else "Student not found."
            )
            continue
        if line.minutes_late is not None and line.status != AttendanceStatus.late:
            errors[f"lines.{i}.minutes_late"] = (
                "Minutes late can only be given when the student is marked Late."
            )
    missing = [s for s in students if s.id not in seen]
    if missing:
        listed = ", ".join(s.full_name for s in missing)
        errors["lines"] = (
            f"Missing from the register: {listed}."
            if len(missing) > 1
            else f"{listed} is missing from the register."
        )
    return errors


def refuse(errors: dict[str, str]) -> HTTPException:
    messages = list(dict.fromkeys(errors.values()))
    return HTTPException(
        status_code=HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"message": " ".join(messages), "fields": errors},
    )


def offline_stamp(
    db: Session, recorded_at: datetime | None, *, company_id: UUID
) -> datetime | None:
    """When an offline register was taken, never later than now (a device
    clock can be wrong), in the company's time zone."""
    if recorded_at is None:
        return None
    if recorded_at.tzinfo is None:
        recorded_at = recorded_at.replace(tzinfo=UTC)
    return min(recorded_at, datetime.now(UTC)).astimezone(company_zone(db, company_id))


def offline_text(offline_at: datetime) -> str:
    return (
        f"taken with no connection on {fmt_day(offline_at.date())} at "
        f"{offline_at:%H:%M} and sent when the device was back online"
    )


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
