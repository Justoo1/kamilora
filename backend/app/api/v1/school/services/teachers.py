"""Teachers: HR employees who teach.

Adding a teacher picks an existing employee; the employee record (contract,
salary, leave) stays in HR. A teacher who has taught a class keeps that
history: removing them is refused while any class names them, and marking
them inactive takes them out of the pickers instead.
"""

from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.hr.models import Employee, EmployeeStatus
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.validators import company_today, field_error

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
    BulkDeleteFailure,
    BulkDeleteResult,
    EmployeeOption,
    Ref,
    TeacherCreate,
    TeacherResponse,
    TeacherTime,
    TeacherTimesIn,
    TeacherTimesResponse,
    TeacherUpdate,
)
from .common import (
    WEEKDAY_LABELS,
    conflict,
    current_year,
    get_or_404,
    get_or_422,
    post_note,
    school_days,
)

#: The thread a teacher's changes go on: their HR employee record's.
EMPLOYEE_THREAD = Employee.__chatter_model__


def _employee_name(emp: Employee) -> str:
    given = emp.preferred_name or emp.first_name
    return " ".join(p for p in (given, emp.last_name) if p)


def _response(
    db: Session, teacher: SchTeacher, year_id: UUID | None
) -> TeacherResponse:
    emp = teacher.employee
    class_teacher_of: list[Ref] = []
    teaches: list[str] = []
    if year_id is not None:
        classes = (
            db.query(SchClass)
            .filter(
                SchClass.class_teacher_id == teacher.id,
                SchClass.academic_year_id == year_id,
            )
            .order_by(SchClass.name)
            .all()
        )
        class_teacher_of = [Ref(id=c.id, name=c.name) for c in classes]
        rows = (
            db.query(SchClassSubject)
            .join(SchClass, SchClass.id == SchClassSubject.class_id)
            .filter(
                SchClassSubject.teacher_id == teacher.id,
                SchClass.academic_year_id == year_id,
            )
            .order_by(SchClass.name)
            .all()
        )
        teaches = [f"{r.subject.name} — {r.school_class.name}" for r in rows]
    return TeacherResponse(
        id=teacher.id,
        employee_id=teacher.employee_id,
        name=_employee_name(emp),
        employee_number=emp.employee_number,
        work_email=emp.work_email,
        department=emp.department.name if emp.department else None,
        is_active=teacher.is_active,
        notes=teacher.notes,
        class_teacher_of=class_teacher_of,
        teaches=teaches,
    )


TEACHER_SORT = {
    "name": func.lower(Employee.first_name),
    "employee_number": func.lower(Employee.employee_number),
    "is_active": SchTeacher.is_active,
}


def teachers_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    is_active: bool | None = None,
    sort: str | None = None,
):
    from core.sorting import apply_sort

    query = (
        db.query(SchTeacher)
        .join(Employee, Employee.id == SchTeacher.employee_id)
        .filter(SchTeacher.company_id == company_id)
    )
    cond = ilike_any(
        q,
        Employee.first_name,
        Employee.last_name,
        Employee.preferred_name,
        Employee.employee_number,
        Employee.work_email,
    )
    if cond is not None:
        query = query.filter(cond)
    if is_active is not None:
        query = query.filter(SchTeacher.is_active.is_(is_active))
    return apply_sort(
        query,
        sort,
        TEACHER_SORT,
        default=[func.lower(Employee.first_name), func.lower(Employee.last_name)],
        tiebreak=SchTeacher.id,
    )


def decorate(
    db: Session, company_id: UUID, rows: list[SchTeacher]
) -> list[TeacherResponse]:
    year = current_year(db, company_id)
    return [_response(db, t, year.id if year else None) for t in rows]


def get_teacher(db: Session, teacher_id: UUID, *, company_id: UUID) -> TeacherResponse:
    teacher = get_or_404(
        db, SchTeacher, teacher_id, company_id=company_id, label="Teacher"
    )
    year = current_year(db, company_id)
    return _response(db, teacher, year.id if year else None)


def teacher_options(db: Session, *, company_id: UUID) -> list[Ref]:
    rows = (
        db.query(SchTeacher)
        .join(Employee, Employee.id == SchTeacher.employee_id)
        .filter(SchTeacher.company_id == company_id, SchTeacher.is_active.is_(True))
        .order_by(func.lower(Employee.first_name), func.lower(Employee.last_name))
        .all()
    )
    return [Ref(id=t.id, name=t.name) for t in rows]


def employee_options(
    db: Session, *, company_id: UUID, q: str | None, limit: int
) -> list[EmployeeOption]:
    """Employees to pick a new teacher from: active or on leave, by name."""
    teacher_ids = {
        eid
        for (eid,) in db.query(SchTeacher.employee_id).filter(
            SchTeacher.company_id == company_id
        )
    }
    query = db.query(Employee).filter(
        Employee.company_id == company_id,
        or_(
            Employee.status == EmployeeStatus.active,
            Employee.status == EmployeeStatus.on_leave,
        ),
    )
    cond = ilike_any(
        q,
        Employee.first_name,
        Employee.last_name,
        Employee.preferred_name,
        Employee.employee_number,
    )
    if cond is not None:
        query = query.filter(cond)
    rows = (
        query.order_by(func.lower(Employee.first_name), func.lower(Employee.last_name))
        .limit(limit)
        .all()
    )
    return [
        EmployeeOption(
            id=e.id,
            name=_employee_name(e),
            employee_number=e.employee_number,
            is_teacher=e.id in teacher_ids,
        )
        for e in rows
    ]


def create_teacher(
    db: Session, data: TeacherCreate, *, company_id: UUID
) -> TeacherResponse:
    emp = get_or_422(
        db,
        Employee,
        data.employee_id,
        company_id=company_id,
        label="Employee",
        field="employee_id",
    )
    existing = (
        db.query(SchTeacher)
        .filter(SchTeacher.company_id == company_id, SchTeacher.employee_id == emp.id)
        .first()
    )
    if existing is not None:
        raise field_error(
            "employee_id", f"{_employee_name(emp)} is already a teacher.", 409
        )
    teacher = SchTeacher(company_id=company_id, employee_id=emp.id, notes=data.notes)
    db.add(teacher)
    safe_commit(db)
    db.refresh(teacher)
    return get_teacher(db, teacher.id, company_id=company_id)


def update_teacher(
    db: Session, teacher_id: UUID, data: TeacherUpdate, *, company_id: UUID
) -> TeacherResponse:
    teacher = get_or_404(
        db, SchTeacher, teacher_id, company_id=company_id, label="Teacher"
    )
    fields = data.model_dump(exclude_unset=True)
    if "is_active" in fields and fields["is_active"] is None:
        raise field_error("is_active", "Active is required.")
    for key, value in fields.items():
        setattr(teacher, key, value)
    safe_commit(db)
    return get_teacher(db, teacher.id, company_id=company_id)


def _in_use(db: Session, teacher: SchTeacher) -> str | None:
    classes = (
        db.query(func.count(SchClass.id))
        .filter(SchClass.class_teacher_id == teacher.id)
        .scalar()
    )
    subjects = (
        db.query(func.count(SchClassSubject.id))
        .filter(SchClassSubject.teacher_id == teacher.id)
        .scalar()
    )
    lessons = (
        db.query(func.count(SchTimetableSlot.id))
        .filter(SchTimetableSlot.teacher_id == teacher.id)
        .scalar()
    )
    if classes or subjects or lessons:
        parts = []
        if classes:
            parts.append(
                f"class teacher of {classes} class{'es' if classes != 1 else ''}"
            )
        if subjects:
            parts.append(
                f"teaches {subjects} class subject{'s' if subjects != 1 else ''}"
            )
        if lessons:
            parts.append(
                f"timetabled for {lessons} lesson{'s' if lessons != 1 else ''}"
            )
        return (
            f"{teacher.name} is {' and '.join(parts)}, past or present, and can't be "
            "removed. Mark them inactive instead."
        )
    return None


def delete_teacher(db: Session, teacher_id: UUID, *, company_id: UUID) -> None:
    teacher = get_or_404(
        db, SchTeacher, teacher_id, company_id=company_id, label="Teacher"
    )
    reason = _in_use(db, teacher)
    if reason:
        raise conflict(reason)
    db.delete(teacher)
    safe_commit(db)


def bulk_delete_teachers(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(SchTeacher)
        .filter(SchTeacher.company_id == company_id, SchTeacher.id.in_(ids))
        .all()
    )
    failed: list[BulkDeleteFailure] = []
    deleted = 0
    for teacher in rows:
        reason = _in_use(db, teacher)
        if reason:
            failed.append(
                BulkDeleteFailure(id=teacher.id, label=teacher.name, reason=reason)
            )
            continue
        db.delete(teacher)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Teaching times ────────────────────────────────────────────────────────────


def _current_term(db: Session, company_id: UUID) -> SchTerm | None:
    today = company_today(db, company_id)
    return (
        db.query(SchTerm)
        .filter(
            SchTerm.company_id == company_id,
            SchTerm.start_date <= today,
            SchTerm.end_date >= today,
        )
        .first()
    )


def _times_response(
    db: Session, teacher: SchTeacher, *, company_id: UUID
) -> TeacherTimesResponse:
    rows = (
        db.query(SchTeacherUnavailable)
        .join(SchPeriod, SchPeriod.id == SchTeacherUnavailable.period_id)
        .filter(SchTeacherUnavailable.teacher_id == teacher.id)
        .order_by(SchTeacherUnavailable.weekday, SchPeriod.sequence)
        .all()
    )
    lessons: list[str] = []
    term = _current_term(db, company_id)
    if term is not None and rows:
        off = {(r.weekday, r.period_id) for r in rows}
        slots = (
            db.query(SchTimetableSlot)
            .join(SchPeriod, SchPeriod.id == SchTimetableSlot.period_id)
            .filter(
                SchTimetableSlot.term_id == term.id,
                SchTimetableSlot.teacher_id == teacher.id,
            )
            .order_by(SchTimetableSlot.weekday, SchPeriod.sequence)
            .all()
        )
        lessons = [
            f"{WEEKDAY_LABELS[s.weekday]} {s.period.name}: "
            f"{s.class_subject.subject.name}, {s.school_class.name}"
            for s in slots
            if (s.weekday, s.period_id) in off
        ]
    return TeacherTimesResponse(
        teacher=Ref(id=teacher.id, name=teacher.name),
        unavailable=[
            TeacherTime(weekday=r.weekday, period_id=r.period_id) for r in rows
        ],
        lessons_then=lessons,
    )


def teacher_times(
    db: Session, teacher_id: UUID, *, company_id: UUID
) -> TeacherTimesResponse:
    teacher = get_or_404(
        db, SchTeacher, teacher_id, company_id=company_id, label="Teacher"
    )
    return _times_response(db, teacher, company_id=company_id)


def set_teacher_times(
    db: Session,
    teacher_id: UUID,
    data: TeacherTimesIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> TeacherTimesResponse:
    """Replace the times a teacher can't teach. Each must be a school day and
    a teaching period (not a break, not inactive). The change is noted on the
    teacher's HR employee thread: teachers have no thread of their own."""
    teacher = get_or_404(
        db, SchTeacher, teacher_id, company_id=company_id, label="Teacher"
    )
    days = set(school_days(db, company_id))
    periods = {
        p.id: p
        for p in db.query(SchPeriod).filter(
            SchPeriod.company_id == company_id,
            SchPeriod.id.in_({t.period_id for t in data.unavailable}),
        )
    }
    existing = {
        (r.weekday, r.period_id): r
        for r in db.query(SchTeacherUnavailable).filter(
            SchTeacherUnavailable.teacher_id == teacher.id
        )
    }
    wanted: dict[tuple[int, UUID], SchPeriod] = {}
    for i, t in enumerate(data.unavailable):
        period = periods.get(t.period_id)
        field = f"unavailable.{i}"
        if t.weekday not in days:
            raise field_error(
                field, f"{WEEKDAY_LABELS[t.weekday]} is not a school day."
            )
        if period is None:
            raise field_error(field, "Period not found.")
        if period.is_break:
            raise field_error(field, f"{period.name} is a break.")
        if not period.is_active and (t.weekday, period.id) not in existing:
            raise field_error(field, f"{period.name} is inactive.")
        wanted[(t.weekday, period.id)] = period

    def label(key: tuple[int, UUID], period: SchPeriod) -> tuple[tuple, str]:
        return (key[0], period.sequence), f"{WEEKDAY_LABELS[key[0]]} {period.name}"

    added = sorted(label(k, p) for k, p in wanted.items() if k not in existing)
    removed = sorted(label(k, r.period) for k, r in existing.items() if k not in wanted)
    for key, row in existing.items():
        if key not in wanted:
            db.delete(row)
    for key in wanted:
        if key not in existing:
            db.add(
                SchTeacherUnavailable(
                    company_id=company_id,
                    teacher_id=teacher.id,
                    weekday=key[0],
                    period_id=key[1],
                )
            )
    safe_flush(db)
    if added or removed:
        lines = []
        if added:
            lines.append("Can't teach: " + ", ".join(text for _, text in added))
        if removed:
            lines.append("Can teach again: " + ", ".join(text for _, text in removed))
        post_note(
            db,
            res_model=EMPLOYEE_THREAD,
            res_id=teacher.employee_id,
            company_id=company_id,
            actor_id=actor_id,
            body="Teaching times changed:\n" + "\n".join(lines),
        )
    else:
        safe_commit(db)
    return _times_response(db, teacher, company_id=company_id)
