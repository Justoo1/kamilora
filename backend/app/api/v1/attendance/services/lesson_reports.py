"""Lesson attendance read back: a class's lessons missed per student and
subject for a term, and a student's lessons this year (the student page and
the portal)."""

from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.school.models import (
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchPeriod,
    SchStudent,
    SchTerm,
    SchTimetableSlot,
)
from api.v1.school.services.common import get_or_404

from ..models import AttendanceMode, AttendanceStatus, AttLessonLine, AttLessonRegister
from ..schemas import (
    LessonsMissed,
    LessonsMissedStudent,
    LessonsMissedSubject,
    LessonSubjectCounts,
    MissedLesson,
    Ref,
    StatusCounts,
)
from .common import add_counts, rate, student_order, today
from .lessons import is_elective, subject_name
from .settings import mode_of
from .summaries import _resolve_term, _term_ref

LESSONS_MISSED_SORTS = ("name", "rate", "absent")


def _sort(rows: list[LessonsMissedStudent], sort: str | None, names) -> list:
    key = (sort or "name").strip()
    descending = key.startswith("-")
    key = key.lstrip("-+")
    if key not in LESSONS_MISSED_SORTS:
        key, descending = "name", False
    rows.sort(key=lambda r: names[r.student_id])
    if key == "name":
        if descending:
            rows.reverse()
        return rows
    if key == "rate":
        rated = [r for r in rows if r.rate is not None]
        unrated = [r for r in rows if r.rate is None]
        rated.sort(key=lambda r: r.rate, reverse=descending)
        return rated + unrated
    rows.sort(key=lambda r: r.counts.absent, reverse=descending)
    return rows


def lessons_missed(
    db: Session,
    *,
    company_id: UUID,
    class_id: UUID,
    term_id: UUID | None,
    sort: str | None = None,
) -> LessonsMissed:
    """Each student's lesson marks in the term, per subject. Subjects are the
    class subjects on the term's timetable or with a register in it."""
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    term, terms = _resolve_term(db, cls, term_id, company_id=company_id)

    base = db.query(AttLessonRegister).filter(
        AttLessonRegister.company_id == company_id,
        AttLessonRegister.class_id == cls.id,
        AttLessonRegister.term_id == term.id,
    )
    per_subject_registers = dict(
        base.with_entities(
            AttLessonRegister.class_subject_id, func.count(AttLessonRegister.id)
        )
        .group_by(AttLessonRegister.class_subject_id)
        .all()
    )
    on_timetable = {
        cs_id
        for (cs_id,) in db.query(SchTimetableSlot.class_subject_id)
        .filter(
            SchTimetableSlot.class_id == cls.id, SchTimetableSlot.term_id == term.id
        )
        .distinct()
    }
    cs_ids = set(per_subject_registers) | on_timetable
    class_subjects = (
        db.query(SchClassSubject).filter(SchClassSubject.id.in_(cs_ids)).all()
        if cs_ids
        else []
    )
    class_subjects.sort(key=lambda cs: subject_name(cs).lower())
    order = {cs.id: i for i, cs in enumerate(class_subjects)}

    marks = (
        db.query(
            AttLessonLine.student_id,
            AttLessonRegister.class_subject_id,
            AttLessonLine.status,
            func.count(AttLessonLine.id),
        )
        .join(AttLessonRegister, AttLessonRegister.id == AttLessonLine.register_id)
        .filter(
            AttLessonRegister.company_id == company_id,
            AttLessonRegister.class_id == cls.id,
            AttLessonRegister.term_id == term.id,
        )
        .group_by(
            AttLessonLine.student_id,
            AttLessonRegister.class_subject_id,
            AttLessonLine.status,
        )
        .all()
    )
    cells: dict[UUID, list[StatusCounts]] = {}
    for student_id, cs_id, status_, n in marks:
        row = cells.setdefault(student_id, [StatusCounts() for _ in class_subjects])
        cell = row[order[cs_id]]
        setattr(cell, status_.value, n)
        cell.total += n

    enrollments = (
        db.query(SchEnrollment)
        .filter(
            SchEnrollment.class_id == cls.id,
            SchEnrollment.enrolled_on <= term.end_date,
            or_(
                SchEnrollment.ended_on.is_(None),
                SchEnrollment.ended_on > term.start_date,
            ),
        )
        .all()
    )
    end_of_view = min(term.end_date, today(db, company_id))
    still_in = {
        e.student_id
        for e in enrollments
        if e.enrolled_on <= end_of_view
        and (e.ended_on is None or e.ended_on > end_of_view)
    }
    student_ids = {e.student_id for e in enrollments} | set(cells)
    students = (
        db.query(SchStudent)
        .filter(SchStudent.company_id == company_id, SchStudent.id.in_(student_ids))
        .order_by(*student_order())
        .all()
        if student_ids
        else []
    )
    names = {
        s.id: (s.last_name.lower(), s.first_name.lower(), s.student_number)
        for s in students
    }
    total = StatusCounts()
    rows = []
    for s in students:
        subjects = cells.get(s.id, [StatusCounts() for _ in class_subjects])
        counts = StatusCounts()
        for cell in subjects:
            add_counts(counts, cell)
        add_counts(total, counts)
        rows.append(
            LessonsMissedStudent(
                student_id=s.id,
                student_number=s.student_number,
                full_name=s.full_name,
                subjects=subjects,
                counts=counts,
                rate=rate(counts),
                in_class=s.id in still_in,
            )
        )
    return LessonsMissed(
        class_id=cls.id,
        class_name=cls.name,
        academic_year=Ref(id=cls.academic_year.id, name=cls.academic_year.name),
        term=_term_ref(term),
        terms=[_term_ref(t) for t in terms],
        registers_taken=sum(per_subject_registers.values()),
        subjects=[
            LessonsMissedSubject(
                class_subject_id=cs.id,
                subject=subject_name(cs),
                is_elective=is_elective(cs),
                registers=per_subject_registers.get(cs.id, 0),
            )
            for cs in class_subjects
        ],
        students=_sort(rows, sort, names),
        counts=total,
        rate=rate(total),
    )


def student_lessons(
    db: Session,
    *,
    company_id: UUID,
    student_id: UUID,
    year_id: UUID | None = None,
    term: SchTerm | None = None,
) -> tuple[bool, list[LessonSubjectCounts], list[MissedLesson]]:
    """A student's lesson marks in a year (or one term): whether lessons are
    in use, the counts per subject (by name) and the lessons not marked
    present, newest first."""
    query = (
        db.query(AttLessonLine, AttLessonRegister)
        .join(AttLessonRegister, AttLessonRegister.id == AttLessonLine.register_id)
        .join(SchClass, SchClass.id == AttLessonRegister.class_id)
        .join(SchPeriod, SchPeriod.id == AttLessonRegister.period_id)
        .filter(
            AttLessonLine.student_id == student_id,
            AttLessonRegister.company_id == company_id,
        )
    )
    if term is not None:
        query = query.filter(AttLessonRegister.term_id == term.id)
    elif year_id is not None:
        query = query.filter(SchClass.academic_year_id == year_id)
    rows = query.order_by(
        AttLessonRegister.date.desc(), SchPeriod.sequence.desc()
    ).all()
    in_use = bool(rows) or mode_of(db, company_id) != AttendanceMode.daily

    by_subject: dict[str, tuple[UUID | None, StatusCounts]] = {}
    for line, register in rows:
        name = register.subject_name
        cs_id, counts = by_subject.setdefault(
            name, (register.class_subject_id, StatusCounts())
        )
        setattr(counts, line.status.value, getattr(counts, line.status.value) + 1)
        counts.total += 1
    subjects = [
        LessonSubjectCounts(
            class_subject_id=cs_id, subject=name, counts=counts, rate=rate(counts)
        )
        for name, (cs_id, counts) in sorted(
            by_subject.items(), key=lambda i: i[0].lower()
        )
    ]
    missed = [
        MissedLesson(
            register_id=register.id,
            class_id=register.class_id,
            period_id=register.period_id,
            date=register.date,
            period=register.period.name,
            start_time=register.period.start_time,
            subject=register.subject_name,
            class_name=register.school_class.name,
            status=line.status,
            minutes_late=line.minutes_late,
            reason=line.reason,
        )
        for line, register in rows
        if line.status != AttendanceStatus.present
    ]
    return in_use, subjects, missed
