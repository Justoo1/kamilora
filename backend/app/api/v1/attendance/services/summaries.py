"""The day's board and the class and student summaries.

Rates count what was marked: (present + late) over the registers a student
was marked on, so a student who joined mid-term is not penalised for the
weeks before they arrived.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.school.models import (
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchGradeLevel,
    SchStudent,
    SchTerm,
)
from api.v1.school.services.common import (
    WEEKDAY_LABELS,
    closure_on,
    current_year,
    get_or_404,
)
from core.validators import field_error

from ..models import AttendanceMode, AttendanceStatus, AttLine, AttRegister
from ..schemas import (
    ClassSummary,
    ClassSummaryStudent,
    ClosureRef,
    DayAbsence,
    DayBoard,
    DayClass,
    Ref,
    StatusCounts,
    StudentDay,
    StudentSummary,
    StudentTermSummary,
    TermRef,
)
from .common import (
    add_counts,
    counts_of,
    day_problem,
    rate,
    roster_counts,
    student_order,
    today,
    user_ref,
)
from .lessons import lesson_counts
from .settings import mode_of


def _term_ref(term: SchTerm) -> TermRef:
    return TermRef(
        id=term.id, name=term.name, start_date=term.start_date, end_date=term.end_date
    )


def _year_terms(db: Session, year_id: UUID) -> list[SchTerm]:
    return (
        db.query(SchTerm)
        .filter(SchTerm.academic_year_id == year_id)
        .order_by(SchTerm.sequence)
        .all()
    )


# ── The day's board ───────────────────────────────────────────────────────────


def day_board(db: Session, *, company_id: UUID, day: date | None) -> DayBoard:
    now = today(db, company_id)
    day = day or now
    year = current_year(db, company_id)
    weekday = WEEKDAY_LABELS[day.weekday()]
    shut = closure_on(db, company_id, day)
    closure = (
        ClosureRef(
            id=shut.id,
            name=shut.name,
            start_date=shut.start_date,
            end_date=shut.end_date,
        )
        if shut is not None
        else None
    )
    if year is None:
        return DayBoard(
            date=day,
            weekday=weekday,
            is_school_day=False,
            why_not="There is no current academic year.",
            classes_total=0,
            classes_taken=0,
            counts=StatusCounts(),
            classes=[],
            absences=[],
            closure=closure,
        )
    term, why_not = day_problem(
        db, company_id=company_id, year=year, day=day, today=now
    )
    mode = mode_of(db, company_id)
    lessons_total, lessons_taken = (
        lesson_counts(db, company_id=company_id, day=day)
        if mode != AttendanceMode.daily
        else (0, 0)
    )

    classes = (
        db.query(SchClass)
        .join(SchGradeLevel, SchGradeLevel.id == SchClass.grade_level_id)
        .filter(SchClass.company_id == company_id, SchClass.academic_year_id == year.id)
        .order_by(SchGradeLevel.sequence, func.lower(SchClass.name))
        .all()
    )
    class_ids = [c.id for c in classes]
    sizes = roster_counts(db, class_ids, day)
    registers = (
        {
            r.class_id: r
            for r in db.query(AttRegister).filter(
                AttRegister.company_id == company_id,
                AttRegister.date == day,
                AttRegister.class_id.in_(class_ids),
            )
        }
        if class_ids
        else {}
    )

    total = StatusCounts()
    rows: list[DayClass] = []
    absences: list[DayAbsence] = []
    for cls in classes:
        register = registers.get(cls.id)
        counted = (
            counts_of(line.status for line in register.lines)
            if register
            else StatusCounts()
        )
        add_counts(total, counted)
        rows.append(
            DayClass(
                class_id=cls.id,
                class_name=cls.name,
                grade_level=cls.grade_level.name,
                student_count=sizes.get(cls.id, 0),
                taken=register is not None,
                register_id=register.id if register else None,
                counts=counted,
                taken_by=user_ref(register.taken_by) if register else None,
                taken_at=register.taken_at if register else None,
            )
        )
        if register is None:
            continue
        missing = [
            line
            for line in register.lines
            if line.status in (AttendanceStatus.absent, AttendanceStatus.late)
        ]
        missing.sort(
            key=lambda ln: (ln.student.last_name.lower(), ln.student.first_name.lower())
        )
        absences.extend(
            DayAbsence(
                register_id=register.id,
                student_id=line.student_id,
                student_number=line.student.student_number,
                full_name=line.student.full_name,
                class_id=cls.id,
                class_name=cls.name,
                status=line.status,
                minutes_late=line.minutes_late,
                reason=line.reason,
            )
            for line in missing
        )
    return DayBoard(
        date=day,
        weekday=weekday,
        academic_year=Ref(id=year.id, name=year.name),
        term=Ref(id=term.id, name=term.name) if term else None,
        is_school_day=why_not is None,
        why_not=why_not,
        classes_total=len(classes),
        classes_taken=len(registers),
        counts=total,
        classes=rows,
        absences=absences,
        closure=closure,
        mode=mode,
        lessons_total=lessons_total,
        lessons_taken=lessons_taken,
    )


# ── Class summary ─────────────────────────────────────────────────────────────

CLASS_SUMMARY_SORTS = ("name", "rate", "absent")


def _default_term(terms: list[SchTerm], now: date) -> SchTerm | None:
    """The term running today, else the last one that has started, else the
    first."""
    for term in terms:
        if term.start_date <= now <= term.end_date:
            return term
    started = [t for t in terms if t.start_date <= now]
    if started:
        return started[-1]
    return terms[0] if terms else None


def _resolve_term(
    db: Session, cls: SchClass, term_id: UUID | None, *, company_id: UUID
) -> tuple[SchTerm, list[SchTerm]]:
    terms = _year_terms(db, cls.academic_year_id)
    if term_id is None:
        term = _default_term(terms, today(db, company_id))
        if term is None:
            raise field_error("term_id", f"{cls.academic_year.name} has no terms.")
        return term, terms
    term = next((t for t in terms if t.id == term_id), None)
    if term is None:
        other = (
            db.query(SchTerm)
            .filter(SchTerm.id == term_id, SchTerm.company_id == company_id)
            .first()
        )
        message = (
            f"{other.name} is not a term of {cls.academic_year.name}."
            if other
            else "Term not found."
        )
        raise field_error("term_id", message)
    return term, terms


def _sort_students(rows: list[ClassSummaryStudent], sort: str | None, names):
    key = (sort or "name").strip()
    descending = key.startswith("-")
    key = key.lstrip("-+")
    if key not in CLASS_SUMMARY_SORTS:
        key, descending = "name", False
    rows.sort(key=lambda r: names[r.student_id])  # stable base: by name
    if key == "name":
        if descending:
            rows.reverse()
        return rows
    if key == "rate":
        rated = [r for r in rows if r.rate is not None]
        unrated = [r for r in rows if r.rate is None]
        rated.sort(key=lambda r: r.rate, reverse=descending)
        return rated + unrated
    rows.sort(key=lambda r: r.absent, reverse=descending)
    return rows


def class_summary(
    db: Session,
    *,
    company_id: UUID,
    class_id: UUID,
    term_id: UUID | None,
    sort: str | None = None,
) -> ClassSummary:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    term, terms = _resolve_term(db, cls, term_id, company_id=company_id)

    registers = (
        db.query(AttRegister.id)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id == cls.id,
            AttRegister.date >= term.start_date,
            AttRegister.date <= term.end_date,
        )
        .count()
    )
    marks = (
        db.query(AttLine.student_id, AttLine.status, func.count(AttLine.id))
        .join(AttRegister, AttRegister.id == AttLine.register_id)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id == cls.id,
            AttRegister.date >= term.start_date,
            AttRegister.date <= term.end_date,
        )
        .group_by(AttLine.student_id, AttLine.status)
        .all()
    )
    per_student: dict[UUID, StatusCounts] = {}
    for student_id, status_, n in marks:
        counts = per_student.setdefault(student_id, StatusCounts())
        setattr(counts, status_.value, n)
        counts.total += n

    # Everyone in the class at some point of the term, and anyone marked.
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
    student_ids = {e.student_id for e in enrollments} | set(per_student)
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
        counts = per_student.get(s.id, StatusCounts())
        add_counts(total, counts)
        rows.append(
            ClassSummaryStudent(
                student_id=s.id,
                student_number=s.student_number,
                full_name=s.full_name,
                present=counts.present,
                absent=counts.absent,
                late=counts.late,
                excused=counts.excused,
                marked=counts.total,
                rate=rate(counts),
                in_class=s.id in still_in,
            )
        )
    return ClassSummary(
        class_id=cls.id,
        class_name=cls.name,
        academic_year=Ref(id=cls.academic_year.id, name=cls.academic_year.name),
        term=_term_ref(term),
        terms=[_term_ref(t) for t in terms],
        registers_taken=registers,
        counts=total,
        rate=rate(total),
        students=_sort_students(rows, sort, names),
    )


# ── Student summary ───────────────────────────────────────────────────────────


def student_summary(
    db: Session,
    *,
    company_id: UUID,
    student_id: UUID,
    academic_year_id: UUID | None,
) -> StudentSummary:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    if academic_year_id is None:
        year = current_year(db, company_id)
        if year is None:
            raise field_error(
                "academic_year_id", "There is no current academic year. Pick one."
            )
    else:
        year = get_or_404(
            db,
            SchAcademicYear,
            academic_year_id,
            company_id=company_id,
            label="Academic year",
        )
    terms = _year_terms(db, year.id)

    lines = (
        db.query(AttLine, AttRegister)
        .join(AttRegister, AttRegister.id == AttLine.register_id)
        .join(SchClass, SchClass.id == AttRegister.class_id)
        .filter(
            AttLine.student_id == student.id,
            AttRegister.company_id == company_id,
            SchClass.academic_year_id == year.id,
        )
        .order_by(AttRegister.date.desc(), func.lower(SchClass.name))
        .all()
    )
    by_term: dict[UUID, list[AttendanceStatus]] = {}
    for line, register in lines:
        by_term.setdefault(register.term_id, []).append(line.status)

    total = StatusCounts()
    term_rows = []
    for term in terms:
        counts = counts_of(by_term.get(term.id, []))
        add_counts(total, counts)
        term_rows.append(
            StudentTermSummary(term=_term_ref(term), counts=counts, rate=rate(counts))
        )
    from .lesson_reports import student_lessons

    lessons_in_use, lesson_subjects, missed_lessons = student_lessons(
        db, company_id=company_id, student_id=student.id, year_id=year.id
    )
    days = [
        StudentDay(
            register_id=register.id,
            date=register.date,
            class_id=register.class_id,
            class_name=register.school_class.name,
            status=line.status,
            minutes_late=line.minutes_late,
            reason=line.reason,
        )
        for line, register in lines
        if line.status != AttendanceStatus.present
    ]
    return StudentSummary(
        student_id=student.id,
        student_number=student.student_number,
        full_name=student.full_name,
        academic_year=Ref(id=year.id, name=year.name),
        terms=term_rows,
        counts=total,
        rate=rate(total),
        days=days,
        lessons_in_use=lessons_in_use,
        lesson_subjects=lesson_subjects,
        missed_lessons=missed_lessons,
    )
