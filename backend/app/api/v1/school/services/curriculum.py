"""Grade levels, subjects and programmes: the school's configuration lists.

Names are unique ignoring case and spacing (CB-13), codes are unique per
school (CB-14), and a row in use is refused on delete with what uses it
(CB-28). Each has ``is_active`` so a retired subject leaves the pickers but
keeps its history.
"""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.search import ilike_any
from core.validators import field_error, name_taken

from ..models import (
    SchClass,
    SchClassSubject,
    SchGradeLevel,
    SchProgramme,
    SchSubject,
)
from ..schemas import (
    GradeLevelCreate,
    GradeLevelResponse,
    GradeLevelUpdate,
    ProgrammeCreate,
    ProgrammeResponse,
    ProgrammeUpdate,
    Ref,
    SubjectCreate,
    SubjectResponse,
    SubjectUpdate,
)
from .common import conflict, get_or_404


def _guard_unique(
    db: Session,
    model,
    column,
    value: str,
    *,
    company_id: UUID,
    exclude_id: UUID | None,
    field: str,
    message: str,
) -> None:
    if name_taken(
        db,
        column,
        value,
        scope=(model.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=model.id,
    ):
        raise field_error(field, message, 409)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ── Grade levels ──────────────────────────────────────────────────────────────


def _grade_counts(db: Session, company_id: UUID) -> dict[UUID, int]:
    return dict(
        db.query(SchClass.grade_level_id, func.count(SchClass.id))
        .filter(SchClass.company_id == company_id)
        .group_by(SchClass.grade_level_id)
        .all()
    )


def _grade_response(level: SchGradeLevel, counts: dict) -> GradeLevelResponse:
    return GradeLevelResponse(
        id=level.id,
        name=level.name,
        sequence=level.sequence,
        is_active=level.is_active,
        class_count=counts.get(level.id, 0),
    )


def list_grade_levels(
    db: Session, *, company_id: UUID, include_inactive: bool = True
) -> list[GradeLevelResponse]:
    q = db.query(SchGradeLevel).filter(SchGradeLevel.company_id == company_id)
    if not include_inactive:
        q = q.filter(SchGradeLevel.is_active.is_(True))
    levels = q.order_by(SchGradeLevel.sequence, func.lower(SchGradeLevel.name)).all()
    counts = _grade_counts(db, company_id)
    return [_grade_response(lv, counts) for lv in levels]


def create_grade_level(
    db: Session, data: GradeLevelCreate, *, company_id: UUID
) -> GradeLevelResponse:
    _guard_unique(
        db,
        SchGradeLevel,
        SchGradeLevel.name,
        data.name,
        company_id=company_id,
        exclude_id=None,
        field="name",
        message=f"A grade level named '{data.name}' already exists.",
    )
    if data.is_active:
        _guard_sequence(db, data.sequence, company_id=company_id, exclude_id=None)
    level = SchGradeLevel(company_id=company_id, **data.model_dump())
    db.add(level)
    safe_commit(db)
    db.refresh(level)
    return _grade_response(level, {})


def update_grade_level(
    db: Session, level_id: UUID, data: GradeLevelUpdate, *, company_id: UUID
) -> GradeLevelResponse:
    level = get_or_404(
        db, SchGradeLevel, level_id, company_id=company_id, label="Grade level"
    )
    fields = data.model_dump(exclude_unset=True)
    for required in ("name", "sequence", "is_active"):
        if required in fields and fields[required] is None:
            raise field_error(
                required, f"{required.replace('_', ' ').capitalize()} is required."
            )
    if "name" in fields:
        _guard_unique(
            db,
            SchGradeLevel,
            SchGradeLevel.name,
            fields["name"],
            company_id=company_id,
            exclude_id=level.id,
            field="name",
            message=f"A grade level named '{fields['name']}' already exists.",
        )
    sequence = fields.get("sequence", level.sequence)
    active = fields.get("is_active", level.is_active)
    if active and (sequence != level.sequence or not level.is_active):
        _guard_sequence(db, sequence, company_id=company_id, exclude_id=level.id)
    for key, value in fields.items():
        setattr(level, key, value)
    safe_commit(db)
    db.refresh(level)
    return _grade_response(level, _grade_counts(db, company_id))


def _guard_sequence(
    db: Session, sequence: int, *, company_id: UUID, exclude_id: UUID | None
) -> None:
    """Two active levels with one order number make promotion skip one of
    them (the next level up is the next active one by order)."""
    query = db.query(SchGradeLevel.name).filter(
        SchGradeLevel.company_id == company_id,
        SchGradeLevel.is_active.is_(True),
        SchGradeLevel.sequence == sequence,
    )
    if exclude_id is not None:
        query = query.filter(SchGradeLevel.id != exclude_id)
    holder = query.first()
    if holder is not None:
        raise field_error(
            "sequence",
            f"Order {sequence} is already used by {holder.name}: "
            "each active level needs its own.",
        )


def delete_grade_level(db: Session, level_id: UUID, *, company_id: UUID) -> None:
    level = get_or_404(
        db, SchGradeLevel, level_id, company_id=company_id, label="Grade level"
    )
    used = (
        db.query(func.count(SchClass.id))
        .filter(SchClass.grade_level_id == level.id)
        .scalar()
    )
    if used:
        raise conflict(
            f"{level.name} is used by {_plural(used, 'class', 'classes')} and can't be "
            "deleted. Mark it inactive instead."
        )
    db.delete(level)
    safe_commit(db)


def next_grade_level(db: Session, level: SchGradeLevel) -> SchGradeLevel | None:
    """The next active grade level up, by sequence, or None at the top."""
    return (
        db.query(SchGradeLevel)
        .filter(
            SchGradeLevel.company_id == level.company_id,
            SchGradeLevel.is_active.is_(True),
            SchGradeLevel.sequence > level.sequence,
        )
        .order_by(SchGradeLevel.sequence, SchGradeLevel.name)
        .first()
    )


# ── Subjects ──────────────────────────────────────────────────────────────────

SUBJECT_SORT = {
    "code": func.lower(SchSubject.code),
    "name": func.lower(SchSubject.name),
    "is_core": SchSubject.is_core,
    "is_active": SchSubject.is_active,
}


def _subject_class_counts(db: Session, company_id: UUID) -> dict[UUID, int]:
    return dict(
        db.query(SchClassSubject.subject_id, func.count(SchClassSubject.id))
        .filter(SchClassSubject.company_id == company_id)
        .group_by(SchClassSubject.subject_id)
        .all()
    )


def subject_response(subject: SchSubject, counts: dict) -> SubjectResponse:
    return SubjectResponse(
        id=subject.id,
        name=subject.name,
        code=subject.code,
        description=subject.description,
        is_core=subject.is_core,
        is_active=subject.is_active,
        programmes=[Ref(id=p.id, name=p.name) for p in subject.programmes],
        class_count=counts.get(subject.id, 0),
    )


def subjects_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    is_active: bool | None = None,
    is_core: bool | None = None,
    programme_id: UUID | None = None,
    sort: str | None = None,
):
    from core.sorting import apply_sort

    query = db.query(SchSubject).filter(SchSubject.company_id == company_id)
    cond = ilike_any(q, SchSubject.name, SchSubject.code, SchSubject.description)
    if cond is not None:
        query = query.filter(cond)
    if is_active is not None:
        query = query.filter(SchSubject.is_active.is_(is_active))
    if is_core is not None:
        query = query.filter(SchSubject.is_core.is_(is_core))
    if programme_id is not None:
        query = query.filter(SchSubject.programmes.any(SchProgramme.id == programme_id))
    return apply_sort(
        query,
        sort,
        SUBJECT_SORT,
        default=func.lower(SchSubject.name),
        tiebreak=SchSubject.id,
    )


def decorate_subjects(db: Session, company_id: UUID, rows: list[SchSubject]):
    counts = _subject_class_counts(db, company_id)
    return [subject_response(s, counts) for s in rows]


def get_subject(db: Session, subject_id: UUID, *, company_id: UUID) -> SubjectResponse:
    subject = get_or_404(
        db, SchSubject, subject_id, company_id=company_id, label="Subject"
    )
    return subject_response(subject, _subject_class_counts(db, company_id))


def _guard_subject(db, company_id, *, name=None, code=None, exclude_id=None) -> None:
    if name is not None:
        _guard_unique(
            db,
            SchSubject,
            SchSubject.name,
            name,
            company_id=company_id,
            exclude_id=exclude_id,
            field="name",
            message=f"A subject named '{name}' already exists.",
        )
    if code is not None:
        _guard_unique(
            db,
            SchSubject,
            SchSubject.code,
            code,
            company_id=company_id,
            exclude_id=exclude_id,
            field="code",
            message=f"Code {code} is already used by another subject.",
        )


def create_subject(
    db: Session, data: SubjectCreate, *, company_id: UUID
) -> SubjectResponse:
    _guard_subject(db, company_id, name=data.name, code=data.code)
    subject = SchSubject(company_id=company_id, **data.model_dump())
    db.add(subject)
    safe_commit(db)
    db.refresh(subject)
    return subject_response(subject, {})


def update_subject(
    db: Session, subject_id: UUID, data: SubjectUpdate, *, company_id: UUID
) -> SubjectResponse:
    subject = get_or_404(
        db, SchSubject, subject_id, company_id=company_id, label="Subject"
    )
    fields = data.model_dump(exclude_unset=True)
    for required in ("name", "code", "is_core", "is_active"):
        if required in fields and fields[required] is None:
            raise field_error(
                required, f"{required.replace('_', ' ').capitalize()} is required."
            )
    _guard_subject(
        db,
        company_id,
        name=fields.get("name"),
        code=fields.get("code"),
        exclude_id=subject.id,
    )
    for key, value in fields.items():
        setattr(subject, key, value)
    safe_commit(db)
    db.refresh(subject)
    return get_subject(db, subject.id, company_id=company_id)


def _subject_in_use(db: Session, subject: SchSubject) -> str | None:
    used = (
        db.query(func.count(SchClassSubject.id))
        .filter(SchClassSubject.subject_id == subject.id)
        .scalar()
    )
    if used:
        return (
            f"{subject.name} is taught in {_plural(used, 'class', 'classes')} and can't be "
            "deleted. Mark it inactive instead."
        )
    return None


def delete_subject(db: Session, subject_id: UUID, *, company_id: UUID) -> None:
    subject = get_or_404(
        db, SchSubject, subject_id, company_id=company_id, label="Subject"
    )
    reason = _subject_in_use(db, subject)
    if reason:
        raise conflict(reason)
    db.delete(subject)
    safe_commit(db)


def bulk_delete_subjects(db: Session, ids: list[UUID], *, company_id: UUID):
    from ..schemas import BulkDeleteFailure, BulkDeleteResult

    rows = (
        db.query(SchSubject)
        .filter(SchSubject.company_id == company_id, SchSubject.id.in_(ids))
        .all()
    )
    failed: list[BulkDeleteFailure] = []
    deleted = 0
    for subject in rows:
        reason = _subject_in_use(db, subject)
        if reason:
            failed.append(
                BulkDeleteFailure(id=subject.id, label=subject.name, reason=reason)
            )
            continue
        db.delete(subject)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Programmes ────────────────────────────────────────────────────────────────


def _programme_class_counts(db: Session, company_id: UUID) -> dict[UUID, int]:
    return dict(
        db.query(SchClass.programme_id, func.count(SchClass.id))
        .filter(SchClass.company_id == company_id, SchClass.programme_id.isnot(None))
        .group_by(SchClass.programme_id)
        .all()
    )


def _programme_response(p: SchProgramme, counts: dict) -> ProgrammeResponse:
    return ProgrammeResponse(
        id=p.id,
        name=p.name,
        code=p.code,
        department=p.department,
        description=p.description,
        is_active=p.is_active,
        subjects=[Ref(id=s.id, name=s.name) for s in p.subjects],
        class_count=counts.get(p.id, 0),
    )


def list_programmes(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[ProgrammeResponse]:
    query = db.query(SchProgramme).filter(SchProgramme.company_id == company_id)
    cond = ilike_any(q, SchProgramme.name, SchProgramme.code, SchProgramme.department)
    if cond is not None:
        query = query.filter(cond)
    rows = query.order_by(func.lower(SchProgramme.name), SchProgramme.id).all()
    counts = _programme_class_counts(db, company_id)
    return [_programme_response(p, counts) for p in rows]


def get_programme(
    db: Session, programme_id: UUID, *, company_id: UUID
) -> ProgrammeResponse:
    p = get_or_404(
        db, SchProgramme, programme_id, company_id=company_id, label="Programme"
    )
    return _programme_response(p, _programme_class_counts(db, company_id))


def _subjects_or_422(
    db: Session, company_id: UUID, ids: list[UUID]
) -> list[SchSubject]:
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return []
    rows = (
        db.query(SchSubject)
        .filter(SchSubject.company_id == company_id, SchSubject.id.in_(wanted))
        .all()
    )
    if len(rows) != len(wanted):
        raise field_error("subject_ids", "One or more subjects were not found.")
    return rows


def _guard_programme(db, company_id, *, name=None, code=None, exclude_id=None) -> None:
    if name is not None:
        _guard_unique(
            db,
            SchProgramme,
            SchProgramme.name,
            name,
            company_id=company_id,
            exclude_id=exclude_id,
            field="name",
            message=f"A programme named '{name}' already exists.",
        )
    if code is not None:
        _guard_unique(
            db,
            SchProgramme,
            SchProgramme.code,
            code,
            company_id=company_id,
            exclude_id=exclude_id,
            field="code",
            message=f"Code {code} is already used by another programme.",
        )


def create_programme(
    db: Session, data: ProgrammeCreate, *, company_id: UUID
) -> ProgrammeResponse:
    _guard_programme(db, company_id, name=data.name, code=data.code)
    values = data.model_dump(exclude={"subject_ids"})
    programme = SchProgramme(company_id=company_id, **values)
    programme.subjects = _subjects_or_422(db, company_id, data.subject_ids)
    db.add(programme)
    safe_commit(db)
    db.refresh(programme)
    return _programme_response(programme, {})


def update_programme(
    db: Session, programme_id: UUID, data: ProgrammeUpdate, *, company_id: UUID
) -> ProgrammeResponse:
    programme = get_or_404(
        db, SchProgramme, programme_id, company_id=company_id, label="Programme"
    )
    fields = data.model_dump(exclude_unset=True)
    subject_ids = fields.pop("subject_ids", None)
    for required in ("name", "code", "is_active"):
        if required in fields and fields[required] is None:
            raise field_error(
                required, f"{required.replace('_', ' ').capitalize()} is required."
            )
    _guard_programme(
        db,
        company_id,
        name=fields.get("name"),
        code=fields.get("code"),
        exclude_id=programme.id,
    )
    for key, value in fields.items():
        setattr(programme, key, value)
    if subject_ids is not None:
        programme.subjects = _subjects_or_422(db, company_id, subject_ids)
    safe_commit(db)
    db.refresh(programme)
    return get_programme(db, programme.id, company_id=company_id)


def delete_programme(db: Session, programme_id: UUID, *, company_id: UUID) -> None:
    programme = get_or_404(
        db, SchProgramme, programme_id, company_id=company_id, label="Programme"
    )
    used = (
        db.query(func.count(SchClass.id))
        .filter(SchClass.programme_id == programme.id)
        .scalar()
    )
    if used:
        raise conflict(
            f"{programme.name} is used by {_plural(used, 'class', 'classes')} and can't be "
            "deleted. Mark it inactive instead."
        )
    db.delete(programme)
    safe_commit(db)
