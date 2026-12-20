"""Classes and the subjects taught in them.

A class belongs to one academic year. Its name is unique within that year
(next year's "JHS 2A" is a different class). A class that has had students
is history and is not deleted. Its subject list is saved whole (the form's
table), and each add, removal or change of teacher is written to the class's
audit trail in words.
"""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_taken

from ..models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchGradeLevel,
    SchProgramme,
    SchSubject,
    SchTeacher,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    ClassCreate,
    ClassListItem,
    ClassOption,
    ClassResponse,
    ClassSubjectIn,
    ClassSubjectResponse,
    ClassUpdate,
    PresetPopulateResult,
    PresetSkipped,
    Ref,
)
from .common import conflict, get_or_404, get_or_422, post_note
from .timetable import class_subject_lessons, drop_class_events, follow_teacher_change

RES_MODEL = SchClass.__chatter_model__


def _student_counts(db: Session, class_ids: list[UUID]) -> dict[UUID, int]:
    if not class_ids:
        return {}
    return dict(
        db.query(SchEnrollment.class_id, func.count(SchEnrollment.id))
        .filter(
            SchEnrollment.class_id.in_(class_ids),
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .group_by(SchEnrollment.class_id)
        .all()
    )


def _ref(obj) -> Ref | None:
    return Ref(id=obj.id, name=obj.name) if obj is not None else None


def _list_item(cls: SchClass, counts: dict) -> dict:
    return dict(
        id=cls.id,
        name=cls.name,
        academic_year=_ref(cls.academic_year),
        academic_year_is_current=cls.academic_year.is_current,
        grade_level=_ref(cls.grade_level),
        programme=_ref(cls.programme),
        class_teacher=_ref(cls.class_teacher),
        capacity=cls.capacity,
        room=cls.room,
        student_count=counts.get(cls.id, 0),
    )


def _subject_response(row: SchClassSubject) -> ClassSubjectResponse:
    return ClassSubjectResponse(
        id=row.id,
        subject=Ref(id=row.subject.id, name=row.subject.name),
        subject_code=row.subject.code,
        is_core=row.subject.is_core,
        teacher=_ref(row.teacher),
        periods_per_week=row.periods_per_week,
        double_periods=row.double_periods,
        room=row.room,
    )


def to_response(db: Session, cls: SchClass) -> ClassResponse:
    counts = _student_counts(db, [cls.id])
    subjects = sorted(
        cls.subjects, key=lambda r: (not r.subject.is_core, r.subject.name.lower())
    )
    return ClassResponse(
        **_list_item(cls, counts),
        subjects=[_subject_response(r) for r in subjects],
    )


# ── Reads ─────────────────────────────────────────────────────────────────────


def classes_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    academic_year_id: UUID | None = None,
    grade_level_id: UUID | None = None,
    programme_id: UUID | None = None,
    class_teacher_id: UUID | None = None,
    sort: str | None = None,
):
    query = (
        db.query(SchClass)
        .join(SchAcademicYear, SchAcademicYear.id == SchClass.academic_year_id)
        .join(SchGradeLevel, SchGradeLevel.id == SchClass.grade_level_id)
        .filter(SchClass.company_id == company_id)
    )
    cond = ilike_any(q, SchClass.name, SchClass.room, SchGradeLevel.name)
    if cond is not None:
        query = query.filter(cond)
    if academic_year_id is not None:
        query = query.filter(SchClass.academic_year_id == academic_year_id)
    if grade_level_id is not None:
        query = query.filter(SchClass.grade_level_id == grade_level_id)
    if programme_id is not None:
        query = query.filter(SchClass.programme_id == programme_id)
    if class_teacher_id is not None:
        query = query.filter(SchClass.class_teacher_id == class_teacher_id)

    student_count = (
        select(func.count(SchEnrollment.id))
        .where(
            SchEnrollment.class_id == SchClass.id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .correlate(SchClass)
        .scalar_subquery()
    )
    columns = {
        "name": func.lower(SchClass.name),
        "academic_year": SchAcademicYear.start_date,
        "grade_level": SchGradeLevel.sequence,
        "capacity": SchClass.capacity,
        "room": func.lower(SchClass.room),
        "student_count": student_count,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[
            SchAcademicYear.start_date.desc(),
            SchGradeLevel.sequence,
            func.lower(SchClass.name),
        ],
        tiebreak=SchClass.id,
    )


def decorate(db: Session, rows: list[SchClass]) -> list[ClassListItem]:
    counts = _student_counts(db, [c.id for c in rows])
    return [ClassListItem(**_list_item(c, counts)) for c in rows]


def get_class(db: Session, class_id: UUID, *, company_id: UUID) -> ClassResponse:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    return to_response(db, cls)


def class_options(
    db: Session,
    *,
    company_id: UUID,
    academic_year_id: UUID | None,
    q: str | None,
    limit: int,
) -> list[ClassOption]:
    query = (
        db.query(SchClass)
        .join(SchAcademicYear, SchAcademicYear.id == SchClass.academic_year_id)
        .join(SchGradeLevel, SchGradeLevel.id == SchClass.grade_level_id)
        .filter(SchClass.company_id == company_id)
    )
    if academic_year_id is not None:
        query = query.filter(SchClass.academic_year_id == academic_year_id)
    cond = ilike_any(q, SchClass.name, SchGradeLevel.name)
    if cond is not None:
        query = query.filter(cond)
    rows = (
        query.order_by(
            SchAcademicYear.start_date.desc(),
            SchGradeLevel.sequence,
            func.lower(SchClass.name),
        )
        .limit(limit)
        .all()
    )
    counts = _student_counts(db, [c.id for c in rows])
    return [
        ClassOption(
            id=c.id,
            name=c.name,
            academic_year=c.academic_year.name,
            grade_level=c.grade_level.name,
            student_count=counts.get(c.id, 0),
            capacity=c.capacity,
        )
        for c in rows
    ]


# ── Writes ────────────────────────────────────────────────────────────────────


def _guard_name(
    db: Session, company_id: UUID, year_id: UUID, name: str, exclude_id
) -> None:
    if name_taken(
        db,
        SchClass.name,
        name,
        scope=(SchClass.company_id == company_id, SchClass.academic_year_id == year_id),
        exclude_id=exclude_id,
        id_column=SchClass.id,
    ):
        raise field_error(
            "name", f"A class named '{name}' already exists in that academic year.", 409
        )


def _active_or_422(db, model, record_id, *, company_id, label, field):
    row = get_or_422(
        db, model, record_id, company_id=company_id, label=label, field=field
    )
    if not row.is_active:
        raise field_error(field, f"{label} {row.name} is inactive.")
    return row


def create_class(
    db: Session, data: ClassCreate, *, company_id: UUID, actor_id: UUID | None
) -> ClassResponse:
    year = get_or_422(
        db,
        SchAcademicYear,
        data.academic_year_id,
        company_id=company_id,
        label="Academic year",
        field="academic_year_id",
    )
    _active_or_422(
        db,
        SchGradeLevel,
        data.grade_level_id,
        company_id=company_id,
        label="Grade level",
        field="grade_level_id",
    )
    programme = None
    if data.programme_id is not None:
        programme = _active_or_422(
            db,
            SchProgramme,
            data.programme_id,
            company_id=company_id,
            label="Programme",
            field="programme_id",
        )
    if data.class_teacher_id is not None:
        _active_or_422(
            db,
            SchTeacher,
            data.class_teacher_id,
            company_id=company_id,
            label="Teacher",
            field="class_teacher_id",
        )
    _guard_name(db, company_id, year.id, data.name, None)

    cls = SchClass(company_id=company_id, **data.model_dump())
    db.add(cls)
    db.flush()
    body = f"Class created for {year.name}."
    # A programme's subjects are the class's starting subject list.
    if programme is not None:
        active_subjects = [s for s in programme.subjects if s.is_active]
        for subject in active_subjects:
            db.add(
                SchClassSubject(
                    company_id=company_id, class_id=cls.id, subject_id=subject.id
                )
            )
        if active_subjects:
            body += (
                f"\nSubjects added from {programme.name}: "
                + ", ".join(s.name for s in active_subjects)
                + "."
            )
    db.flush()
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=cls.id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )
    db.refresh(cls)
    return to_response(db, cls)


def update_class(
    db: Session, class_id: UUID, data: ClassUpdate, *, company_id: UUID
) -> ClassResponse:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    fields = data.model_dump(exclude_unset=True)
    for required in ("name", "grade_level_id"):
        if required in fields and fields[required] is None:
            raise field_error(
                required,
                f"{required.replace('_id', '').replace('_', ' ').capitalize()} is required.",
            )
    if "name" in fields:
        _guard_name(db, company_id, cls.academic_year_id, fields["name"], cls.id)
    if fields.get("grade_level_id") and fields["grade_level_id"] != cls.grade_level_id:
        _active_or_422(
            db,
            SchGradeLevel,
            fields["grade_level_id"],
            company_id=company_id,
            label="Grade level",
            field="grade_level_id",
        )
    if fields.get("programme_id") and fields["programme_id"] != cls.programme_id:
        _active_or_422(
            db,
            SchProgramme,
            fields["programme_id"],
            company_id=company_id,
            label="Programme",
            field="programme_id",
        )
    if (
        fields.get("class_teacher_id")
        and fields["class_teacher_id"] != cls.class_teacher_id
    ):
        _active_or_422(
            db,
            SchTeacher,
            fields["class_teacher_id"],
            company_id=company_id,
            label="Teacher",
            field="class_teacher_id",
        )
    if fields.get("capacity") is not None:
        from .enrollments import active_count

        taken = active_count(db, cls.id)
        if fields["capacity"] < taken:
            raise field_error(
                "capacity",
                f"{cls.name} has {taken} students; capacity can't be lower than that.",
            )
    for key, value in fields.items():
        setattr(cls, key, value)
    safe_commit(db)  # field tracking writes the audit entries
    db.refresh(cls)
    return to_response(db, cls)


def set_class_subjects(
    db: Session,
    class_id: UUID,
    rows: list[ClassSubjectIn],
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> ClassResponse:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    seen: set[UUID] = set()
    for i, row in enumerate(rows):
        if row.subject_id in seen:
            raise field_error(f"{i}.subject_id", "This subject is listed twice.")
        seen.add(row.subject_id)

    subjects = {
        s.id: s
        for s in db.query(SchSubject).filter(
            SchSubject.company_id == company_id, SchSubject.id.in_(list(seen))
        )
    }
    teacher_ids = {r.teacher_id for r in rows if r.teacher_id is not None}
    teachers = {
        t.id: t
        for t in db.query(SchTeacher).filter(
            SchTeacher.company_id == company_id, SchTeacher.id.in_(list(teacher_ids))
        )
    }
    existing = {r.subject_id: r for r in cls.subjects}
    for i, row in enumerate(rows):
        subject = subjects.get(row.subject_id)
        if subject is None:
            raise field_error(f"{i}.subject_id", "Subject not found.")
        if not subject.is_active and row.subject_id not in existing:
            raise field_error(f"{i}.subject_id", f"{subject.name} is inactive.")
        if row.double_periods:
            most = (row.periods_per_week or 0) // 2
            if row.periods_per_week is None:
                raise field_error(
                    f"{i}.double_periods", "Set the periods per week first."
                )
            if row.double_periods > most:
                raise field_error(
                    f"{i}.double_periods",
                    f"{row.periods_per_week} periods a week make at most {most} "
                    f"double period{'s' if most != 1 else ''}.",
                )
        if row.teacher_id is not None:
            teacher = teachers.get(row.teacher_id)
            if teacher is None:
                raise field_error(f"{i}.teacher_id", "Teacher not found.")
            current = existing.get(row.subject_id)
            if not teacher.is_active and (
                current is None or current.teacher_id != teacher.id
            ):
                raise field_error(f"{i}.teacher_id", f"{teacher.name} is inactive.")

    removed = [cur for sid, cur in existing.items() if sid not in seen]
    placed = class_subject_lessons(db, [cur.id for cur in removed])
    for cur in removed:
        n = placed.get(cur.id)
        if n:
            raise field_error(
                "subjects",
                f"{cur.subject.name} is on the timetable in {n} period"
                f"{'s' if n != 1 else ''} and can't be removed. Take it off the "
                "timetable first.",
                409,
            )

    changes: list[str] = []
    for subject_id, current in list(existing.items()):
        if subject_id not in seen:
            changes.append(f"Removed {current.subject.name}")
            cls.subjects.remove(current)
    lesson_changes: list[str] = []
    for i, row in enumerate(rows):
        subject = subjects[row.subject_id]
        teacher = teachers.get(row.teacher_id) if row.teacher_id else None
        current = existing.get(row.subject_id)
        if current is None:
            cls.subjects.append(
                SchClassSubject(
                    company_id=company_id,
                    subject_id=subject.id,
                    teacher_id=row.teacher_id,
                    periods_per_week=row.periods_per_week,
                    double_periods=row.double_periods,
                    room=row.room,
                )
            )
            who = f" ({teacher.name})" if teacher else ""
            changes.append(f"Added {subject.name}{who}")
            continue
        if current.teacher_id != row.teacher_id:
            old = current.teacher.name if current.teacher else "no teacher"
            new = teacher.name if teacher else "no teacher"
            changes.append(f"{subject.name} teacher: {old} → {new}")
            lesson_changes += follow_teacher_change(
                db,
                current,
                current.teacher_id,
                teacher,
                company_id=company_id,
                field=f"{i}.teacher_id",
            )
            current.teacher_id = row.teacher_id
        if current.periods_per_week != row.periods_per_week:
            changes.append(
                f"{subject.name} periods per week: {current.periods_per_week or '—'} → "
                f"{row.periods_per_week or '—'}"
            )
            current.periods_per_week = row.periods_per_week
        if current.double_periods != row.double_periods:
            changes.append(
                f"{subject.name} double periods: {current.double_periods} → "
                f"{row.double_periods}"
            )
            current.double_periods = row.double_periods
        if (current.room or None) != row.room:
            changes.append(
                f"{subject.name} room: {current.room or '—'} → {row.room or '—'}"
            )
            current.room = row.room
    changes += lesson_changes
    db.flush()
    if changes:
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=cls.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Subjects changed:\n" + "\n".join(changes),
        )
    else:
        safe_commit(db)
    db.refresh(cls)
    return to_response(db, cls)


def _delete_blocker(db: Session, cls: SchClass) -> str | None:
    count = (
        db.query(func.count(SchEnrollment.id))
        .filter(SchEnrollment.class_id == cls.id)
        .scalar()
    )
    if count:
        return (
            f"{cls.name} ({cls.academic_year.name}) has {count} enrollment"
            f"{'s' if count != 1 else ''}, past or present, and can't be deleted."
        )
    return None


def delete_class(db: Session, class_id: UUID, *, company_id: UUID) -> None:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    reason = _delete_blocker(db, cls)
    if reason:
        raise conflict(reason)
    drop_class_events(db, company_id=company_id, class_id=cls.id)
    db.delete(cls)
    safe_commit(db)


def bulk_delete_classes(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(SchClass)
        .filter(SchClass.company_id == company_id, SchClass.id.in_(ids))
        .all()
    )
    failed: list[BulkDeleteFailure] = []
    deleted = 0
    for cls in rows:
        reason = _delete_blocker(db, cls)
        if reason:
            failed.append(BulkDeleteFailure(id=cls.id, label=cls.name, reason=reason))
            continue
        drop_class_events(db, company_id=company_id, class_id=cls.id)
        db.delete(cls)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


def one_class_per_level(
    db: Session, academic_year_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> PresetPopulateResult:
    """A class named after each active grade level that has none in the year
    yet (the set-up wizard's "Classes" step, Phase 15c). A level that already
    has a class is skipped, so running it twice adds nothing."""
    year = get_or_422(
        db,
        SchAcademicYear,
        academic_year_id,
        company_id=company_id,
        label="Academic year",
        field="academic_year_id",
    )
    levels = (
        db.query(SchGradeLevel)
        .filter(
            SchGradeLevel.company_id == company_id, SchGradeLevel.is_active.is_(True)
        )
        .order_by(SchGradeLevel.sequence, SchGradeLevel.name)
        .all()
    )
    taken = {
        level_id
        for (level_id,) in db.query(SchClass.grade_level_id).filter(
            SchClass.company_id == company_id, SchClass.academic_year_id == year.id
        )
    }
    created: list[str] = []
    skipped: list[PresetSkipped] = []
    for level in levels:
        if level.id in taken:
            skipped.append(
                PresetSkipped(label=level.name, reason="Already has a class.")
            )
            continue
        try:
            create_class(
                db,
                ClassCreate(
                    name=level.name, academic_year_id=year.id, grade_level_id=level.id
                ),
                company_id=company_id,
                actor_id=actor_id,
            )
            created.append(level.name)
        except HTTPException as exc:
            db.rollback()
            detail = exc.detail
            reason = detail.get("message") if isinstance(detail, dict) else str(detail)
            skipped.append(PresetSkipped(label=level.name, reason=reason))
    return PresetPopulateResult(created=created, skipped=skipped)
