"""Periods: the school day's bell times ("Period 1" 08:00–08:40, "Break").

Names and numbers are unique per school (names ignoring case and spacing,
CB-13); two active periods never overlap in time; a break takes no lessons.
A period the timetable uses is refused on delete with the count (CB-28) and
can be marked inactive instead.

A school can start from a ready-made day for its level (Primary, JHS, SHS;
``period_presets``): populating writes ordinary periods, edited like any other.
"""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import register_constraint_message, safe_commit
from core.validators import field_error, name_taken

from ..models import SchPeriod, SchTimetableSlot
from ..schemas import (
    PeriodCreate,
    PeriodPopulate,
    PeriodPresetOut,
    PeriodPresetsResponse,
    PeriodResponse,
    PeriodUpdate,
    PresetPeriodOut,
)
from . import period_presets
from .common import conflict, get_or_404
from .setup_presets import school_facts

register_constraint_message(
    "uq_sch_periods_name", "A period with this name already exists."
)
register_constraint_message(
    "uq_sch_periods_sequence", "A period with this number already exists."
)
register_constraint_message(
    "ck_sch_periods_times", "End time must be after Start time."
)


def _hm(value) -> str:
    return value.strftime("%H:%M")


def _lesson_counts(db: Session, company_id: UUID) -> dict[UUID, int]:
    return dict(
        db.query(SchTimetableSlot.period_id, func.count(SchTimetableSlot.id))
        .filter(SchTimetableSlot.company_id == company_id)
        .group_by(SchTimetableSlot.period_id)
        .all()
    )


def _lessons_in(db: Session, period_id: UUID) -> int:
    return (
        db.query(func.count(SchTimetableSlot.id))
        .filter(SchTimetableSlot.period_id == period_id)
        .scalar()
    )


def _lessons(n: int) -> str:
    return f"{n} lesson{'s' if n != 1 else ''}"


def _response(period: SchPeriod, counts: dict) -> PeriodResponse:
    return PeriodResponse(
        id=period.id,
        name=period.name,
        sequence=period.sequence,
        start_time=period.start_time,
        end_time=period.end_time,
        is_break=period.is_break,
        is_active=period.is_active,
        lesson_count=counts.get(period.id, 0),
    )


def list_periods(db: Session, *, company_id: UUID) -> list[PeriodResponse]:
    rows = (
        db.query(SchPeriod)
        .filter(SchPeriod.company_id == company_id)
        .order_by(SchPeriod.sequence, SchPeriod.start_time)
        .all()
    )
    counts = _lesson_counts(db, company_id)
    return [_response(p, counts) for p in rows]


def _check(
    db: Session,
    *,
    company_id: UUID,
    exclude_id: UUID | None,
    name: str,
    sequence: int,
    start,
    end,
    is_active: bool,
) -> None:
    if name_taken(
        db,
        SchPeriod.name,
        name,
        scope=(SchPeriod.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=SchPeriod.id,
    ):
        raise field_error("name", f"A period named '{name}' already exists.", 409)
    q = db.query(SchPeriod).filter(
        SchPeriod.company_id == company_id, SchPeriod.sequence == sequence
    )
    if exclude_id is not None:
        q = q.filter(SchPeriod.id != exclude_id)
    holder = q.first()
    if holder is not None:
        raise field_error(
            "sequence", f"Number {sequence} is already used by {holder.name}.", 409
        )
    if end <= start:
        raise field_error("end_time", "End time must be after Start time.")
    if not is_active:
        return
    q = db.query(SchPeriod).filter(
        SchPeriod.company_id == company_id,
        SchPeriod.is_active.is_(True),
        SchPeriod.start_time < end,
        SchPeriod.end_time > start,
    )
    if exclude_id is not None:
        q = q.filter(SchPeriod.id != exclude_id)
    other = q.order_by(SchPeriod.start_time).first()
    if other is not None:
        raise field_error(
            "start_time",
            f"These times overlap {other.name} "
            f"({_hm(other.start_time)}–{_hm(other.end_time)}).",
            409,
        )


def create_period(
    db: Session, data: PeriodCreate, *, company_id: UUID
) -> PeriodResponse:
    _check(
        db,
        company_id=company_id,
        exclude_id=None,
        name=data.name,
        sequence=data.sequence,
        start=data.start_time,
        end=data.end_time,
        is_active=data.is_active,
    )
    period = SchPeriod(company_id=company_id, **data.model_dump())
    db.add(period)
    safe_commit(db)
    db.refresh(period)
    return _response(period, {})


def update_period(
    db: Session, period_id: UUID, data: PeriodUpdate, *, company_id: UUID
) -> PeriodResponse:
    period = get_or_404(db, SchPeriod, period_id, company_id=company_id, label="Period")
    fields = data.model_dump(exclude_unset=True)
    labels = {
        "name": "Name",
        "sequence": "Number",
        "start_time": "Start time",
        "end_time": "End time",
        "is_break": "Break",
        "is_active": "Active",
    }
    for key, label in labels.items():
        if key in fields and fields[key] is None:
            raise field_error(key, f"{label} is required.")
    merged = {
        key: fields.get(key, getattr(period, key))
        for key in ("name", "sequence", "start_time", "end_time", "is_active")
    }
    _check(
        db,
        company_id=company_id,
        exclude_id=period.id,
        name=merged["name"],
        sequence=merged["sequence"],
        start=merged["start_time"],
        end=merged["end_time"],
        is_active=merged["is_active"],
    )
    if fields.get("is_break") and not period.is_break:
        used = _lessons_in(db, period.id)
        if used:
            raise field_error(
                "is_break",
                f"{period.name} has {_lessons(used)} on the timetable and can't "
                "become a break. Move those lessons first.",
                409,
            )
    for key, value in fields.items():
        setattr(period, key, value)
    safe_commit(db)
    db.refresh(period)
    return _response(period, _lesson_counts(db, company_id))


def delete_period(db: Session, period_id: UUID, *, company_id: UUID) -> None:
    period = get_or_404(db, SchPeriod, period_id, company_id=company_id, label="Period")
    used = _lessons_in(db, period.id)
    if used:
        raise conflict(
            f"{period.name} is used by {_lessons(used)} on the timetable and can't "
            "be deleted. Mark it inactive instead."
        )
    db.delete(period)
    safe_commit(db)


# ── Ready-made school days ───────────────────────────────────────────────────


def _detection(db: Session, company_id: UUID) -> period_presets.Detection:
    school_type, grade_levels = school_facts(db, company_id)
    return period_presets.detect(school_type, grade_levels)


def period_presets_for(db: Session, *, company_id: UUID) -> PeriodPresetsResponse:
    found = _detection(db, company_id)
    counts = _lesson_counts(db, company_id)
    existing = (
        db.query(func.count(SchPeriod.id))
        .filter(SchPeriod.company_id == company_id)
        .scalar()
    )
    presets = [
        PeriodPresetOut(
            key=preset.key,
            label=preset.label,
            description=preset.description,
            periods=[
                PresetPeriodOut(
                    name=name,
                    sequence=seq,
                    start_time=start,
                    end_time=end,
                    is_break=is_break,
                )
                for seq, (name, start, end, is_break) in enumerate(
                    period_presets.shifted(preset, None), start=1
                )
            ],
        )
        for preset in period_presets.PRESETS.values()
    ]
    return PeriodPresetsResponse(
        presets=presets,
        detected_levels=list(found.levels),
        recommended=found.recommended,
        reason=found.reason,
        existing=existing,
        in_use=sum(1 for n in counts.values() if n),
    )


def populate_periods(
    db: Session, data: PeriodPopulate, *, company_id: UUID
) -> list[PeriodResponse]:
    """Replace the school's periods with a ready-made day. Refused when the
    school has periods and ``replace`` isn't set, and when any of them has
    lessons on the timetable (those can't be deleted)."""
    preset = period_presets.PRESETS[data.preset]
    try:
        rows = period_presets.shifted(preset, data.start_time)
    except ValueError:
        raise field_error(
            "start_time",
            f"Starting at {_hm(data.start_time)}, the day would run past midnight. "
            "Choose an earlier start.",
        ) from None
    current = db.query(SchPeriod).filter(SchPeriod.company_id == company_id).all()
    if current:
        used = [
            name
            for (name,) in db.query(SchPeriod.name)
            .join(SchTimetableSlot, SchTimetableSlot.period_id == SchPeriod.id)
            .filter(SchPeriod.company_id == company_id)
            .group_by(SchPeriod.id, SchPeriod.name, SchPeriod.sequence)
            .order_by(SchPeriod.sequence)
            .all()
        ]
        if used:
            names = ", ".join(used)
            raise conflict(
                f"{names} {'has' if len(used) == 1 else 'have'} lessons on the "
                "timetable, so the periods can't be replaced. Edit them instead."
            )
        if not data.replace:
            raise conflict(
                f"The school already has {len(current)} "
                f"period{'s' if len(current) != 1 else ''}. "
                "Confirm to replace them."
            )
        for period in current:
            db.delete(period)
        db.flush()
    for seq, (name, start, end, is_break) in enumerate(rows, start=1):
        db.add(
            SchPeriod(
                company_id=company_id,
                name=name,
                sequence=seq,
                start_time=start,
                end_time=end,
                is_break=is_break,
                is_active=True,
            )
        )
    safe_commit(db)
    return list_periods(db, company_id=company_id)
