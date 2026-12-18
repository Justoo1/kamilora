"""Enrollments: putting students in classes and moving them on.

The rules, enforced here and not only by hiding buttons (CB-27):

- Only an active student is enrolled, at most once per academic year at a
  time (the database holds this too: ``uq_sch_enrollments_active``).
- A class with a capacity never goes over it.
- An enrollment's dates lie inside its class's academic year.
- Moving a student to another class the same year ends the old enrollment
  as "moved" and opens the new one the same day.
- Promotion ends each student's enrollment as promoted / repeated and opens
  one in a class of a later year, or, for the last grade, marks the student
  graduated. A student moving on keeps their electives where the new class
  teaches the same subject. The class page's Promote and the year-end
  screen's whole-school promotion share ``move_on``.

Every change is written to the student's audit trail; a promotion is also
written to the class's.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import company_today, field_error

from ..models import (
    EnrollmentStatus,
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchStudent,
    SchStudentSubject,
    StudentStatus,
)
from ..schemas import (
    BulkDeleteFailure,
    ClassPromotion,
    ClassStudentItem,
    EnrollmentCreate,
    EnrollmentEnd,
    EnrollmentMove,
    EnrollmentResult,
    PromotionResult,
)
from .common import (
    ENROLLMENT_STATUS_LABELS,
    conflict,
    fmt_date,
    get_or_404,
    post_note,
    unprocessable,
)
from .photos import photo_version

STUDENT_MODEL = SchStudent.__chatter_model__
CLASS_MODEL = SchClass.__chatter_model__


def load_class(
    db: Session, class_id: UUID, *, company_id: UUID, field: str
) -> SchClass:
    cls = (
        db.query(SchClass)
        .filter(SchClass.id == class_id, SchClass.company_id == company_id)
        .first()
    )
    if cls is None:
        raise field_error(field, "Class not found.")
    return cls


def active_count(db: Session, class_id: UUID) -> int:
    return (
        db.query(func.count(SchEnrollment.id))
        .filter(
            SchEnrollment.class_id == class_id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .scalar()
    )


def check_can_enroll(db: Session, cls: SchClass, *, adding: int, field: str) -> None:
    if cls.capacity is None:
        return
    taken = active_count(db, cls.id)
    if taken + adding > cls.capacity:
        free = max(cls.capacity - taken, 0)
        raise field_error(
            field,
            f"{cls.name} is full: {taken} of {cls.capacity} places taken"
            + (f", {free} left." if free else "."),
        )


def _default_start(db: Session, cls: SchClass) -> date:
    """Today if it falls inside the class's year, else the nearer year edge."""
    today = company_today(db, cls.company_id)
    year = cls.academic_year
    return min(max(today, year.start_date), year.end_date)


def _check_in_year(cls: SchClass, day: date, *, field: str, label: str) -> None:
    year = cls.academic_year
    if not (year.start_date <= day <= year.end_date):
        raise field_error(
            field,
            f"{label} must fall within {year.name} "
            f"({year.start_date.isoformat()} to {year.end_date.isoformat()}).",
        )


def _active_in_year(
    db: Session, student_id: UUID, year_id: UUID
) -> SchEnrollment | None:
    return (
        db.query(SchEnrollment)
        .filter(
            SchEnrollment.student_id == student_id,
            SchEnrollment.academic_year_id == year_id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .first()
    )


def _why_not(db: Session, cls: SchClass, student: SchStudent) -> str | None:
    """Why ``student`` can't join ``cls``, or None if they can."""
    if student.status != StudentStatus.active:
        return f"{student.full_name} is not an active student."
    current = _active_in_year(db, student.id, cls.academic_year_id)
    if current is not None:
        if current.class_id == cls.id:
            return f"{student.full_name} is already in {cls.name}."
        return (
            f"{student.full_name} is already in {current.school_class.name} this year. "
            "Use Move class instead."
        )
    previous = (
        db.query(SchEnrollment)
        .filter(
            SchEnrollment.class_id == cls.id, SchEnrollment.student_id == student.id
        )
        .first()
    )
    if previous is not None:
        return (
            f"{student.full_name} was in {cls.name} before "
            f"({ENROLLMENT_STATUS_LABELS[previous.status].lower()}). Delete that enrollment "
            "first if it was a mistake."
        )
    return None


def add_enrollment(
    db: Session, cls: SchClass, student: SchStudent, *, enrolled_on: date
) -> SchEnrollment:
    """Insert one active enrollment. Callers have run the checks."""
    enr = SchEnrollment(
        company_id=cls.company_id,
        class_id=cls.id,
        student_id=student.id,
        academic_year_id=cls.academic_year_id,
        status=EnrollmentStatus.active,
        enrolled_on=enrolled_on,
    )
    db.add(enr)
    db.flush()
    return enr


# ── Reads ─────────────────────────────────────────────────────────────────────


def class_students(
    db: Session, class_id: UUID, *, company_id: UUID, include_past: bool = False
) -> list[ClassStudentItem]:
    get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    q = (
        db.query(SchEnrollment)
        .join(SchStudent, SchStudent.id == SchEnrollment.student_id)
        .filter(SchEnrollment.class_id == class_id)
    )
    if not include_past:
        q = q.filter(SchEnrollment.status == EnrollmentStatus.active)
    rows = q.order_by(
        func.lower(SchStudent.last_name), func.lower(SchStudent.first_name)
    ).all()
    return [
        ClassStudentItem(
            enrollment_id=e.id,
            student_id=e.student_id,
            student_number=e.student.student_number,
            full_name=e.student.full_name,
            gender=e.student.gender,
            status=e.status,
            enrolled_on=e.enrolled_on,
            ended_on=e.ended_on,
            photo_version=photo_version(e.student),
        )
        for e in rows
    ]


# ── Writes ────────────────────────────────────────────────────────────────────


def enroll_students(
    db: Session,
    class_id: UUID,
    data: EnrollmentCreate,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> EnrollmentResult:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    enrolled_on = data.enrolled_on or _default_start(db, cls)
    _check_in_year(cls, enrolled_on, field="enrolled_on", label="Enrolled on")

    students = (
        db.query(SchStudent)
        .filter(
            SchStudent.company_id == company_id,
            SchStudent.id.in_(list(dict.fromkeys(data.student_ids))),
        )
        .all()
    )
    if len(students) != len(set(data.student_ids)):
        raise field_error("student_ids", "One or more students were not found.")

    failed: list[BulkDeleteFailure] = []
    ok: list[SchStudent] = []
    for student in students:
        reason = _why_not(db, cls, student)
        if (
            reason is None
            and student.admission_date
            and enrolled_on < student.admission_date
        ):
            reason = (
                f"{student.full_name} was admitted on {fmt_date(student.admission_date)}, "
                "after the enrollment date."
            )
        if reason:
            failed.append(
                BulkDeleteFailure(id=student.id, label=student.full_name, reason=reason)
            )
        else:
            ok.append(student)
    if ok:
        check_can_enroll(db, cls, adding=len(ok), field="student_ids")

    for student in ok:
        add_enrollment(db, cls, student, enrolled_on=enrolled_on)
    safe_commit(db)
    for student in ok:
        post_note(
            db,
            res_model=STUDENT_MODEL,
            res_id=student.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Enrolled in {cls.name} ({cls.academic_year.name}) from {fmt_date(enrolled_on)}.",
        )
    return EnrollmentResult(enrolled=len(ok), failed=failed)


def _get_enrollment(
    db: Session, enrollment_id: UUID, *, company_id: UUID
) -> SchEnrollment:
    return get_or_404(
        db, SchEnrollment, enrollment_id, company_id=company_id, label="Enrollment"
    )


def _require_active(enr: SchEnrollment) -> None:
    if enr.status != EnrollmentStatus.active:
        raise unprocessable(
            f"This enrollment has already ended ({ENROLLMENT_STATUS_LABELS[enr.status].lower()})."
        )


def _check_end_date(enr: SchEnrollment, day: date, *, field: str, label: str) -> None:
    _check_in_year(enr.school_class, day, field=field, label=label)
    if day < enr.enrolled_on:
        raise field_error(
            field,
            f"{label} must be on or after the enrollment date ({fmt_date(enr.enrolled_on)}).",
        )


def end_enrollment(
    db: Session,
    enrollment_id: UUID,
    data: EnrollmentEnd,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    enr = _get_enrollment(db, enrollment_id, company_id=company_id)
    _require_active(enr)
    ended_on = data.ended_on or _default_start(db, enr.school_class)
    _check_end_date(enr, ended_on, field="ended_on", label="End date")
    enr.status = EnrollmentStatus.left
    enr.ended_on = ended_on
    enr.notes = data.notes or enr.notes
    db.flush()
    body = f"Taken off {enr.school_class.name} on {fmt_date(ended_on)}."
    if data.notes:
        body += f"\nReason: {data.notes}"
    post_note(
        db,
        res_model=STUDENT_MODEL,
        res_id=enr.student_id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )


def move_enrollment(
    db: Session,
    enrollment_id: UUID,
    data: EnrollmentMove,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    enr = _get_enrollment(db, enrollment_id, company_id=company_id)
    _require_active(enr)
    target = load_class(
        db, data.target_class_id, company_id=company_id, field="target_class_id"
    )
    if target.id == enr.class_id:
        raise field_error("target_class_id", "Pick a different class.")
    if target.academic_year_id != enr.academic_year_id:
        raise field_error(
            "target_class_id",
            "Move class is for the same academic year. Use promotion for next year's class.",
        )
    moved_on = data.moved_on or _default_start(db, enr.school_class)
    _check_end_date(enr, moved_on, field="moved_on", label="Moved on")
    check_can_enroll(db, target, adding=1, field="target_class_id")

    source_name = enr.school_class.name
    enr.status = EnrollmentStatus.moved
    enr.ended_on = moved_on
    db.flush()
    add_enrollment(db, target, enr.student, enrolled_on=moved_on)
    post_note(
        db,
        res_model=STUDENT_MODEL,
        res_id=enr.student_id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Moved from {source_name} to {target.name} on {fmt_date(moved_on)}.",
    )


def delete_enrollment(
    db: Session, enrollment_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """For an enrollment entered by mistake. A real departure is ended, not
    deleted, so the history stays."""
    enr = _get_enrollment(db, enrollment_id, company_id=company_id)
    student_id = enr.student_id
    label = (
        f"{enr.school_class.name} ({enr.school_class.academic_year.name}), "
        f"{ENROLLMENT_STATUS_LABELS[enr.status].lower()}, from {fmt_date(enr.enrolled_on)}"
    )
    db.delete(enr)
    db.flush()
    post_note(
        db,
        res_model=STUDENT_MODEL,
        res_id=student_id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Enrollment deleted: {label}.",
    )


def end_active_enrollments(
    db: Session, student: SchStudent, *, outcome: EnrollmentStatus, ended_on: date
) -> list[SchEnrollment]:
    """Close a leaving student's open enrollments. The caller commits."""
    rows = (
        db.query(SchEnrollment)
        .filter(
            SchEnrollment.student_id == student.id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .all()
    )
    for enr in rows:
        enr.status = outcome
        enr.ended_on = max(ended_on, enr.enrolled_on)
    db.flush()
    return rows


# ── Promotion ─────────────────────────────────────────────────────────────────

OUTCOMES = {
    "promote": EnrollmentStatus.promoted,
    "repeat": EnrollmentStatus.repeated,
    "complete": EnrollmentStatus.completed,
}
VERBS = {
    "promote": "Promoted",
    "repeat": "Repeating",
    "complete": "Completed the school",
}


def check_target(source: SchClass, action: str, target: SchClass) -> None:
    """The rules a promote / repeat target must meet (field errors)."""
    source_year = source.academic_year
    if target.academic_year.start_date <= source_year.start_date:
        raise field_error(
            "target_class_id",
            f"The target class must belong to a later academic year than {source_year.name}.",
        )
    if (
        action == "promote"
        and target.grade_level.sequence <= source.grade_level.sequence
    ):
        raise field_error(
            "target_class_id",
            f"Promotion goes to a higher grade level than {source.grade_level.name}. "
            "Use Repeat to keep students at the same level.",
        )
    if action == "repeat" and target.grade_level_id != source.grade_level_id:
        raise field_error(
            "target_class_id",
            f"Repeating students stay at {source.grade_level.name}. Pick a "
            f"{source.grade_level.name} class.",
        )


def carry_electives(
    db: Session, student_id: UUID, source: SchClass, target: SchClass
) -> list[str]:
    """Link a student moving on to the same elective subjects in ``target``
    where it teaches them. Returns the subjects carried."""
    taken = (
        db.query(SchStudentSubject)
        .join(SchClassSubject, SchClassSubject.id == SchStudentSubject.class_subject_id)
        .filter(
            SchStudentSubject.student_id == student_id,
            SchClassSubject.class_id == source.id,
        )
        .all()
    )
    if not taken:
        return []
    wanted = {row.class_subject.subject_id for row in taken}
    targets = (
        db.query(SchClassSubject)
        .filter(
            SchClassSubject.class_id == target.id,
            SchClassSubject.subject_id.in_(wanted),
        )
        .all()
    )
    already = {
        r.class_subject_id
        for r in db.query(SchStudentSubject.class_subject_id).filter(
            SchStudentSubject.student_id == student_id,
            SchStudentSubject.class_subject_id.in_([t.id for t in targets]),
        )
    }
    carried = []
    for cs in targets:
        if cs.subject.is_core:
            continue
        if cs.id not in already:
            db.add(
                SchStudentSubject(
                    company_id=target.company_id,
                    student_id=student_id,
                    class_subject_id=cs.id,
                )
            )
        carried.append(cs.subject.name)
    db.flush()
    return sorted(carried, key=str.lower)


class Moved:
    """One student moved on, for the notes written after the commit."""

    def __init__(self, enr: SchEnrollment, carried: list[str]):
        self.enrollment = enr
        self.carried = carried


def move_on(
    db: Session,
    source: SchClass,
    action: str,
    target: SchClass | None,
    student_ids: list[UUID],
    *,
    ended_on: date,
) -> tuple[list[Moved], list[BulkDeleteFailure]]:
    """End these students' enrollments in ``source`` as promoted, repeated or
    completed, and (promote, repeat) open one in ``target``. Checks each
    student; the caller has checked the target with ``check_target``. Flushes,
    never commits, so a whole school's promotion is one transaction."""
    enrollments = (
        db.query(SchEnrollment)
        .filter(
            SchEnrollment.class_id == source.id,
            SchEnrollment.student_id.in_(list(dict.fromkeys(student_ids))),
        )
        .all()
    )
    by_student = {e.student_id: e for e in enrollments}
    failed: list[BulkDeleteFailure] = []
    ready: list[SchEnrollment] = []
    for student_id in dict.fromkeys(student_ids):
        enr = by_student.get(student_id)
        if enr is None:
            failed.append(
                BulkDeleteFailure(
                    id=student_id,
                    label=str(student_id),
                    reason=f"Not in {source.name}.",
                )
            )
            continue
        if enr.status != EnrollmentStatus.active:
            failed.append(
                BulkDeleteFailure(
                    id=student_id,
                    label=enr.student.full_name,
                    reason=f"Already {ENROLLMENT_STATUS_LABELS[enr.status].lower()}.",
                )
            )
            continue
        if target is not None:
            reason = _why_not(db, target, enr.student)
            if reason:
                failed.append(
                    BulkDeleteFailure(
                        id=student_id, label=enr.student.full_name, reason=reason
                    )
                )
                continue
        ready.append(enr)

    if target is not None and ready:
        check_can_enroll(db, target, adding=len(ready), field="target_class_id")

    moved: list[Moved] = []
    for enr in ready:
        enr.status = OUTCOMES[action]
        enr.ended_on = max(ended_on, enr.enrolled_on)
        carried: list[str] = []
        if target is not None:
            add_enrollment(
                db, target, enr.student, enrolled_on=target.academic_year.start_date
            )
            carried = carry_electives(db, enr.student_id, source, target)
        else:
            enr.student.status = StudentStatus.graduated
            enr.student.left_on = enr.ended_on
        moved.append(Moved(enr, carried))
    db.flush()
    return moved, failed


def note_moves(
    db: Session,
    source: SchClass,
    action: str,
    target: SchClass | None,
    moved: list[Moved],
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    """The audit notes for a promotion, after it is committed."""
    if not moved:
        return
    verb = VERBS[action]
    where = f" to {target.name} ({target.academic_year.name})" if target else ""
    for m in moved:
        body = f"{verb} from {source.name}{where}."
        if m.carried:
            body += "\nElectives carried: " + ", ".join(m.carried) + "."
        post_note(
            db,
            res_model=STUDENT_MODEL,
            res_id=m.enrollment.student_id,
            company_id=company_id,
            actor_id=actor_id,
            # The status change itself (Active → Graduated) is logged by
            # field tracking; this says why.
            body=body,
        )
    post_note(
        db,
        res_model=CLASS_MODEL,
        res_id=source.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"{verb}{where}: {len(moved)} student{'s' if len(moved) != 1 else ''}.",
    )


def promote(
    db: Session,
    class_id: UUID,
    data: ClassPromotion,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> PromotionResult:
    source = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    today = company_today(db, company_id)
    ended_on = min(today, source.academic_year.end_date)

    target: SchClass | None = None
    if data.action in ("promote", "repeat"):
        target = load_class(
            db, data.target_class_id, company_id=company_id, field="target_class_id"
        )
        check_target(source, data.action, target)
    elif data.effective_on is not None:
        if data.effective_on > today:
            raise field_error("effective_on", "Effective date can't be in the future.")
        ended_on = data.effective_on

    moved, failed = move_on(
        db, source, data.action, target, data.student_ids, ended_on=ended_on
    )
    safe_commit(db)

    if not moved:
        if failed:
            raise conflict(
                "No student was moved: " + " ".join(f.reason for f in failed[:5])
            )
        return PromotionResult(moved=0, failed=failed)

    note_moves(
        db, source, data.action, target, moved, company_id=company_id, actor_id=actor_id
    )
    return PromotionResult(moved=len(moved), failed=failed)
