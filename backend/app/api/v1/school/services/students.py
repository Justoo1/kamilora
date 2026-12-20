"""Students: admission, the record, leaving and readmission.

- The student number is drawn from the ``sch_student`` sequence (STU00001)
  unless the school types its own; either way it is unique per school.
- A student who leaves (graduated, transferred, withdrawn) gets a ``left_on``
  date, and their open class enrollment ends that day with them.
- A student with class history is never deleted; they are marked withdrawn,
  which keeps the history a report card or transcript will need.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequences_services
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import check_not_future, company_today, field_error

from ..models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchGuardianLink,
    SchStudent,
    StudentStatus,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    CurrentClass,
    EnrollmentHistoryItem,
    GuardianSummary,
    StudentCreate,
    StudentListItem,
    StudentOption,
    StudentResponse,
    StudentUpdate,
)
from .common import (
    ENROLLMENT_STATUS_LABELS,
    STUDENT_STATUS_LABELS,
    current_year,
    fmt_date,
    get_or_404,
    post_note,
)
from .photos import delete_photo_files, photo_version

RES_MODEL = SchStudent.__chatter_model__
SEQUENCE_CODE = "sch_student"


# ── Reads ─────────────────────────────────────────────────────────────────────


def _active_enrollment_filter(year_id: UUID | None):
    conds = [SchEnrollment.status == EnrollmentStatus.active]
    if year_id is not None:
        conds.append(SchEnrollment.academic_year_id == year_id)
    return and_(*conds)


def _current_class_name_subquery(year_id: UUID | None):
    """The student's class name this year, for sorting by class."""
    return (
        select(SchClass.name)
        .join(SchEnrollment, SchEnrollment.class_id == SchClass.id)
        .where(
            SchEnrollment.student_id == SchStudent.id,
            _active_enrollment_filter(year_id),
        )
        .limit(1)
        .correlate(SchStudent)
        .scalar_subquery()
    )


def students_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    status: StudentStatus | None = None,
    gender: str | None = None,
    class_id: UUID | None = None,
    grade_level_id: UUID | None = None,
    without_class: bool = False,
    sort: str | None = None,
):
    year = current_year(db, company_id)
    year_id = year.id if year else None
    query = db.query(SchStudent).filter(SchStudent.company_id == company_id)

    full_name = func.concat_ws(
        " ", SchStudent.first_name, SchStudent.middle_name, SchStudent.last_name
    )
    cond = ilike_any(
        q,
        SchStudent.student_number,
        SchStudent.first_name,
        SchStudent.middle_name,
        SchStudent.last_name,
        full_name,
        SchStudent.phone,
        SchStudent.email,
    )
    if cond is not None:
        query = query.filter(cond)
    if status is not None:
        query = query.filter(SchStudent.status == status)
    if gender:
        query = query.filter(SchStudent.gender == gender)
    if class_id is not None:
        query = query.filter(
            SchStudent.id.in_(
                select(SchEnrollment.student_id).where(
                    SchEnrollment.class_id == class_id,
                    SchEnrollment.status == EnrollmentStatus.active,
                )
            )
        )
    if grade_level_id is not None:
        query = query.filter(
            SchStudent.id.in_(
                select(SchEnrollment.student_id)
                .join(SchClass, SchClass.id == SchEnrollment.class_id)
                .where(
                    SchClass.grade_level_id == grade_level_id,
                    _active_enrollment_filter(year_id),
                )
            )
        )
    if without_class:
        query = query.filter(
            SchStudent.status == StudentStatus.active,
            ~SchStudent.id.in_(
                select(SchEnrollment.student_id).where(
                    _active_enrollment_filter(year_id)
                )
            ),
        )

    columns = {
        "student_number": func.lower(SchStudent.student_number),
        "first_name": func.lower(SchStudent.first_name),
        "last_name": func.lower(SchStudent.last_name),
        "gender": SchStudent.gender,
        "date_of_birth": SchStudent.date_of_birth,
        "admission_date": SchStudent.admission_date,
        "status": SchStudent.status,
        "current_class": func.lower(_current_class_name_subquery(year_id)),
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[func.lower(SchStudent.last_name), func.lower(SchStudent.first_name)],
        tiebreak=SchStudent.id,
    )


def _current_classes(
    db: Session, company_id: UUID, student_ids: list[UUID]
) -> dict[UUID, CurrentClass]:
    """Each student's active class: this year's if there is a current year,
    otherwise their latest active one."""
    if not student_ids:
        return {}
    year = current_year(db, company_id)
    q = (
        db.query(SchEnrollment, SchClass, SchAcademicYear)
        .join(SchClass, SchClass.id == SchEnrollment.class_id)
        .join(SchAcademicYear, SchAcademicYear.id == SchEnrollment.academic_year_id)
        .filter(
            SchEnrollment.student_id.in_(student_ids),
            SchEnrollment.status == EnrollmentStatus.active,
        )
    )
    if year is not None:
        q = q.filter(SchEnrollment.academic_year_id == year.id)
    result: dict[UUID, CurrentClass] = {}
    for enr, cls, yr in q.order_by(SchAcademicYear.start_date.asc()).all():
        result[enr.student_id] = CurrentClass(
            enrollment_id=enr.id, class_id=cls.id, name=cls.name, academic_year=yr.name
        )
    return result


def _primary_guardians(db: Session, student_ids: list[UUID]) -> dict[UUID, str]:
    if not student_ids:
        return {}
    rows = (
        db.query(SchGuardianLink)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            SchGuardianLink.is_primary.is_(True),
        )
        .all()
    )
    return {r.student_id: r.partner.name for r in rows}


def _list_item(s: SchStudent, classes: dict, guardians: dict) -> dict:
    return dict(
        id=s.id,
        student_number=s.student_number,
        full_name=s.full_name,
        first_name=s.first_name,
        middle_name=s.middle_name,
        last_name=s.last_name,
        gender=s.gender,
        date_of_birth=s.date_of_birth,
        admission_date=s.admission_date,
        status=s.status,
        current_class=classes.get(s.id),
        primary_guardian=guardians.get(s.id),
        photo_version=photo_version(s),
    )


def decorate(
    db: Session, company_id: UUID, rows: list[SchStudent]
) -> list[StudentListItem]:
    ids = [s.id for s in rows]
    classes = _current_classes(db, company_id, ids)
    guardians = _primary_guardians(db, ids)
    return [StudentListItem(**_list_item(s, classes, guardians)) for s in rows]


def guardian_summaries(student: SchStudent) -> list[GuardianSummary]:
    return [
        GuardianSummary(
            link_id=link.id,
            partner_id=link.partner_id,
            name=link.partner.name,
            relationship_type=link.relationship_type,
            is_primary=link.is_primary,
            is_emergency_contact=link.is_emergency_contact,
            phone=link.partner.phone,
            mobile=link.partner.mobile,
            email=link.partner.email,
        )
        for link in student.guardian_links
    ]


def _history(db: Session, student_id: UUID) -> list[EnrollmentHistoryItem]:
    rows = (
        db.query(SchEnrollment, SchClass, SchAcademicYear)
        .join(SchClass, SchClass.id == SchEnrollment.class_id)
        .join(SchAcademicYear, SchAcademicYear.id == SchEnrollment.academic_year_id)
        .filter(SchEnrollment.student_id == student_id)
        .order_by(SchAcademicYear.start_date.desc(), SchEnrollment.enrolled_on.desc())
        .all()
    )
    return [
        EnrollmentHistoryItem(
            id=enr.id,
            class_id=cls.id,
            class_name=cls.name,
            academic_year=yr.name,
            grade_level=cls.grade_level.name,
            status=enr.status,
            enrolled_on=enr.enrolled_on,
            ended_on=enr.ended_on,
            notes=enr.notes,
        )
        for enr, cls, yr in rows
    ]


def to_response(db: Session, student: SchStudent) -> StudentResponse:
    classes = _current_classes(db, student.company_id, [student.id])
    guardians = _primary_guardians(db, [student.id])
    return StudentResponse(
        **_list_item(student, classes, guardians),
        left_on=student.left_on,
        email=student.email,
        phone=student.phone,
        address=student.address,
        city=student.city,
        previous_school=student.previous_school,
        medical_notes=student.medical_notes,
        notes=student.notes,
        guardians=guardian_summaries(student),
        enrollments=_history(db, student.id),
    )


def get_student(db: Session, student_id: UUID, *, company_id: UUID) -> StudentResponse:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    return to_response(db, student)


def student_options(
    db: Session,
    *,
    company_id: UUID,
    q: str | None,
    limit: int,
    not_in_year_id: UUID | None = None,
) -> list[StudentOption]:
    """Active students for a picker. ``not_in_year_id`` leaves out those
    already in a class that year (the "Add students" picker on a class)."""
    query = db.query(SchStudent).filter(
        SchStudent.company_id == company_id, SchStudent.status == StudentStatus.active
    )
    full_name = func.concat_ws(
        " ", SchStudent.first_name, SchStudent.middle_name, SchStudent.last_name
    )
    cond = ilike_any(
        q,
        SchStudent.student_number,
        SchStudent.first_name,
        SchStudent.last_name,
        full_name,
    )
    if cond is not None:
        query = query.filter(cond)
    if not_in_year_id is not None:
        query = query.filter(
            ~SchStudent.id.in_(
                select(SchEnrollment.student_id).where(
                    SchEnrollment.academic_year_id == not_in_year_id,
                    SchEnrollment.status == EnrollmentStatus.active,
                )
            )
        )
    rows = (
        query.order_by(
            func.lower(SchStudent.last_name), func.lower(SchStudent.first_name)
        )
        .limit(limit)
        .all()
    )
    classes = _current_classes(db, company_id, [s.id for s in rows])
    return [
        StudentOption(
            id=s.id,
            student_number=s.student_number,
            full_name=s.full_name,
            current_class=classes[s.id].name if s.id in classes else None,
        )
        for s in rows
    ]


# ── Writes ────────────────────────────────────────────────────────────────────


def _guard_number(
    db: Session, company_id: UUID, number: str, exclude_id: UUID | None
) -> None:
    q = db.query(SchStudent).filter(
        SchStudent.company_id == company_id,
        func.upper(SchStudent.student_number) == number.upper(),
    )
    if exclude_id is not None:
        q = q.filter(SchStudent.id != exclude_id)
    holder = q.first()
    if holder is not None:
        raise field_error(
            "student_number",
            f"Student number {number} is already used by {holder.full_name}.",
            409,
        )


def draw_student_number(
    db: Session, company_id: UUID, *, reserved: frozenset[str] = frozenset()
) -> str:
    """The next free number from the ``sch_student`` sequence. Skips a number
    a school typed by hand earlier, so a draw never collides with one, and
    any in ``reserved`` (numbers an import file types further down)."""
    for _ in range(50):
        draw = sequences_services.next_by_code(db, company_id, SEQUENCE_CODE)
        if draw is None:
            raise field_error(
                "student_number",
                "No student number sequence is set up. Type a student number, or "
                "add a sequence with code sch_student in Settings → Sequences.",
            )
        taken = (
            db.query(SchStudent.id)
            .filter(
                SchStudent.company_id == company_id,
                func.upper(SchStudent.student_number) == draw.formatted.upper(),
            )
            .first()
        )
        if taken is None and draw.formatted.upper() not in reserved:
            return draw.formatted
    raise field_error(
        "student_number",
        "Couldn't find a free student number. Type one, or move the sequence on.",
    )


def _check_dates(
    db: Session,
    company_id: UUID,
    *,
    date_of_birth: date | None,
    admission_date: date | None,
    left_on: date | None,
) -> None:
    today = company_today(db, company_id)
    check_not_future(
        date_of_birth, today=today, label="Date of birth", field="date_of_birth"
    )
    check_not_future(left_on, today=today, label="Left on", field="left_on")
    if date_of_birth and admission_date and admission_date <= date_of_birth:
        raise field_error(
            "admission_date", "Admission date must be after Date of birth."
        )
    if admission_date and left_on and left_on < admission_date:
        raise field_error("left_on", "Left on must be on or after Admission date.")


def create_student(
    db: Session, data: StudentCreate, *, company_id: UUID, actor_id: UUID | None
) -> StudentResponse:
    _check_dates(
        db,
        company_id,
        date_of_birth=data.date_of_birth,
        admission_date=data.admission_date,
        left_on=None,
    )
    from ..tenant_hooks import check_students

    check_students(db, company_id, adding=1)
    target_class = None
    if data.class_id is not None:
        from .enrollments import check_can_enroll, load_class

        target_class = load_class(
            db, data.class_id, company_id=company_id, field="class_id"
        )
        check_can_enroll(db, target_class, adding=1, field="class_id")

    if data.student_number:
        _guard_number(db, company_id, data.student_number, None)
        number = data.student_number
    else:
        number = draw_student_number(db, company_id)

    values = data.model_dump(exclude={"class_id", "student_number"})
    student = SchStudent(
        company_id=company_id,
        student_number=number,
        status=StudentStatus.active,
        admission_date=data.admission_date or company_today(db, company_id),
        **{k: v for k, v in values.items() if k != "admission_date"},
    )
    db.add(student)
    db.flush()

    body = f"Student admitted. Student number {number}, admission date {fmt_date(student.admission_date)}."
    if target_class is not None:
        from .enrollments import add_enrollment

        enr = add_enrollment(
            db,
            target_class,
            student,
            enrolled_on=max(
                student.admission_date, target_class.academic_year.start_date
            ),
        )
        body += f"\nEnrolled in {target_class.name} ({target_class.academic_year.name}) from {fmt_date(enr.enrolled_on)}."
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=student.id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )
    db.refresh(student)
    return to_response(db, student)


_REQUIRED = ("student_number", "first_name", "last_name", "status")


def update_student(
    db: Session,
    student_id: UUID,
    data: StudentUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudentResponse:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    fields = data.model_dump(exclude_unset=True)
    for required in _REQUIRED:
        if required in fields and fields[required] is None:
            raise field_error(
                required, f"{required.replace('_', ' ').capitalize()} is required."
            )

    old_status = student.status
    new_status = fields.get("status", old_status)
    leaving = old_status == StudentStatus.active and new_status != StudentStatus.active
    returning = (
        old_status != StudentStatus.active and new_status == StudentStatus.active
    )

    if returning:
        from ..tenant_hooks import check_students

        check_students(db, company_id, adding=1)
    if leaving and fields.get("left_on") is None:
        fields["left_on"] = company_today(db, company_id)
    if returning:
        fields["left_on"] = None
    if new_status == StudentStatus.active and fields.get("left_on"):
        raise field_error(
            "left_on", "An active student has no Left on date. Change the status first."
        )

    _check_dates(
        db,
        company_id,
        date_of_birth=fields.get("date_of_birth", student.date_of_birth),
        admission_date=fields.get("admission_date", student.admission_date),
        left_on=fields.get("left_on", student.left_on),
    )
    if (
        "student_number" in fields
        and fields["student_number"] != student.student_number
    ):
        _guard_number(db, company_id, fields["student_number"], student.id)

    for key, value in fields.items():
        setattr(student, key, value)
    db.flush()

    if leaving:
        from .enrollments import end_active_enrollments

        outcome = (
            EnrollmentStatus.completed
            if new_status == StudentStatus.graduated
            else EnrollmentStatus.left
        )
        ended = end_active_enrollments(
            db, student, outcome=outcome, ended_on=student.left_on
        )
        # Status and Left on are logged by field tracking; the note adds only
        # what tracking can't see, the class they left with them.
        if ended:
            post_note(
                db,
                res_model=RES_MODEL,
                res_id=student.id,
                company_id=company_id,
                actor_id=actor_id,
                body=f"{STUDENT_STATUS_LABELS[new_status]}: class enrollment ended on "
                f"{fmt_date(student.left_on)}: "
                + ", ".join(
                    f"{e.school_class.name} ({ENROLLMENT_STATUS_LABELS[e.status].lower()})"
                    for e in ended
                )
                + ".",
            )
        else:
            safe_commit(db)
    elif returning:
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=student.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Student readmitted. Enrol them in a class from the class page or the student's Classes tab.",
        )
    else:
        safe_commit(db)
    db.refresh(student)
    return to_response(db, student)


def _delete_blocker(db: Session, student: SchStudent) -> str | None:
    count = (
        db.query(func.count(SchEnrollment.id))
        .filter(SchEnrollment.student_id == student.id)
        .scalar()
    )
    if count:
        return (
            f"{student.full_name} has class history ({count} enrollment"
            f"{'s' if count != 1 else ''}) and can't be deleted. Mark them withdrawn instead."
        )
    return None


def delete_student(db: Session, student_id: UUID, *, company_id: UUID) -> None:
    from .common import conflict

    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    reason = _delete_blocker(db, student)
    if reason:
        raise conflict(reason)
    stored = (student.photo_backend, student.photo_key)
    db.delete(student)
    safe_commit(db)
    delete_photo_files(*stored)


def bulk_delete_students(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(SchStudent)
        .filter(SchStudent.company_id == company_id, SchStudent.id.in_(ids))
        .all()
    )
    failed: list[BulkDeleteFailure] = []
    deleted = 0
    stored: list[tuple] = []
    for student in rows:
        reason = _delete_blocker(db, student)
        if reason:
            failed.append(
                BulkDeleteFailure(id=student.id, label=student.full_name, reason=reason)
            )
            continue
        stored.append((student.photo_backend, student.photo_key))
        db.delete(student)
        deleted += 1
    safe_commit(db)
    for backend, key in stored:
        delete_photo_files(backend, key)
    return BulkDeleteResult(deleted=deleted, failed=failed)
