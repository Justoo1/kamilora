"""Lesson registers: the register of one class for one lesson (a period on a
school day), the day register worked out from them, the day's lessons and
the lesson register list.

A day's lessons are the class's timetable slots for the term holding the
date, on that weekday, in active periods that aren't breaks. A lesson
register keeps its own subject and teacher: the class's grid is saved whole
and a lesson taken off it is deleted, but the register of a lesson that was
taught stays, and is read and corrected as it was taken.

Who is on a lesson's register: the class's students on that day
(``common.in_class_on``); an elective subject (``SchSubject.is_core`` false)
only the students who take it (``sch_student_subjects``). The rule is
mirrored on the device in ``frontend/lib/offline/roster.ts``.

In the "by lesson" mode each student's mark for the day is their mark on the
first lesson of the day that lists them (by period order): ``derive_day``
rewrites the class's day register (``from_lessons``) after every lesson
register saved or deleted, in the same transaction, so the board, summaries,
portal and absence emails carry on reading day registers.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from math import ceil
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session, aliased

from api.v1.hr.models import Employee
from api.v1.school.models import (
    SchAcademicYear,
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchPeriod,
    SchStudent,
    SchStudentSubject,
    SchSubject,
    SchTeacher,
    SchTerm,
    SchTimetableSlot,
)
from api.v1.school.services.common import (
    WEEKDAY_LABELS,
    closure_days,
    current_year,
    get_or_404,
    post_note,
    school_days,
)
from api.v1.school.services.photos import photo_version
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User
from core.db import safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_zone, field_error

from ..models import (
    AttendanceMode,
    AttendanceStatus,
    AttLessonLine,
    AttLessonRegister,
    AttLine,
    AttRegister,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    DayLesson,
    LessonDay,
    LessonRegisterListItem,
    LessonSheet,
    PeriodRef,
    Ref,
    SheetLine,
    SheetSave,
    StatusCounts,
)
from .common import (
    check_lines,
    counts_of,
    counts_text,
    day_problem,
    fmt_day,
    in_class_on,
    mark_text,
    offline_stamp,
    offline_text,
    refuse,
    student_order,
    today,
    user_name,
    user_ref,
)
from .notices import (
    send_absence_notices,
    send_skip_notices,
    skip_notices_enabled,
)
from .settings import Caller, mode_of

RES_MODEL = AttLessonRegister.__chatter_model__
DAY_MODEL = AttRegister.__chatter_model__
CLASS_MODEL = SchClass.__chatter_model__

ONLY_OWN_LESSONS = "You can only take the register of the lessons you teach."
NO_TEACHER = (
    "This lesson has no teacher on the timetable. An Attendance Manager can "
    "take its register."
)
DAILY_MODE = (
    "This school takes the register once a day. An Attendance Manager can "
    "switch on lesson registers in Attendance → Settings."
)


# ── Lookups ───────────────────────────────────────────────────────────────────


def period_ref(period: SchPeriod) -> PeriodRef:
    return PeriodRef(
        id=period.id,
        name=period.name,
        sequence=period.sequence,
        start_time=period.start_time,
        end_time=period.end_time,
    )


def teacher_ref(teacher: SchTeacher | None) -> Ref | None:
    if teacher is None or not teacher.name:
        return None
    return Ref(id=teacher.id, name=teacher.name)


def subject_name(cs: SchClassSubject | None) -> str:
    return cs.subject.name if cs is not None and cs.subject is not None else ""


def is_elective(cs: SchClassSubject | None) -> bool:
    return cs is not None and cs.subject is not None and not cs.subject.is_core


def slot_teacher(slot: SchTimetableSlot) -> SchTeacher | None:
    """The lesson's teacher: the slot's, else its class subject's."""
    if slot.teacher is not None:
        return slot.teacher
    return slot.class_subject.teacher if slot.class_subject is not None else None


def slots_query(db: Session, *, company_id: UUID, weekday: int):
    """Lessons on a weekday: active periods that aren't breaks."""
    return (
        db.query(SchTimetableSlot)
        .join(SchPeriod, SchPeriod.id == SchTimetableSlot.period_id)
        .filter(
            SchTimetableSlot.company_id == company_id,
            SchTimetableSlot.weekday == weekday,
            SchPeriod.is_active.is_(True),
            SchPeriod.is_break.is_(False),
        )
    )


def find_slot(
    db: Session,
    cls: SchClass,
    term: SchTerm | None,
    day: date,
    period_id: UUID,
    *,
    company_id: UUID,
) -> SchTimetableSlot | None:
    if term is None:
        return None
    return (
        slots_query(db, company_id=company_id, weekday=day.weekday())
        .filter(
            SchTimetableSlot.class_id == cls.id,
            SchTimetableSlot.term_id == term.id,
            SchTimetableSlot.period_id == period_id,
        )
        .first()
    )


def find_lesson_register(
    db: Session, class_id: UUID, day: date, period_id: UUID, *, company_id: UUID
) -> AttLessonRegister | None:
    return (
        db.query(AttLessonRegister)
        .filter(
            AttLessonRegister.company_id == company_id,
            AttLessonRegister.class_id == class_id,
            AttLessonRegister.date == day,
            AttLessonRegister.period_id == period_id,
        )
        .first()
    )


def lesson_roster(
    db: Session, cls: SchClass, cs: SchClassSubject, day: date
) -> list[SchStudent]:
    """The students on a lesson's register: the class's on that day, and for
    an elective only those who take it."""
    query = (
        db.query(SchStudent)
        .join(SchEnrollment, SchEnrollment.student_id == SchStudent.id)
        .filter(SchEnrollment.class_id == cls.id, *in_class_on(day))
    )
    if is_elective(cs):
        query = query.join(
            SchStudentSubject,
            and_(
                SchStudentSubject.student_id == SchStudent.id,
                SchStudentSubject.class_subject_id == cs.id,
            ),
        )
    return query.order_by(*student_order()).all()


@dataclass
class Lesson:
    """What the sheet for (class, day, period) is about: the timetable's
    lesson, the register taken for it, or both."""

    cls: SchClass
    day: date
    period: SchPeriod
    term: SchTerm | None
    why_not: str | None
    slot: SchTimetableSlot | None
    register: AttLessonRegister | None

    @property
    def class_subject(self) -> SchClassSubject:
        # A register keeps the subject it was taken for.
        if self.register is not None:
            return self.register.class_subject
        assert self.slot is not None
        return self.slot.class_subject

    @property
    def teacher(self) -> SchTeacher | None:
        """Whose lesson it is: the timetable's teacher while the lesson is on
        the timetable with the register's subject, else the register's."""
        if self.slot is not None and (
            self.register is None
            or self.slot.class_subject_id == self.register.class_subject_id
        ):
            return slot_teacher(self.slot)
        return self.register.teacher if self.register is not None else None

    @property
    def room(self) -> str | None:
        if self.slot is not None:
            return self.slot.room or self.cls.room
        return self.cls.room


def load_lesson(
    db: Session, class_id: UUID, day: date, period_id: UUID, *, company_id: UUID
) -> Lesson:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    period = get_or_404(db, SchPeriod, period_id, company_id=company_id, label="Period")
    term, why_not = day_problem(
        db,
        company_id=company_id,
        year=cls.academic_year,
        day=day,
        today=today(db, company_id),
    )
    register = find_lesson_register(db, cls.id, day, period.id, company_id=company_id)
    slot = find_slot(db, cls, term, day, period.id, company_id=company_id)
    if register is None and slot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"{cls.name} has no lesson in {period.name} on "
                f"{WEEKDAY_LABELS[day.weekday()]} {fmt_day(day)}."
            ),
        )
    return Lesson(
        cls=cls,
        day=day,
        period=period,
        term=register.term if register is not None else term,
        why_not=why_not,
        slot=slot,
        register=register,
    )


def lesson_label(register_or_lesson) -> str:
    """ "Mathematics, Period 2"."""
    if isinstance(register_or_lesson, Lesson):
        return (
            f"{subject_name(register_or_lesson.class_subject)}, "
            f"{register_or_lesson.period.name}"
        )
    return f"{register_or_lesson.subject_name}, {register_or_lesson.period.name}"


# ── The sheet ─────────────────────────────────────────────────────────────────


def _may(caller: Caller, lesson: Lesson) -> tuple[bool, str | None]:
    verb = "update" if lesson.register is not None else "create"
    if not caller.has(verb):
        return False, (
            "You can read registers but not correct them."
            if verb == "update"
            else "You can read registers but not take them."
        )
    teacher = lesson.teacher
    if caller.may_take(teacher.id if teacher is not None else None):
        return True, None
    return False, NO_TEACHER if teacher is None else ONLY_OWN_LESSONS


def build_lesson_sheet(
    db: Session, lesson: Lesson, *, company_id: UUID, caller: Caller
) -> LessonSheet:
    cls, day, register = lesson.cls, lesson.day, lesson.register
    cs = lesson.class_subject
    mode = mode_of(db, company_id)
    students = lesson_roster(db, cls, cs, day)
    why_not = lesson.why_not
    if why_not is None and register is None and lesson.slot is None:
        why_not = "This lesson is no longer on the timetable."
    if why_not is None and not students:
        why_not = (
            f"Nobody in {cls.name} takes {subject_name(cs)} on {fmt_day(day)}."
            if is_elective(cs)
            else f"{cls.name} has no students on {fmt_day(day)}."
        )
    if why_not is None and mode == AttendanceMode.daily:
        why_not = DAILY_MODE
    may, why_not_mine = _may(caller, lesson)

    saved = {line.student_id: line for line in register.lines} if register else {}
    lines: list[SheetLine] = []
    for student in students:
        line = saved.get(student.id)
        lines.append(
            SheetLine(
                student_id=student.id,
                student_number=student.student_number,
                full_name=student.full_name,
                photo_version=photo_version(student),
                status=line.status if line else AttendanceStatus.present,
                minutes_late=line.minutes_late if line else None,
                reason=line.reason if line else None,
                recorded=line is not None,
                guardian_notified_at=line.guardian_notified_at if line else None,
            )
        )
    on_roster = {s.id for s in students}
    gone = sorted(
        (ln for sid, ln in saved.items() if sid not in on_roster),
        key=lambda ln: (ln.student.last_name.lower(), ln.student.first_name.lower()),
    )
    for line in gone:
        lines.append(
            SheetLine(
                student_id=line.student_id,
                student_number=line.student.student_number,
                full_name=line.student.full_name,
                photo_version=photo_version(line.student),
                status=line.status,
                minutes_late=line.minutes_late,
                reason=line.reason,
                recorded=True,
                in_class=False,
                guardian_notified_at=line.guardian_notified_at,
            )
        )
    term = lesson.term
    return LessonSheet(
        id=register.id if register else None,
        exists=register is not None,
        class_id=cls.id,
        class_name=cls.name,
        academic_year=Ref(id=cls.academic_year.id, name=cls.academic_year.name),
        date=day,
        weekday=WEEKDAY_LABELS[day.weekday()],
        term=Ref(id=term.id, name=term.name) if term else None,
        period=period_ref(lesson.period),
        class_subject_id=cs.id,
        subject=subject_name(cs),
        is_elective=is_elective(cs),
        teacher=teacher_ref(lesson.teacher),
        room=lesson.room,
        may_take=may,
        why_not_mine=why_not_mine,
        can_take=why_not is None,
        why_not=why_not,
        notes=register.notes if register else None,
        taken_by=user_ref(register.taken_by) if register else None,
        taken_at=register.taken_at if register else None,
        updated_at=register.updated_at if register else None,
        counts=(
            counts_of(ln.status for ln in register.lines)
            if register
            else StatusCounts()
        ),
        lines=lines,
        mode=mode,
        skip_notices_enabled=skip_notices_enabled(db, company_id),
    )


def get_lesson_sheet(
    db: Session,
    class_id: UUID,
    day: date,
    period_id: UUID,
    *,
    company_id: UUID,
    caller: Caller,
) -> LessonSheet:
    lesson = load_lesson(db, class_id, day, period_id, company_id=company_id)
    return build_lesson_sheet(db, lesson, company_id=company_id, caller=caller)


def lesson_register_exists(
    db: Session, class_id: UUID, day: date, period_id: UUID, *, company_id: UUID
) -> bool:
    get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    return (
        find_lesson_register(db, class_id, day, period_id, company_id=company_id)
        is not None
    )


# ── Saving ────────────────────────────────────────────────────────────────────


def _changed(register: AttLessonRegister | None, data: SheetSave) -> bool:
    if data.base_exists is None:
        return False
    if register is None:
        return data.base_exists
    if not data.base_exists:
        return True
    return data.base_updated_at != register.updated_at


def _conflict(code: str, message: str, sheet: LessonSheet, **extra) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": message,
            "code": code,
            "sheet": sheet.model_dump(mode="json"),
            **extra,
        },
    )


def save_lesson_sheet(
    db: Session,
    class_id: UUID,
    day: date,
    period_id: UUID,
    data: SheetSave,
    *,
    company_id: UUID,
    caller: Caller,
) -> LessonSheet:
    actor_id = caller.user_id
    if mode_of(db, company_id) == AttendanceMode.daily:
        raise HTTPException(status.HTTP_409_CONFLICT, DAILY_MODE)
    lesson = load_lesson(db, class_id, day, period_id, company_id=company_id)
    cls, register = lesson.cls, lesson.register
    if lesson.why_not is not None:
        raise field_error("date", lesson.why_not)
    may, why_not_mine = _may(caller, lesson)
    if not may:
        raise HTTPException(status.HTTP_403_FORBIDDEN, why_not_mine)
    if register is None and lesson.slot is None:
        raise field_error("period_id", "This lesson is no longer on the timetable.")
    label = lesson_label(lesson)

    if _changed(register, data):
        who = user_name(register.taken_by) if register is not None else None
        message = (
            f"The register for {cls.name}, {label} on {fmt_day(day)} was deleted "
            "while you were working on it."
            if register is None
            else (
                f"{who} has already taken the register for {cls.name}, {label} on "
                f"{fmt_day(day)}."
                if who and not data.base_exists
                else f"The register for {cls.name}, {label} on {fmt_day(day)} was "
                "saved by someone else while you were working on it."
            )
        )
        sheet = build_lesson_sheet(db, lesson, company_id=company_id, caller=caller)
        raise _conflict("register_changed", message, sheet)

    cs = lesson.class_subject
    students = lesson_roster(db, cls, cs, day)
    dropped: list[str] = []
    if data.recorded_at is not None:
        dropped = _fit_to_roster(db, lesson, students, data, company_id, caller)
    errors = check_lines(
        db,
        students,
        data.lines,
        company_id=company_id,
        not_on=lambda name: (
            f"{name} doesn't take {subject_name(cs)} in {cls.name}."
            if is_elective(cs)
            else f"{name} is not in {cls.name} on {fmt_day(day)}."
        ),
    )
    if not students:
        errors.setdefault(
            "lines",
            f"Nobody in {cls.name} takes {subject_name(cs)} on {fmt_day(day)}."
            if is_elective(cs)
            else f"{cls.name} has no students on {fmt_day(day)}.",
        )
    if errors:
        raise refuse(errors)

    offline_at = offline_stamp(db, data.recorded_at, company_id=company_id)
    names = {s.id: s.full_name for s in students}
    notes: list[tuple[str, UUID, str]] = []
    if register is None:
        teacher = lesson.teacher
        register = AttLessonRegister(
            company_id=company_id,
            class_id=cls.id,
            date=day,
            period_id=lesson.period.id,
            term_id=lesson.term.id,
            class_subject_id=cs.id,
            teacher_id=teacher.id if teacher is not None else None,
            taken_by_id=actor_id,
            taken_at=offline_at or datetime.now(UTC),
            notes=data.notes,
        )
        for line in data.lines:
            register.lines.append(
                AttLessonLine(
                    company_id=company_id,
                    student_id=line.student_id,
                    status=line.status,
                    minutes_late=line.minutes_late,
                    reason=line.reason,
                )
            )
        db.add(register)
        safe_flush(db)
        counted = counts_text(counts_of(ln.status for ln in data.lines))
        body = (
            f"Register {offline_text(offline_at)}: {counted}."
            if offline_at is not None
            else f"Register taken: {counted}."
        )
        if data.notes:
            body += f"\nNotes: {data.notes}"
        notes.append((RES_MODEL, register.id, body))
    else:
        changes = _apply_lines(register, data, names, company_id=company_id)
        if changes:
            register.updated_at = datetime.now(UTC)
            safe_flush(db)
            heading = (
                f"Register changed ({offline_text(offline_at)}):"
                if offline_at is not None
                else "Register changed:"
            )
            notes.append((RES_MODEL, register.id, heading + "\n" + "\n".join(changes)))
    register_id = register.id

    day_absent: set[UUID] = set()
    derived = mode_of(db, company_id) == AttendanceMode.lesson
    if derived:
        day_notes, day_absent = derive_day(
            db, cls, day, company_id=company_id, cause=f"{label} saved"
        )
        notes.extend(day_notes)
    _post(db, notes, company_id=company_id, actor_id=actor_id)

    emails = students_emailed = 0
    if derived:
        day_result = send_absence_notices(
            db,
            cls,
            day,
            company_id=company_id,
            actor_id=actor_id,
            already_absent=day_absent,
        )
        emails += day_result.emails
        students_emailed += day_result.students
    skip = send_skip_notices(db, register_id, company_id=company_id, actor_id=actor_id)
    emails += skip.emails
    students_emailed += skip.students

    db.expire_all()
    lesson = load_lesson(db, class_id, day, period_id, company_id=company_id)
    sheet = build_lesson_sheet(db, lesson, company_id=company_id, caller=caller)
    sheet.notices_sent = emails
    sheet.notices_students = students_emailed
    sheet.dropped = dropped
    return sheet


def _fit_to_roster(
    db: Session,
    lesson: Lesson,
    students: list[SchStudent],
    data: SheetSave,
    company_id: UUID,
    caller: Caller,
) -> list[str]:
    """A register taken offline against a class list that has since changed:
    marks for students no longer on it are left out and named; students the
    device never listed are refused (409 ``roster_changed``)."""
    on = {s.id for s in students}
    gone = [ln.student_id for ln in data.lines if ln.student_id not in on]
    dropped: list[str] = []
    if gone:
        names = {
            s.id: s.full_name
            for s in db.query(SchStudent).filter(
                SchStudent.company_id == company_id, SchStudent.id.in_(gone)
            )
        }
        dropped = sorted(
            names.get(sid, "A student no longer on record") for sid in gone
        )
        data.lines = [ln for ln in data.lines if ln.student_id in on]
    sent = {ln.student_id for ln in data.lines}
    missing = [s for s in students if s.id not in sent]
    if missing:
        listed = ", ".join(s.full_name for s in missing)
        sheet = build_lesson_sheet(db, lesson, company_id=company_id, caller=caller)
        raise _conflict(
            "roster_changed",
            f"{lesson.cls.name} has changed since this register was taken. "
            f"Not marked yet: {listed}.",
            sheet,
            missing=[
                {"student_id": str(s.id), "full_name": s.full_name} for s in missing
            ],
            dropped=dropped,
        )
    return dropped


def _apply_lines(
    register: AttLessonRegister, data: SheetSave, names: dict, *, company_id: UUID
) -> list[str]:
    changes: list[str] = []
    existing = {line.student_id: line for line in register.lines}
    sent = {line.student_id for line in data.lines}
    for line in data.lines:
        name = names[line.student_id]
        current = existing.get(line.student_id)
        new_mark = (line.status, line.minutes_late, line.reason)
        if current is None:
            register.lines.append(
                AttLessonLine(
                    company_id=company_id,
                    student_id=line.student_id,
                    status=line.status,
                    minutes_late=line.minutes_late,
                    reason=line.reason,
                )
            )
            changes.append(f"{name}: added as {mark_text(*new_mark)}")
            continue
        old_mark = (current.status, current.minutes_late, current.reason)
        if old_mark != new_mark:
            changes.append(f"{name}: {mark_text(*old_mark)} → {mark_text(*new_mark)}")
            current.status, current.minutes_late, current.reason = new_mark
    for student_id, current in list(existing.items()):
        if student_id not in sent:
            changes.append(f"{current.student.full_name}: removed (not on this lesson)")
            register.lines.remove(current)
    if (register.notes or None) != data.notes:
        changes.append(f"Notes: {register.notes or '—'} → {data.notes or '—'}")
        register.notes = data.notes
    return changes


def _post(
    db: Session,
    notes: list[tuple[str, UUID, str]],
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    """Write the audit notes; the first commits everything flushed before."""
    if not notes:
        db.commit()
        return
    for res_model, res_id, body in notes:
        post_note(
            db,
            res_model=res_model,
            res_id=res_id,
            company_id=company_id,
            actor_id=actor_id,
            body=body,
        )


# ── The day worked out from the lessons ───────────────────────────────────────


def derive_day(
    db: Session, cls: SchClass, day: date, *, company_id: UUID, cause: str
) -> tuple[list[tuple[str, UUID, str]], set[UUID]]:
    """Rewrite ``cls``'s day register for ``day`` from its lesson registers:
    each student's mark is their line on the first lesson (by period order)
    that lists them. Flushes, never commits. Returns the audit notes to post
    and who was absent on the day register before (for absence notices)."""
    # One derivation per class at a time: two lessons saved at once must not
    # both create the day register.
    db.query(SchClass.id).filter(SchClass.id == cls.id).with_for_update().one()
    registers = (
        db.query(AttLessonRegister)
        .join(SchPeriod, SchPeriod.id == AttLessonRegister.period_id)
        .filter(
            AttLessonRegister.company_id == company_id,
            AttLessonRegister.class_id == cls.id,
            AttLessonRegister.date == day,
        )
        .order_by(SchPeriod.sequence, SchPeriod.start_time)
        .all()
    )
    day_reg = (
        db.query(AttRegister)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id == cls.id,
            AttRegister.date == day,
        )
        .first()
    )
    was_absent = {
        ln.student_id
        for ln in (day_reg.lines if day_reg else [])
        if ln.status == AttendanceStatus.absent
    }
    notes: list[tuple[str, UUID, str]] = []

    marks: dict[UUID, AttLessonLine] = {}
    for register in registers:
        for line in register.lines:
            marks.setdefault(line.student_id, line)

    if not marks:
        if day_reg is not None and day_reg.from_lessons:
            counted = counts_text(counts_of(ln.status for ln in day_reg.lines))
            db.delete(day_reg)
            safe_flush(db)
            notes.append(
                (
                    CLASS_MODEL,
                    cls.id,
                    f"Register for {fmt_day(day)} deleted with the day's last "
                    f"lesson register ({counted}).",
                )
            )
        return notes, was_absent

    if day_reg is None:
        first = min(registers, key=lambda r: r.taken_at)
        day_reg = AttRegister(
            company_id=company_id,
            class_id=cls.id,
            date=day,
            term_id=registers[0].term_id,
            taken_by_id=first.taken_by_id,
            taken_at=first.taken_at,
            from_lessons=True,
        )
        for student_id, line in marks.items():
            day_reg.lines.append(
                AttLine(
                    company_id=company_id,
                    student_id=student_id,
                    status=line.status,
                    minutes_late=line.minutes_late,
                    reason=line.reason,
                )
            )
        db.add(day_reg)
        safe_flush(db)
        counted = counts_text(counts_of(ln.status for ln in marks.values()))
        notes.append(
            (
                DAY_MODEL,
                day_reg.id,
                f"Register worked out from the lessons ({cause}): {counted}.",
            )
        )
        return notes, was_absent

    changes: list[str] = []
    if not day_reg.from_lessons:
        day_reg.from_lessons = True
        changes.append("Now worked out from the day's lessons.")
    existing = {ln.student_id: ln for ln in day_reg.lines}
    for student_id, line in marks.items():
        new_mark = (line.status, line.minutes_late, line.reason)
        current = existing.get(student_id)
        if current is None:
            day_reg.lines.append(
                AttLine(
                    company_id=company_id,
                    student_id=student_id,
                    status=line.status,
                    minutes_late=line.minutes_late,
                    reason=line.reason,
                )
            )
            changes.append(f"{line.student.full_name}: added as {mark_text(*new_mark)}")
            continue
        old_mark = (current.status, current.minutes_late, current.reason)
        if old_mark != new_mark:
            changes.append(
                f"{line.student.full_name}: {mark_text(*old_mark)} → "
                f"{mark_text(*new_mark)}"
            )
            current.status, current.minutes_late, current.reason = new_mark
    for student_id, current in list(existing.items()):
        if student_id not in marks:
            changes.append(
                f"{current.student.full_name}: removed (on no lesson register that day)"
            )
            day_reg.lines.remove(current)
    if changes:
        day_reg.updated_at = datetime.now(UTC)
        safe_flush(db)
        notes.append(
            (
                DAY_MODEL,
                day_reg.id,
                f"Register changed from the lessons ({cause}):\n" + "\n".join(changes),
            )
        )
    return notes, was_absent


# ── Deletes ───────────────────────────────────────────────────────────────────


def _delete(
    db: Session, register: AttLessonRegister, *, company_id: UUID, actor_id
) -> None:
    cls, day = register.school_class, register.date
    label = lesson_label(register)
    counted = counts_text(counts_of(ln.status for ln in register.lines))
    db.delete(register)
    safe_flush(db)
    notes = [
        (
            CLASS_MODEL,
            cls.id,
            f"Lesson register for {label} on {fmt_day(day)} deleted ({counted}).",
        )
    ]
    if mode_of(db, company_id) == AttendanceMode.lesson:
        day_notes, _ = derive_day(
            db, cls, day, company_id=company_id, cause=f"{label} deleted"
        )
        notes.extend(day_notes)
    _post(db, notes, company_id=company_id, actor_id=actor_id)


def get_lesson_register(
    db: Session, register_id: UUID, *, company_id: UUID
) -> AttLessonRegister:
    return get_or_404(
        db,
        AttLessonRegister,
        register_id,
        company_id=company_id,
        label="Lesson register",
    )


def delete_lesson_register(
    db: Session, register_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    register = get_lesson_register(db, register_id, company_id=company_id)
    _delete(db, register, company_id=company_id, actor_id=actor_id)


def bulk_delete_lesson_registers(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id: UUID | None
) -> BulkDeleteResult:
    rows = (
        db.query(AttLessonRegister)
        .filter(
            AttLessonRegister.company_id == company_id, AttLessonRegister.id.in_(ids)
        )
        .order_by(AttLessonRegister.date, AttLessonRegister.id)
        .all()
    )
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for register in rows:
        label = f"{register.school_class.name}, {lesson_label(register)}"
        try:
            _delete(db, register, company_id=company_id, actor_id=actor_id)
            deleted += 1
        except HTTPException as exc:
            db.rollback()
            reason = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
            failed.append(BulkDeleteFailure(id=register.id, label=label, reason=reason))
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── The day's lessons ─────────────────────────────────────────────────────────

LESSON_SORTS = ("period", "class", "subject", "teacher", "taken")


def lessons_of_day(
    db: Session, *, company_id: UUID, year: SchAcademicYear, term: SchTerm, day: date
) -> list[SchTimetableSlot]:
    """Every class's lessons on ``day`` (the term's timetable)."""
    return (
        slots_query(db, company_id=company_id, weekday=day.weekday())
        .join(SchClass, SchClass.id == SchTimetableSlot.class_id)
        .filter(
            SchTimetableSlot.term_id == term.id,
            SchClass.academic_year_id == year.id,
        )
        .all()
    )


def lesson_counts(db: Session, *, company_id: UUID, day: date) -> tuple[int, int]:
    """(lessons on the timetable, lessons with a register) on ``day`` in the
    current year; (0, 0) when no register can be taken that day."""
    year = current_year(db, company_id)
    if year is None:
        return 0, 0
    term, why_not = day_problem(
        db, company_id=company_id, year=year, day=day, today=today(db, company_id)
    )
    if why_not is not None or term is None:
        return 0, 0
    slots = lessons_of_day(db, company_id=company_id, year=year, term=term, day=day)
    keys = {(s.class_id, s.period_id) for s in slots}
    taken = {
        (c, p)
        for c, p in db.query(AttLessonRegister.class_id, AttLessonRegister.period_id)
        .filter(
            AttLessonRegister.company_id == company_id, AttLessonRegister.date == day
        )
        .all()
    }
    return len(keys), len(keys & taken)


def _page(items: list, page: int, size: int) -> tuple[list, int, int]:
    total = len(items)
    pages = max(1, ceil(total / size)) if size else 1
    start = (page - 1) * size
    return items[start : start + size], total, pages


def day_lessons(
    db: Session,
    *,
    company_id: UUID,
    caller: Caller,
    day: date | None,
    mine: bool = False,
    class_id: UUID | None = None,
    taken: bool | None = None,
    q: str | None = None,
    sort: str | None = None,
    page: int = 1,
    size: int = 50,
) -> LessonDay:
    now = today(db, company_id)
    day = day or now
    mode = mode_of(db, company_id)
    weekday = WEEKDAY_LABELS[day.weekday()]
    has_mine = bool(caller.teacher_ids)
    empty = {
        "date": day,
        "weekday": weekday,
        "mode": mode,
        "has_mine": has_mine,
        "items": [],
        "total": 0,
        "page": page,
        "size": size,
        "pages": 1,
    }
    year = current_year(db, company_id)
    if year is None:
        return LessonDay(
            **empty, is_school_day=False, why_not="There is no current academic year."
        )
    term, why_not = day_problem(
        db, company_id=company_id, year=year, day=day, today=now
    )

    slots = (
        lessons_of_day(db, company_id=company_id, year=year, term=term, day=day)
        if term is not None and why_not is None
        else []
    )
    registers = {
        (r.class_id, r.period_id): r
        for r in db.query(AttLessonRegister)
        .join(SchClass, SchClass.id == AttLessonRegister.class_id)
        .filter(
            AttLessonRegister.company_id == company_id,
            AttLessonRegister.date == day,
            SchClass.academic_year_id == year.id,
        )
    }
    rows: list[DayLesson] = []
    seen: set[tuple[UUID, UUID]] = set()

    def _row(cls, period, cs, teacher, room, register) -> DayLesson:
        return DayLesson(
            class_id=cls.id,
            class_name=cls.name,
            grade_level=cls.grade_level.name if cls.grade_level else None,
            period=period_ref(period),
            class_subject_id=cs.id,
            subject=subject_name(cs),
            teacher=teacher_ref(teacher),
            room=room,
            mine=teacher is not None and caller.teaches(teacher.id),
            taken=register is not None,
            register_id=register.id if register else None,
            counts=(
                counts_of(ln.status for ln in register.lines)
                if register
                else StatusCounts()
            ),
            taken_by=user_ref(register.taken_by) if register else None,
            taken_at=register.taken_at if register else None,
        )

    for slot in slots:
        key = (slot.class_id, slot.period_id)
        seen.add(key)
        register = registers.get(key)
        if register is not None and register.class_subject_id != slot.class_subject_id:
            # The timetable changed after the register was taken: the
            # register keeps its own subject and teacher.
            rows.append(
                _row(
                    register.school_class,
                    register.period,
                    register.class_subject,
                    register.teacher,
                    slot.room or slot.school_class.room,
                    register,
                )
            )
            continue
        rows.append(
            _row(
                slot.school_class,
                slot.period,
                slot.class_subject,
                slot_teacher(slot),
                slot.room or slot.school_class.room,
                register,
            )
        )
    for key, register in registers.items():
        if key in seen:
            continue
        # Taken for a lesson no longer on the timetable.
        rows.append(
            _row(
                register.school_class,
                register.period,
                register.class_subject,
                register.teacher,
                register.school_class.room,
                register,
            )
        )
    lessons_total = len(rows)
    lessons_taken = sum(1 for r in rows if r.taken)

    if mine:
        rows = [r for r in rows if r.mine]
    if class_id is not None:
        rows = [r for r in rows if r.class_id == class_id]
    if taken is not None:
        rows = [r for r in rows if r.taken == taken]
    words = (q or "").strip().lower().split()
    if words:

        def _hay(r: DayLesson) -> str:
            return " ".join(
                [
                    r.class_name,
                    r.subject,
                    r.teacher.name if r.teacher else "",
                    r.period.name,
                ]
            ).lower()

        rows = [r for r in rows if all(w in _hay(r) for w in words)]

    key_name = (sort or "").lstrip("-")
    desc = bool(sort) and sort.startswith("-")
    keys = {
        "period": lambda r: (r.period.sequence, r.class_name.lower()),
        "class": lambda r: (r.class_name.lower(), r.period.sequence),
        "subject": lambda r: (
            r.subject.lower(),
            r.period.sequence,
            r.class_name.lower(),
        ),
        "teacher": lambda r: (
            (r.teacher.name.lower() if r.teacher else "\uffff"),
            r.period.sequence,
            r.class_name.lower(),
        ),
        "taken": lambda r: (r.taken, r.period.sequence, r.class_name.lower()),
    }
    rows.sort(key=keys.get(key_name, keys["period"]), reverse=desc)
    items, total, pages = _page(rows, page, size)
    return LessonDay(
        date=day,
        weekday=weekday,
        mode=mode,
        is_school_day=why_not is None,
        why_not=why_not,
        has_mine=has_mine,
        lessons_total=lessons_total,
        lessons_taken=lessons_taken,
        items=items,
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


# ── The lesson register list ──────────────────────────────────────────────────


def _count_columns():
    def _n(status_: AttendanceStatus):
        return func.coalesce(
            func.sum(case((AttLessonLine.status == status_, 1), else_=0)), 0
        ).label(status_.value)

    return [_n(s) for s in AttendanceStatus]


def lesson_registers_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    teacher_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "Date to must be on or after Date from.")
    counts = (
        db.query(
            AttLessonLine.register_id.label("register_id"),
            *_count_columns(),
            func.count(AttLessonLine.id).label("total"),
        )
        .group_by(AttLessonLine.register_id)
        .subquery()
    )
    teacher = aliased(SchTeacher)
    teacher_emp = aliased(Employee)
    teacher_name = func.lower(
        func.concat(
            func.coalesce(teacher_emp.preferred_name, teacher_emp.first_name),
            " ",
            teacher_emp.last_name,
        )
    )
    taker = func.lower(func.coalesce(UserProfile.full_name, User.email))
    query = (
        db.query(AttLessonRegister)
        .join(SchClass, SchClass.id == AttLessonRegister.class_id)
        .join(SchTerm, SchTerm.id == AttLessonRegister.term_id)
        .join(SchPeriod, SchPeriod.id == AttLessonRegister.period_id)
        .join(SchClassSubject, SchClassSubject.id == AttLessonRegister.class_subject_id)
        .join(SchSubject, SchSubject.id == SchClassSubject.subject_id)
        .outerjoin(teacher, teacher.id == AttLessonRegister.teacher_id)
        .outerjoin(teacher_emp, teacher_emp.id == teacher.employee_id)
        .outerjoin(counts, counts.c.register_id == AttLessonRegister.id)
        .outerjoin(User, User.id == AttLessonRegister.taken_by_id)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .filter(AttLessonRegister.company_id == company_id)
    )
    cond = ilike_any(
        q,
        SchClass.name,
        SchSubject.name,
        teacher_emp.first_name,
        teacher_emp.last_name,
        teacher_emp.preferred_name,
    )
    if cond is not None:
        query = query.filter(cond)
    if class_id is not None:
        query = query.filter(AttLessonRegister.class_id == class_id)
    if term_id is not None:
        query = query.filter(AttLessonRegister.term_id == term_id)
    if academic_year_id is not None:
        query = query.filter(SchTerm.academic_year_id == academic_year_id)
    if teacher_id is not None:
        query = query.filter(AttLessonRegister.teacher_id == teacher_id)
    if date_from is not None:
        query = query.filter(AttLessonRegister.date >= date_from)
    if date_to is not None:
        query = query.filter(AttLessonRegister.date <= date_to)
    columns = {
        "date": AttLessonRegister.date,
        "period": SchPeriod.sequence,
        "class": func.lower(SchClass.name),
        "subject": func.lower(SchSubject.name),
        "teacher": teacher_name,
        "term": SchTerm.start_date,
        "present": func.coalesce(counts.c.present, 0),
        "absent": func.coalesce(counts.c.absent, 0),
        "late": func.coalesce(counts.c.late, 0),
        "excused": func.coalesce(counts.c.excused, 0),
        "total": func.coalesce(counts.c.total, 0),
        "taken_by": taker,
        "taken_at": AttLessonRegister.taken_at,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[
            AttLessonRegister.date.desc(),
            SchPeriod.sequence,
            func.lower(SchClass.name),
        ],
        tiebreak=AttLessonRegister.id,
    )


def _counts_by_register(db: Session, ids: list[UUID]) -> dict[UUID, StatusCounts]:
    result = {rid: StatusCounts() for rid in ids}
    if not ids:
        return result
    rows = (
        db.query(
            AttLessonLine.register_id,
            AttLessonLine.status,
            func.count(AttLessonLine.id),
        )
        .filter(AttLessonLine.register_id.in_(ids))
        .group_by(AttLessonLine.register_id, AttLessonLine.status)
        .all()
    )
    for register_id, status_, n in rows:
        counts = result[register_id]
        setattr(counts, status_.value, n)
        counts.total += n
    return result


def decorate(
    db: Session, rows: list[AttLessonRegister]
) -> list[LessonRegisterListItem]:
    counts = _counts_by_register(db, [r.id for r in rows])
    items = []
    for r in rows:
        c = counts[r.id]
        items.append(
            LessonRegisterListItem(
                id=r.id,
                class_id=r.class_id,
                class_name=r.school_class.name,
                academic_year=r.school_class.academic_year.name,
                date=r.date,
                period=period_ref(r.period),
                subject=r.subject_name,
                teacher=teacher_ref(r.teacher),
                term_id=r.term_id,
                term_name=r.term.name,
                present=c.present,
                absent=c.absent,
                late=c.late,
                excused=c.excused,
                total=c.total,
                taken_by=user_ref(r.taken_by),
                taken_at=r.taken_at,
            )
        )
    return items


# ── Lessons with no register ──────────────────────────────────────────────────

#: The longest span the unmarked-lessons report covers at once.
MAX_UNMARKED_DAYS = 120


@dataclass
class _Expected:
    day: date
    slot: SchTimetableSlot
    teacher: SchTeacher | None = None


def unmarked_lessons(
    db: Session,
    *,
    company_id: UUID,
    date_from: date | None,
    date_to: date | None,
    teacher_id: UUID | None = None,
    class_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
    page: int = 1,
    size: int = 50,
):
    """Timetable lessons on past school days (and today's that have ended)
    in term with no register. Classes with nobody in them that day, or an
    elective nobody takes, need no register and are left out."""
    from ..schemas import UnmarkedLesson, UnmarkedLessons

    now_day = today(db, company_id)
    if date_from is None:
        date_from = now_day - timedelta(days=now_day.weekday())
    if date_to is None:
        date_to = now_day
    if date_to < date_from:
        raise field_error("date_to", "Date to must be on or after Date from.")
    if (date_to - date_from).days + 1 > MAX_UNMARKED_DAYS:
        raise field_error(
            "date_to", f"Choose at most {MAX_UNMARKED_DAYS} days at a time."
        )
    last = min(date_to, now_day)
    teaching = set(school_days(db, company_id))
    shut = closure_days(db, company_id, date_from, last) if last >= date_from else {}
    now_time = datetime.now(company_zone(db, company_id)).time()

    terms = (
        db.query(SchTerm)
        .filter(
            SchTerm.company_id == company_id,
            SchTerm.start_date <= last,
            SchTerm.end_date >= date_from,
        )
        .all()
        if last >= date_from
        else []
    )
    expected: list[_Expected] = []
    if terms:
        slots = (
            db.query(SchTimetableSlot)
            .join(SchPeriod, SchPeriod.id == SchTimetableSlot.period_id)
            .join(SchClass, SchClass.id == SchTimetableSlot.class_id)
            .filter(
                SchTimetableSlot.company_id == company_id,
                SchTimetableSlot.term_id.in_([t.id for t in terms]),
                SchPeriod.is_active.is_(True),
                SchPeriod.is_break.is_(False),
                SchClass.academic_year_id.in_({t.academic_year_id for t in terms}),
            )
            .all()
        )
        by_term_day: dict[tuple[UUID, int], list[SchTimetableSlot]] = {}
        for s in slots:
            by_term_day.setdefault((s.term_id, s.weekday), []).append(s)
        class_ids = {s.class_id for s in slots}
        enrollments: dict[UUID, list[tuple[UUID, date, date | None]]] = {}
        for c, sid, start, end in (
            db.query(
                SchEnrollment.class_id,
                SchEnrollment.student_id,
                SchEnrollment.enrolled_on,
                SchEnrollment.ended_on,
            )
            .filter(SchEnrollment.class_id.in_(class_ids))
            .all()
            if class_ids
            else []
        ):
            enrollments.setdefault(c, []).append((sid, start, end))
        elective_cs = {
            s.class_subject_id for s in slots if is_elective(s.class_subject)
        }
        takers: dict[UUID, set[UUID]] = {}
        if elective_cs:
            for cs_id, sid in db.query(
                SchStudentSubject.class_subject_id, SchStudentSubject.student_id
            ).filter(SchStudentSubject.class_subject_id.in_(elective_cs)):
                takers.setdefault(cs_id, set()).add(sid)

        def _anyone(slot: SchTimetableSlot, day: date) -> bool:
            present = {
                sid
                for sid, start, end in enrollments.get(slot.class_id, [])
                if start <= day and (end is None or day < end)
            }
            if slot.class_subject_id in elective_cs:
                present &= takers.get(slot.class_subject_id, set())
            return bool(present)

        for term in terms:
            day = max(date_from, term.start_date)
            stop = min(last, term.end_date)
            while day <= stop:
                if day.weekday() in teaching and day not in shut:
                    for slot in by_term_day.get((term.id, day.weekday()), []):
                        if day == now_day and slot.period.end_time > now_time:
                            continue
                        if _anyone(slot, day):
                            expected.append(_Expected(day=day, slot=slot))
                day += timedelta(days=1)

    taken = (
        {
            (c, d, p)
            for c, d, p in db.query(
                AttLessonRegister.class_id,
                AttLessonRegister.date,
                AttLessonRegister.period_id,
            ).filter(
                AttLessonRegister.company_id == company_id,
                AttLessonRegister.date >= date_from,
                AttLessonRegister.date <= last,
            )
        }
        if expected
        else set()
    )
    open_rows = [
        e for e in expected if (e.slot.class_id, e.day, e.slot.period_id) not in taken
    ]
    unmarked_total = len(open_rows)
    for e in open_rows:
        e.teacher = slot_teacher(e.slot)
    if teacher_id is not None:
        open_rows = [e for e in open_rows if e.teacher and e.teacher.id == teacher_id]
    if class_id is not None:
        open_rows = [e for e in open_rows if e.slot.class_id == class_id]
    words = (q or "").strip().lower().split()
    if words:

        def _hay(e: _Expected) -> str:
            return " ".join(
                [
                    e.slot.school_class.name,
                    subject_name(e.slot.class_subject),
                    e.teacher.name if e.teacher else "",
                ]
            ).lower()

        open_rows = [e for e in open_rows if all(w in _hay(e) for w in words)]

    key_name = (sort or "").lstrip("-")
    desc = bool(sort) and sort.startswith("-")
    keys = {
        "date": lambda e: (
            e.day,
            e.slot.period.sequence,
            e.slot.school_class.name.lower(),
        ),
        "class": lambda e: (
            e.slot.school_class.name.lower(),
            e.day,
            e.slot.period.sequence,
        ),
        "period": lambda e: (
            e.slot.period.sequence,
            e.day,
            e.slot.school_class.name.lower(),
        ),
        "subject": lambda e: (
            subject_name(e.slot.class_subject).lower(),
            e.day,
            e.slot.period.sequence,
        ),
        "teacher": lambda e: (
            e.teacher.name.lower() if e.teacher else "\uffff",
            e.day,
            e.slot.period.sequence,
        ),
    }
    open_rows.sort(key=keys.get(key_name, keys["date"]), reverse=desc)
    items, total, pages = _page(open_rows, page, size)
    return UnmarkedLessons(
        date_from=date_from,
        date_to=date_to,
        expected=len(expected),
        unmarked_total=unmarked_total,
        items=[
            UnmarkedLesson(
                date=e.day,
                weekday=WEEKDAY_LABELS[e.day.weekday()],
                class_id=e.slot.class_id,
                class_name=e.slot.school_class.name,
                period=period_ref(e.slot.period),
                subject=subject_name(e.slot.class_subject),
                teacher=teacher_ref(e.teacher),
            )
            for e in items
        ],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )
