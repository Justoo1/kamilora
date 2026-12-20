"""The timetable: each class's weekly grid of lessons, one grid per term.

A lesson (``SchTimetableSlot``) is a class subject taught on a weekday in a
period. Its teacher starts as the class subject's teacher and its room as
the class's room; either can be changed for one lesson.

Rules, all checked before anything is written and reported together, each
under its row (``"{i}.field"``):

- the term is one of the class's academic year;
- the weekday is a school day; the period exists, is active and is not a
  break (a lesson already in a period that was later made inactive stays);
- the subject is taught in this class; a new placement needs an active
  teacher;
- a teacher or a room (compared ignoring case and spacing) is in one class
  at a time: a clash names the other class. Two partial unique indexes back
  this up.

A class's grid is saved whole and written to the class's audit trail in
words, one note per save. Publishing puts every lesson of a term on its
teacher's Calendar as a weekly series, written directly (no invitations) and
replaced whole on the next publish; a save removes the calendar events of
the lessons it removed or changed, so the calendar never shows a lesson that
no longer exists.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from api.v1.calendar.models import (
    AttendeeStatus,
    CalendarAttendee,
    CalendarEvent,
    CalendarRecurrence,
    RecurrenceFreq,
)
from api.v1.hr.models import Employee
from core.db import register_constraint_message, safe_commit, safe_flush
from core.validators import (
    company_today,
    company_zone,
    field_error,
    name_key,
    normalize_name,
)

from ..models import (
    SchClass,
    SchClassSubject,
    SchPeriod,
    SchTeacher,
    SchTeacherUnavailable,
    SchTerm,
    SchTimetableSlot,
)
from ..schemas import (
    PeriodsPlaced,
    PublishSkipped,
    Ref,
    TimetableCopy,
    TimetableCopyItem,
    TimetableCopyResult,
    TimetablePublishResult,
    TimetableResponse,
    TimetableSlotIn,
    TimetableSlotResponse,
    TimetableTerm,
)
from .closures import brief as closure_brief
from .common import (
    WEEKDAY_LABELS,
    closure_days,
    closures_between,
    get_or_404,
    get_or_422,
    post_note,
    school_days,
    unprocessable,
)

#: ``CalendarEvent.res_model`` of a published lesson; ``res_id`` is the slot.
EVENT_MODEL = "sch_timetable_slot"
RES_MODEL = SchClass.__chatter_model__
#: Seven days of twenty periods is more than any school has; a bigger body
#: is a mistake, not a timetable.
MAX_ROWS = 7 * 20

_RRULE_DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

register_constraint_message(
    "uq_sch_timetable_slots_cell",
    "This class already has a lesson in that period.",
)
register_constraint_message(
    "uq_sch_timetable_slots_teacher",
    "That teacher already teaches another class in that period.",
)
register_constraint_message(
    "uq_sch_timetable_slots_room",
    "That room is already used by another class in that period.",
)


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _cell(weekday: int, period: SchPeriod) -> str:
    return f"{WEEKDAY_LABELS[weekday]} {period.name}"


def _room_key(column):
    """``room`` compared the way ``name_key`` compares a typed value."""
    return func.lower(func.regexp_replace(func.trim(column), r"\s+", " ", "g"))


# ── Responses ─────────────────────────────────────────────────────────────────


def _term_out(term: SchTerm) -> TimetableTerm:
    return TimetableTerm(
        id=term.id,
        name=term.name,
        academic_year_id=term.academic_year_id,
        academic_year=term.academic_year.name,
        start_date=term.start_date,
        end_date=term.end_date,
    )


def _slot_out(
    slot: SchTimetableSlot, unavailable: set[tuple] | frozenset = frozenset()
) -> TimetableSlotResponse:
    cs = slot.class_subject
    return TimetableSlotResponse(
        id=slot.id,
        class_id=slot.class_id,
        class_name=slot.school_class.name,
        term_id=slot.term_id,
        weekday=slot.weekday,
        weekday_label=WEEKDAY_LABELS[slot.weekday],
        period_id=slot.period_id,
        period_name=slot.period.name,
        period_sequence=slot.period.sequence,
        start_time=slot.period.start_time,
        end_time=slot.period.end_time,
        class_subject_id=slot.class_subject_id,
        subject_id=cs.subject_id,
        subject_name=cs.subject.name,
        subject_code=cs.subject.code,
        teacher_id=slot.teacher_id,
        teacher_name=slot.teacher.name if slot.teacher else None,
        room=slot.room,
        pinned=slot.pinned,
        teacher_unavailable=(slot.teacher_id, slot.weekday, slot.period_id)
        in unavailable,
    )


def unavailable_times(db: Session, teacher_ids) -> set[tuple[UUID, int, UUID]]:
    """(teacher, weekday, period) of each time these teachers can't teach."""
    ids = {t for t in teacher_ids if t is not None}
    if not ids:
        return set()
    return {
        (r.teacher_id, r.weekday, r.period_id)
        for r in db.query(SchTeacherUnavailable).filter(
            SchTeacherUnavailable.teacher_id.in_(ids)
        )
    }


def _slots_query(db: Session, *, company_id: UUID, term_id: UUID):
    return (
        db.query(SchTimetableSlot)
        .join(SchPeriod, SchPeriod.id == SchTimetableSlot.period_id)
        .join(SchClass, SchClass.id == SchTimetableSlot.class_id)
        .filter(
            SchTimetableSlot.company_id == company_id,
            SchTimetableSlot.term_id == term_id,
        )
        .order_by(
            SchTimetableSlot.weekday,
            SchPeriod.sequence,
            func.lower(SchClass.name),
            SchTimetableSlot.id,
        )
    )


def _summary(db: Session, cls: SchClass, term_id: UUID) -> list[PeriodsPlaced]:
    placed = dict(
        db.query(SchTimetableSlot.class_subject_id, func.count(SchTimetableSlot.id))
        .filter(
            SchTimetableSlot.class_id == cls.id, SchTimetableSlot.term_id == term_id
        )
        .group_by(SchTimetableSlot.class_subject_id)
        .all()
    )
    rows = db.query(SchClassSubject).filter(SchClassSubject.class_id == cls.id).all()
    rows.sort(key=lambda r: (not r.subject.is_core, r.subject.name.lower()))
    return [
        PeriodsPlaced(
            class_subject_id=r.id,
            subject=Ref(id=r.subject.id, name=r.subject.name),
            subject_code=r.subject.code,
            teacher=Ref(id=r.teacher.id, name=r.teacher.name) if r.teacher else None,
            periods_per_week=r.periods_per_week,
            placed=placed.get(r.id, 0),
            double_periods=r.double_periods,
            room=r.room,
        )
        for r in rows
    ]


def _lesson_events(db: Session, company_id: UUID):
    return db.query(CalendarEvent).filter(
        CalendarEvent.company_id == company_id,
        CalendarEvent.res_model == EVENT_MODEL,
    )


def _term_slot_ids(term_id: UUID):
    return select(SchTimetableSlot.id).where(SchTimetableSlot.term_id == term_id)


def term_published(db: Session, *, company_id: UUID, term_id: UUID) -> bool:
    """Any lesson of the term is on a calendar."""
    query = _lesson_events(db, company_id).filter(
        CalendarEvent.res_id.in_(_term_slot_ids(term_id))
    )
    return db.query(query.exists()).scalar()


def _view(
    db: Session,
    *,
    company_id: UUID,
    term: SchTerm,
    title: str,
    slots: list[SchTimetableSlot],
    summary: list[PeriodsPlaced] | None = None,
    teacher_id: UUID | None = None,
) -> TimetableResponse:
    published_at = term.timetable_published_at
    changed_at = term.timetable_changed_at
    off = unavailable_times(db, {s.teacher_id for s in slots})
    return TimetableResponse(
        term=_term_out(term),
        title=title,
        school_days=school_days(db, company_id),
        slots=[_slot_out(s, off) for s in slots],
        summary=summary or [],
        calendar_published=term_published(db, company_id=company_id, term_id=term.id),
        calendar_needs_publish=bool(
            published_at and changed_at and changed_at > published_at
        ),
        calendar_published_at=published_at,
        teacher_id=teacher_id,
        closures=[
            closure_brief(c)
            for c in closures_between(db, company_id, term.start_date, term.end_date)
        ],
    )


# ── Calendar events of lessons ────────────────────────────────────────────────


def _drop_events(db: Session, company_id: UUID, condition) -> int:
    """Delete the lesson events matching ``condition`` and their series.
    Attendees and alarms go with them (``ON DELETE CASCADE``)."""
    query = _lesson_events(db, company_id).filter(condition)
    series = [
        rid
        for (rid,) in query.with_entities(CalendarEvent.recurrence_id).distinct()
        if rid is not None
    ]
    removed = query.delete(synchronize_session=False)
    if series:
        db.query(CalendarRecurrence).filter(CalendarRecurrence.id.in_(series)).delete(
            synchronize_session=False
        )
    return removed


def drop_slot_events(db: Session, *, company_id: UUID, slot_ids: list[UUID]) -> int:
    if not slot_ids:
        return 0
    return _drop_events(db, company_id, CalendarEvent.res_id.in_(slot_ids))


def drop_class_events(db: Session, *, company_id: UUID, class_id: UUID) -> int:
    """Before a class is deleted: its lessons leave the calendar with it."""
    slots = select(SchTimetableSlot.id).where(SchTimetableSlot.class_id == class_id)
    return _drop_events(db, company_id, CalendarEvent.res_id.in_(slots))


# ── Checking a grid ───────────────────────────────────────────────────────────


class _Grid:
    """The rows of one class's grid, resolved (defaults applied) and checked.
    ``errors`` maps ``"{i}.field"`` to the message for that cell; ``messages``
    is the same, prefixed with the cell, for the banner."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.errors: dict[str, str] = {}
        self.messages: list[str] = []

    def error(self, i: int, field: str, where: str, message: str) -> None:
        key = f"{i}.{field}"
        if key not in self.errors:
            self.errors[key] = message
        line = f"{where}: {message}"
        if line not in self.messages:
            self.messages.append(line)

    def raise_errors(self) -> None:
        if self.errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"message": " ".join(self.messages), "fields": self.errors},
            )


def _check_grid(
    db: Session,
    *,
    company_id: UUID,
    cls: SchClass,
    term: SchTerm,
    rows: list[TimetableSlotIn],
    existing: dict[tuple[int, UUID], SchTimetableSlot],
) -> _Grid:
    grid = _Grid()
    days = set(school_days(db, company_id))
    periods = {
        p.id: p
        for p in db.query(SchPeriod).filter(
            SchPeriod.company_id == company_id,
            SchPeriod.id.in_({r.period_id for r in rows}),
        )
    }
    class_subjects = {
        cs.id: cs
        for cs in db.query(SchClassSubject).filter(SchClassSubject.class_id == cls.id)
    }

    def wants(row: TimetableSlotIn, field: str) -> bool:
        return field in row.model_fields_set

    teacher_ids = {r.teacher_id for r in rows if wants(r, "teacher_id")}
    teacher_ids |= {cs.teacher_id for cs in class_subjects.values()}
    teacher_ids.discard(None)
    teachers = {
        t.id: t
        for t in db.query(SchTeacher).filter(
            SchTeacher.company_id == company_id, SchTeacher.id.in_(teacher_ids)
        )
    }

    # Where every teacher and room already is this term, in other classes.
    busy_teacher: dict[tuple, str] = {}
    busy_room: dict[tuple, str] = {}
    others = (
        db.query(SchTimetableSlot)
        .filter(
            SchTimetableSlot.company_id == company_id,
            SchTimetableSlot.term_id == term.id,
            SchTimetableSlot.class_id != cls.id,
        )
        .all()
    )
    for s in others:
        if s.teacher_id is not None:
            busy_teacher[(s.weekday, s.period_id, s.teacher_id)] = s.school_class.name
        if s.room:
            busy_room[(s.weekday, s.period_id, name_key(s.room))] = s.school_class.name

    seen: set[tuple[int, UUID]] = set()
    for i, row in enumerate(rows):
        period = periods.get(row.period_id)
        day = WEEKDAY_LABELS[row.weekday]
        where = _cell(row.weekday, period) if period else f"Row {i + 1}"
        key = (row.weekday, row.period_id)
        current = existing.get(key)

        if row.weekday not in days:
            grid.error(i, "weekday", where, f"{day} is not a school day.")
        if period is None:
            grid.error(i, "period_id", where, "Period not found.")
        elif period.is_break:
            grid.error(
                i,
                "period_id",
                where,
                f"{period.name} is a break; no lesson can be placed in it.",
            )
        elif not period.is_active and current is None:
            grid.error(i, "period_id", where, f"{period.name} is inactive.")
        if key in seen:
            grid.error(
                i, "period_id", where, "This timetable already has a lesson then."
            )
        seen.add(key)

        cs = class_subjects.get(row.class_subject_id)
        if cs is None:
            grid.error(
                i,
                "class_subject_id",
                where,
                f"This subject isn't taught in {cls.name}.",
            )
        teacher_id = (
            row.teacher_id
            if wants(row, "teacher_id")
            else (cs.teacher_id if cs is not None else None)
        )
        room = (
            row.room
            if wants(row, "room")
            else normalize_name((cs.room if cs is not None else None) or cls.room)
            or None
        )
        pinned = (
            row.pinned
            if wants(row, "pinned")
            else (current.pinned if current is not None else False)
        )
        teacher = teachers.get(teacher_id) if teacher_id is not None else None
        if teacher_id is not None and teacher is None:
            grid.error(i, "teacher_id", where, "Teacher not found.")
        elif teacher is not None:
            unchanged = current is not None and current.teacher_id == teacher.id
            if not teacher.is_active and not unchanged:
                grid.error(i, "teacher_id", where, f"{teacher.name} is inactive.")
            other = busy_teacher.get((row.weekday, row.period_id, teacher.id))
            if other:
                grid.error(
                    i,
                    "teacher_id",
                    where,
                    f"{teacher.name} already teaches {other} then.",
                )
        if room:
            other = busy_room.get((row.weekday, row.period_id, name_key(room)))
            if other:
                grid.error(i, "room", where, f"{room} is used by {other} then.")

        grid.rows.append(
            {
                "weekday": row.weekday,
                "period": period,
                "class_subject": cs,
                "teacher": teacher,
                "room": room,
                "pinned": pinned,
            }
        )
    return grid


def _class_term(db: Session, cls: SchClass, term_id: UUID, *, company_id: UUID):
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    if term.academic_year_id != cls.academic_year_id:
        raise field_error(
            "term_id",
            f"{term.name} is a term of {term.academic_year.name}, not of {cls.name}'s "
            f"academic year ({cls.academic_year.name}).",
        )
    return term


def _describe(subject: str, teacher: str | None, room: str | None) -> str:
    extra = ", ".join(p for p in (teacher, room) if p)
    return f"{subject} ({extra})" if extra else subject


# ── Reads ─────────────────────────────────────────────────────────────────────


def get_timetable(
    db: Session,
    *,
    company_id: UUID,
    term_id: UUID,
    class_id: UUID | None = None,
    teacher_id: UUID | None = None,
    room: str | None = None,
) -> TimetableResponse:
    room = normalize_name(room)
    picked = [x for x in (class_id, teacher_id, room) if x is not None]
    if len(picked) != 1:
        raise unprocessable("Show the timetable of one class, one teacher or one room.")
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    query = _slots_query(db, company_id=company_id, term_id=term.id)
    summary = None
    if class_id is not None:
        cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
        _class_term(db, cls, term.id, company_id=company_id)
        query = query.filter(SchTimetableSlot.class_id == cls.id)
        title = cls.name
        summary = _summary(db, cls, term.id)
    elif teacher_id is not None:
        teacher = get_or_404(
            db, SchTeacher, teacher_id, company_id=company_id, label="Teacher"
        )
        query = query.filter(SchTimetableSlot.teacher_id == teacher.id)
        title = teacher.name
    else:
        query = query.filter(_room_key(SchTimetableSlot.room) == name_key(room))
        title = room
    slots = query.all()
    if room is not None and slots:
        title = slots[0].room
    return _view(
        db,
        company_id=company_id,
        term=term,
        title=title,
        slots=slots,
        teacher_id=teacher_id,
        summary=summary,
    )


def my_timetable(
    db: Session, *, company_id: UUID, user_id: UUID, term_id: UUID | None
) -> TimetableResponse:
    """The signed-in user's own lessons, found through their HR employee
    record. Someone who isn't a teacher gets an empty grid."""
    if term_id is not None:
        term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    else:
        term = (
            db.query(SchTerm)
            .filter(SchTerm.company_id == company_id, SchTerm.is_current.is_(True))
            .first()
        )
        if term is None:
            raise field_error("term_id", "There is no current term. Pick a term.")
    teacher = (
        db.query(SchTeacher)
        .join(Employee, Employee.id == SchTeacher.employee_id)
        .filter(SchTeacher.company_id == company_id, Employee.user_id == user_id)
        .first()
    )
    slots: list[SchTimetableSlot] = []
    if teacher is not None:
        slots = (
            _slots_query(db, company_id=company_id, term_id=term.id)
            .filter(SchTimetableSlot.teacher_id == teacher.id)
            .all()
        )
    return _view(
        db,
        company_id=company_id,
        term=term,
        title=teacher.name if teacher is not None else "",
        slots=slots,
        teacher_id=teacher.id if teacher is not None else None,
    )


# ── Saving a class's grid ─────────────────────────────────────────────────────


def set_class_timetable(
    db: Session,
    class_id: UUID,
    term_id: UUID,
    rows: list[TimetableSlotIn],
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> TimetableResponse:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    term = _class_term(db, cls, term_id, company_id=company_id)
    if len(rows) > MAX_ROWS:
        raise unprocessable(f"A timetable can have at most {MAX_ROWS} lessons.")

    existing = {
        (s.weekday, s.period_id): s
        for s in db.query(SchTimetableSlot).filter(
            SchTimetableSlot.class_id == cls.id, SchTimetableSlot.term_id == term.id
        )
    }
    grid = _check_grid(
        db, company_id=company_id, cls=cls, term=term, rows=rows, existing=existing
    )
    grid.raise_errors()

    wanted = {(r["weekday"], r["period"].id): r for r in grid.rows}
    changes: list[tuple[tuple, str]] = []
    touched: list[UUID] = []

    for key, slot in existing.items():
        if key in wanted:
            continue
        where = _cell(slot.weekday, slot.period)
        changes.append(
            (
                (slot.weekday, slot.period.sequence),
                f"Removed {where}: {slot.class_subject.subject.name}",
            )
        )
        touched.append(slot.id)
        db.delete(slot)
    safe_flush(db)

    for key, r in wanted.items():
        period, cs, teacher, room = (
            r["period"],
            r["class_subject"],
            r["teacher"],
            r["room"],
        )
        teacher_id = teacher.id if teacher else None
        pinned = r["pinned"]
        where = _cell(r["weekday"], period)
        order = (r["weekday"], period.sequence)
        subject = cs.subject.name
        slot = existing.get(key)
        if slot is None:
            db.add(
                SchTimetableSlot(
                    company_id=company_id,
                    class_id=cls.id,
                    term_id=term.id,
                    weekday=r["weekday"],
                    period_id=period.id,
                    class_subject_id=cs.id,
                    teacher_id=teacher_id,
                    room=room,
                    pinned=pinned,
                )
            )
            name = teacher.name if teacher else None
            pin = ", pinned" if pinned else ""
            changes.append(
                (order, f"Added {where}: {_describe(subject, name, room)}{pin}")
            )
            continue
        lines = []
        if slot.class_subject_id != cs.id:
            lines.append(f"{where}: {slot.class_subject.subject.name} → {subject}")
        if slot.teacher_id != teacher_id:
            old = slot.teacher.name if slot.teacher else "no teacher"
            new = teacher.name if teacher else "no teacher"
            lines.append(f"{where}: {subject} teacher {old} → {new}")
        if (slot.room or None) != room:
            lines.append(
                f"{where}: {subject} room {slot.room or 'no room'} → {room or 'no room'}"
            )
        if slot.pinned != pinned:
            lines.append(f"{where}: {subject} {'pinned' if pinned else 'unpinned'}")
        if lines:
            changes.extend((order, line) for line in lines)
            # A pin alone doesn't change the lesson on the calendar.
            if (slot.class_subject_id, slot.teacher_id, slot.room or None) != (
                cs.id,
                teacher_id,
                room,
            ):
                touched.append(slot.id)
            slot.class_subject_id = cs.id
            slot.teacher_id = teacher_id
            slot.room = room
            slot.pinned = pinned
    safe_flush(db)
    # A removed or changed lesson leaves the calendar now; publishing again
    # puts the new grid on it.
    drop_slot_events(db, company_id=company_id, slot_ids=touched)

    if changes:
        # Pins alone change nothing on the calendar.
        if touched or any(k not in existing for k in wanted):
            term.timetable_changed_at = datetime.now(UTC)
        changes.sort(key=lambda c: c[0])
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=cls.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Timetable for {term.name} changed:\n"
            + "\n".join(line for _, line in changes),
        )
    else:
        safe_commit(db)
    db.expire_all()
    slots = (
        _slots_query(db, company_id=company_id, term_id=term.id)
        .filter(SchTimetableSlot.class_id == cls.id)
        .all()
    )
    return _view(
        db,
        company_id=company_id,
        term=term,
        title=cls.name,
        slots=slots,
        summary=_summary(db, cls, term.id),
    )


# ── Copying a term's grids into another term ──────────────────────────────────


def check_grid_rows(
    db: Session,
    *,
    company_id: UUID,
    cls: SchClass,
    term: SchTerm,
    rows: list[TimetableSlotIn],
) -> _Grid:
    """The clash checks for lessons going into an empty grid (a copy)."""
    return _check_grid(
        db, company_id=company_id, cls=cls, term=term, rows=rows, existing={}
    )


def place_rows(
    db: Session, *, company_id: UUID, cls: SchClass, term: SchTerm, grid: _Grid
) -> None:
    """Add a checked grid's lessons and mark the term as changed. The caller
    commits (a Chatter note does)."""
    for r in grid.rows:
        db.add(
            SchTimetableSlot(
                company_id=company_id,
                class_id=cls.id,
                term_id=term.id,
                weekday=r["weekday"],
                period_id=r["period"].id,
                class_subject_id=r["class_subject"].id,
                teacher_id=r["teacher"].id if r["teacher"] else None,
                room=r["room"],
                pinned=r["pinned"],
            )
        )
    safe_flush(db)
    term.timetable_changed_at = datetime.now(UTC)


def copy_timetable(
    db: Session,
    term_id: UUID,
    data: TimetableCopy,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> TimetableCopyResult:
    """Each class's grid of ``source_term_id`` becomes its grid of this term,
    for classes with no lesson in this term yet. The source is a term of the
    same academic year (a class belongs to one year). A class whose copy
    would clash with a grid already in this term is skipped with the reason."""
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    source = get_or_422(
        db,
        SchTerm,
        data.source_term_id,
        company_id=company_id,
        label="Term",
        field="source_term_id",
    )
    if source.id == term.id:
        raise field_error("source_term_id", "Pick another term to copy from.")
    if source.academic_year_id != term.academic_year_id:
        raise field_error(
            "source_term_id",
            f"{source.name} is a term of {source.academic_year.name}. Copy from a "
            f"term of {term.academic_year.name}.",
        )

    query = db.query(SchClass).filter(SchClass.company_id == company_id)
    if data.class_ids is not None:
        wanted_ids = set(data.class_ids)
        query = query.filter(SchClass.id.in_(wanted_ids))
    else:
        query = query.filter(
            SchClass.academic_year_id == term.academic_year_id,
            SchClass.id.in_(
                select(SchTimetableSlot.class_id).where(
                    SchTimetableSlot.term_id == source.id
                )
            ),
        )
    classes = query.order_by(func.lower(SchClass.name), SchClass.id).all()
    if data.class_ids is not None and len(classes) != len(wanted_ids):
        raise field_error("class_ids", "Class not found.")

    result = TimetableCopyResult()

    def skip(cls: SchClass, reason: str) -> None:
        result.skipped.append(
            TimetableCopyItem(class_id=cls.id, class_name=cls.name, reason=reason)
        )

    for cls in classes:
        if cls.academic_year_id != term.academic_year_id:
            skip(cls, f"{cls.name} is a class of {cls.academic_year.name}.")
            continue
        already = (
            db.query(func.count(SchTimetableSlot.id))
            .filter(
                SchTimetableSlot.class_id == cls.id,
                SchTimetableSlot.term_id == term.id,
            )
            .scalar()
        )
        if already:
            skip(cls, f"{cls.name} already has a timetable for {term.name}.")
            continue
        source_slots = (
            db.query(SchTimetableSlot)
            .filter(
                SchTimetableSlot.class_id == cls.id,
                SchTimetableSlot.term_id == source.id,
            )
            .all()
        )
        if not source_slots:
            skip(cls, f"{cls.name} has no timetable for {source.name}.")
            continue
        rows = [
            TimetableSlotIn(
                weekday=s.weekday,
                period_id=s.period_id,
                class_subject_id=s.class_subject_id,
                teacher_id=s.teacher_id,
                room=s.room,
                pinned=s.pinned,
            )
            for s in source_slots
        ]
        grid = check_grid_rows(db, company_id=company_id, cls=cls, term=term, rows=rows)
        if grid.errors:
            skip(cls, " ".join(grid.messages))
            continue
        place_rows(db, company_id=company_id, cls=cls, term=term, grid=grid)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=cls.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Timetable for {term.name} copied from {source.name}: "
            f"{_plural(len(rows), 'lesson')}.",
        )
        result.copied.append(
            TimetableCopyItem(class_id=cls.id, class_name=cls.name, lessons=len(rows))
        )
    return result


# ── Publishing to teachers' calendars ─────────────────────────────────────────


def _lesson_dates(term: SchTerm, weekday: int) -> list[date]:
    day = term.start_date + timedelta(days=(weekday - term.start_date.weekday()) % 7)
    dates = []
    while day <= term.end_date:
        dates.append(day)
        day += timedelta(days=7)
    return dates


def publish_timetable(
    db: Session, term_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> TimetablePublishResult:
    """Every lesson of the term on its teacher's calendar: one weekly series
    per lesson from the term's first such weekday to its last day, at the
    period's times in the company's time zone, leaving out the days of a
    school closure (a lesson with no day left is skipped). Lesson events this term
    published before, and those of lessons that no longer exist, are
    replaced, so publishing twice gives the same calendar. Events are
    written directly: nobody is sent an invitation."""
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    zone = company_zone(db, company_id)

    removed = _drop_events(
        db,
        company_id,
        or_(
            CalendarEvent.res_id.in_(_term_slot_ids(term.id)),
            CalendarEvent.res_id.is_(None),
            ~CalendarEvent.res_id.in_(select(SchTimetableSlot.id)),
        ),
    )
    safe_flush(db)

    slots = _slots_query(db, company_id=company_id, term_id=term.id).all()
    closed = closure_days(db, company_id, term.start_date, term.end_date)
    skipped: list[PublishSkipped] = []
    plans: list[tuple[SchTimetableSlot, UUID, list[date]]] = []
    for slot in slots:
        teacher = slot.teacher
        user_id = teacher.employee.user_id if teacher and teacher.employee else None
        every = _lesson_dates(term, slot.weekday)
        # No lesson on a day the school is closed.
        dates = [day for day in every if day not in closed]
        reason = None
        if teacher is None:
            reason = "No teacher."
        elif user_id is None:
            reason = f"{teacher.name} has no user account."
        elif not every:
            reason = f"{term.name} has no {WEEKDAY_LABELS[slot.weekday]}."
        elif not dates:
            names = ", ".join(dict.fromkeys(closed[day].name for day in every))
            reason = (
                f"Every {WEEKDAY_LABELS[slot.weekday]} of {term.name} is a "
                f"school closure ({names})."
            )
        if reason:
            skipped.append(
                PublishSkipped(
                    slot_id=slot.id,
                    class_name=slot.school_class.name,
                    weekday_label=WEEKDAY_LABELS[slot.weekday],
                    period_name=slot.period.name,
                    subject_name=slot.class_subject.subject.name,
                    teacher_name=teacher.name if teacher else None,
                    reason=reason,
                )
            )
            continue
        plans.append((slot, user_id, dates))

    def at(day: date, moment) -> datetime:
        return datetime.combine(day, moment, tzinfo=zone).astimezone(UTC)

    # The series first, then their events, then each series' first event:
    # the two tables point at each other.
    series: list[tuple[CalendarRecurrence, SchTimetableSlot, UUID, list[date]]] = []
    for slot, user_id, dates in plans:
        rec = CalendarRecurrence(
            id=uuid.uuid4(),
            company_id=company_id,
            freq=RecurrenceFreq.weekly,
            interval=1,
            weekdays=_RRULE_DAYS[slot.weekday],
            until=at(dates[-1], slot.period.end_time),
        )
        db.add(rec)
        series.append((rec, slot, user_id, dates))
    safe_flush(db)

    events_created = 0
    firsts: dict[UUID, UUID] = {}
    for rec, slot, user_id, dates in series:
        subject = slot.class_subject.subject.name
        for seq, day in enumerate(dates):
            event_id = uuid.uuid4()
            db.add(
                CalendarEvent(
                    id=event_id,
                    company_id=company_id,
                    owner_id=actor_id,
                    title=f"{subject} — {slot.school_class.name}"[:255],
                    description=f"{term.name} timetable, {slot.period.name}.",
                    location=slot.room,
                    start_at=at(day, slot.period.start_time),
                    end_at=at(day, slot.period.end_time),
                    all_day=False,
                    timezone=zone.key,
                    allow_overtime=True,
                    recurrence_id=rec.id,
                    recurrence_seq=seq,
                    is_recurrence_base=seq == 0,
                    res_model=EVENT_MODEL,
                    res_id=slot.id,
                )
            )
            db.add(
                CalendarAttendee(
                    company_id=company_id,
                    event_id=event_id,
                    user_id=user_id,
                    status=AttendeeStatus.accepted,
                    is_organizer=user_id == actor_id,
                )
            )
            if seq == 0:
                firsts[rec.id] = event_id
            events_created += 1
    safe_flush(db)
    for rec, *_ in series:
        rec.base_event_id = firsts[rec.id]
    term.timetable_published_at = datetime.now(UTC)
    safe_commit(db)

    return TimetablePublishResult(
        term=Ref(id=term.id, name=term.name),
        lessons_published=len(plans),
        events_created=events_created,
        teachers=len({user_id for _, user_id, _ in plans}),
        events_removed=removed,
        skipped=skipped,
    )


def follow_teacher_change(
    db: Session,
    cs: SchClassSubject,
    old_teacher_id: UUID | None,
    new_teacher: SchTeacher | None,
    *,
    company_id: UUID,
    field: str,
) -> list[str]:
    """A class subject's teacher changed: its lessons that still had the old
    teacher (they followed the subject's teacher) move to the new one, in
    every term that hasn't ended. Ended terms keep who taught them.

    A lesson that would put the new teacher in two classes at once refuses
    the change, naming the other class. Moved lessons leave the calendar and
    their terms need publishing again. Returns the lines for the class's
    audit note; nothing is committed."""
    today = company_today(db, company_id)
    follows = (
        SchTimetableSlot.teacher_id.is_(None)
        if old_teacher_id is None
        else SchTimetableSlot.teacher_id == old_teacher_id
    )
    slots = (
        db.query(SchTimetableSlot)
        .join(SchTerm, SchTerm.id == SchTimetableSlot.term_id)
        .filter(
            SchTimetableSlot.class_subject_id == cs.id,
            SchTerm.end_date >= today,
            follows,
        )
        .all()
    )
    if not slots:
        return []
    new_id = new_teacher.id if new_teacher is not None else None
    if new_teacher is not None:
        clash = (
            db.query(SchTimetableSlot)
            .filter(
                SchTimetableSlot.company_id == company_id,
                SchTimetableSlot.teacher_id == new_id,
                SchTimetableSlot.class_id != cs.class_id,
                or_(
                    *(
                        and_(
                            SchTimetableSlot.term_id == s.term_id,
                            SchTimetableSlot.weekday == s.weekday,
                            SchTimetableSlot.period_id == s.period_id,
                        )
                        for s in slots
                    )
                ),
            )
            .order_by(SchTimetableSlot.weekday)
            .first()
        )
        if clash is not None:
            raise field_error(
                field,
                f"{new_teacher.name} already teaches {clash.school_class.name} on "
                f"{_cell(clash.weekday, clash.period)} in {clash.term.name}, when "
                f"this class has {cs.subject.name}. Change one of the two lessons "
                "on the timetable first.",
                409,
            )

    per_term: dict[UUID, tuple[SchTerm, int]] = {}
    for s in slots:
        s.teacher_id = new_id
        term, n = per_term.get(s.term_id, (s.term, 0))
        per_term[s.term_id] = (term, n + 1)
    safe_flush(db)
    drop_slot_events(db, company_id=company_id, slot_ids=[s.id for s in slots])
    now = datetime.now(UTC)
    who = new_teacher.name if new_teacher is not None else "no teacher"
    lines = []
    for term, n in sorted(per_term.values(), key=lambda tn: tn[0].start_date):
        term.timetable_changed_at = now
        lines.append(
            f"Timetable for {term.name}: {_plural(n, cs.subject.name + ' lesson')} "
            f"now with {who}"
        )
    return lines


def class_subject_lessons(db: Session, class_subject_ids: list[UUID]) -> dict:
    """Lessons placed per class subject, every term (for refusing a delete)."""
    if not class_subject_ids:
        return {}
    return dict(
        db.query(SchTimetableSlot.class_subject_id, func.count(SchTimetableSlot.id))
        .filter(SchTimetableSlot.class_subject_id.in_(class_subject_ids))
        .group_by(SchTimetableSlot.class_subject_id)
        .all()
    )
