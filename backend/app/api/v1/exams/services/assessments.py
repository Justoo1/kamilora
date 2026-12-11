"""Assessments: the list, the form, deletes, and the class subjects a
caller may set assessments for."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.v1.school.models import (
    SchAcademicYear,
    SchClass,
    SchClassSubject,
    SchSubject,
    SchTerm,
)
from api.v1.school.services.common import current_year, get_or_422
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_taken, normalize_name

from ..models import ExmAssessment, ExmAssessmentType, ExmScore, ScoreStatus
from ..schemas import (
    AssessmentIn,
    AssessmentOut,
    AssessmentPatch,
    BulkDeleteFailure,
    BulkDeleteResult,
    ClassSubjectOption,
    Ref,
)
from .common import (
    Caller,
    check_term_of_class,
    class_roster,
    elective_takers,
    ensure_unlocked,
    fmt_day,
    fmt_mark,
    get_or_404,
    get_settings_row,
    is_elective,
    lock_message,
    locked_pairs,
    post_note,
    published_set,
    ref,
    require_score,
    subject_roster_ids,
)

RES_MODEL = ExmAssessment.__chatter_model__
CLASS_MODEL = SchClass.__chatter_model__


def get_assessment(
    db: Session, assessment_id: UUID, *, company_id: UUID
) -> ExmAssessment:
    return get_or_404(
        db, ExmAssessment, assessment_id, company_id=company_id, label="Assessment"
    )


# ── Decorating rows ───────────────────────────────────────────────────────────


def _roster_ids(
    db: Session, rows: list[ExmAssessment]
) -> dict[tuple[UUID, UUID], list[UUID]]:
    """(class subject, term) → the students who should have a score."""
    out: dict[tuple[UUID, UUID], list[UUID]] = {}
    groups: dict[tuple[UUID, UUID], list[ExmAssessment]] = {}
    for a in rows:
        groups.setdefault((a.class_id, a.term_id), []).append(a)
    for (class_id, _), items in groups.items():
        roster = class_roster(db, class_id, items[0].term)
        css = {a.class_subject_id: a.class_subject for a in items}
        takers = elective_takers(
            db, [cid for cid, cs in css.items() if is_elective(cs)]
        )
        for cid, cs in css.items():
            out[(cid, items[0].term_id)] = subject_roster_ids(cs, roster, takers)
    return out


def decorate(
    db: Session, rows: list[ExmAssessment], caller: Caller
) -> list[AssessmentOut]:
    if not rows:
        return []
    rosters = _roster_ids(db, rows)
    entered: dict[UUID, set[UUID]] = {a.id: set() for a in rows}
    for aid, sid in db.query(ExmScore.assessment_id, ExmScore.student_id).filter(
        ExmScore.assessment_id.in_([a.id for a in rows])
    ):
        entered[aid].add(sid)
    locked = locked_pairs(db, rows[0].company_id)
    out = []
    for a in rows:
        roster = set(rosters.get((a.class_subject_id, a.term_id), []))
        is_locked = (a.class_id, a.term_id) in locked
        cs = a.class_subject
        out.append(
            AssessmentOut(
                id=a.id,
                name=a.name,
                school_class=Ref(id=a.school_class.id, name=a.school_class.name),
                class_subject_id=a.class_subject_id,
                subject=Ref(id=cs.subject.id, name=cs.subject.name),
                term=Ref(id=a.term.id, name=a.term.name),
                academic_year=Ref(
                    id=a.term.academic_year.id, name=a.term.academic_year.name
                ),
                type=Ref(id=a.type.id, name=a.type.name),
                component=a.type.component,
                date=a.date,
                max_marks=float(a.max_marks),
                description=a.description,
                teacher=ref(cs.teacher),
                scores_entered=len(entered[a.id] & roster),
                scores_expected=len(roster),
                locked=is_locked,
                can_edit=(not is_locked)
                and caller.has("update")
                and caller.can_score(cs),
                created_at=a.created_at,
                updated_at=a.updated_at,
            )
        )
    return out


def assessment_out(db: Session, row: ExmAssessment, caller: Caller) -> AssessmentOut:
    return decorate(db, [row], caller)[0]


# ── The list ──────────────────────────────────────────────────────────────────


def assessments_query(
    db: Session,
    *,
    company_id: UUID,
    caller: Caller,
    q: str | None = None,
    class_id: UUID | None = None,
    class_subject_id: UUID | None = None,
    subject_id: UUID | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    type_id: UUID | None = None,
    mine: bool = False,
    sort: str | None = None,
):
    entered = (
        select(func.count(ExmScore.id))
        .where(ExmScore.assessment_id == ExmAssessment.id)
        .correlate(ExmAssessment)
        .scalar_subquery()
    )
    query = (
        db.query(ExmAssessment)
        .join(SchClass, SchClass.id == ExmAssessment.class_id)
        .join(SchClassSubject, SchClassSubject.id == ExmAssessment.class_subject_id)
        .join(SchSubject, SchSubject.id == SchClassSubject.subject_id)
        .join(SchTerm, SchTerm.id == ExmAssessment.term_id)
        .join(ExmAssessmentType, ExmAssessmentType.id == ExmAssessment.type_id)
        .filter(ExmAssessment.company_id == company_id)
    )
    cond = ilike_any(q, ExmAssessment.name, SchClass.name, SchSubject.name)
    if cond is not None:
        query = query.filter(cond)
    if class_id is not None:
        query = query.filter(ExmAssessment.class_id == class_id)
    if class_subject_id is not None:
        query = query.filter(ExmAssessment.class_subject_id == class_subject_id)
    if subject_id is not None:
        query = query.filter(SchClassSubject.subject_id == subject_id)
    if term_id is not None:
        query = query.filter(ExmAssessment.term_id == term_id)
    if academic_year_id is not None:
        query = query.filter(SchTerm.academic_year_id == academic_year_id)
    if type_id is not None:
        query = query.filter(ExmAssessment.type_id == type_id)
    if mine:
        query = query.filter(
            SchClassSubject.teacher_id.in_(list(caller.teacher_ids) or [None])
        )
    columns = {
        "name": func.lower(ExmAssessment.name),
        "date": ExmAssessment.date,
        "class": func.lower(SchClass.name),
        "subject": func.lower(SchSubject.name),
        "type": func.lower(ExmAssessmentType.name),
        "max_marks": ExmAssessment.max_marks,
        "term": SchTerm.start_date,
        "entered": entered,
    }
    return apply_sort(
        query,
        sort or "-date",
        columns,
        default=[
            ExmAssessment.date.desc().nulls_last(),
            func.lower(ExmAssessment.name),
        ],
        tiebreak=ExmAssessment.id,
    )


# ── The form ──────────────────────────────────────────────────────────────────


def _check_date(term: SchTerm, value: date | None) -> None:
    if value is None:
        return
    if not (term.start_date <= value <= term.end_date):
        raise field_error(
            "date",
            f"Date must be within {term.name} ({fmt_day(term.start_date)} – "
            f"{fmt_day(term.end_date)}).",
        )


def _check_name(
    db: Session, name: str, cs: SchClassSubject, term: SchTerm, exclude_id=None
) -> None:
    if name_taken(
        db,
        ExmAssessment.name,
        name,
        scope=(
            ExmAssessment.class_subject_id == cs.id,
            ExmAssessment.term_id == term.id,
        ),
        exclude_id=exclude_id,
        id_column=ExmAssessment.id,
    ):
        raise field_error(
            "name",
            f"An assessment named '{name}' already exists for {cs.subject.name} "
            f"in {term.name}.",
        )


def _active_type(
    db: Session, type_id: UUID, *, company_id: UUID, current: UUID | None = None
) -> ExmAssessmentType:
    row = get_or_422(
        db,
        ExmAssessmentType,
        type_id,
        company_id=company_id,
        label="Assessment type",
        field="type_id",
    )
    if not row.is_active and row.id != current:
        raise field_error("type_id", f"{row.name} is inactive.")
    return row


def create_assessment(
    db: Session, data: AssessmentIn, *, company_id: UUID, caller: Caller
) -> AssessmentOut:
    get_settings_row(db, company_id)
    cs = get_or_422(
        db,
        SchClassSubject,
        data.class_subject_id,
        company_id=company_id,
        label="Class subject",
        field="class_subject_id",
    )
    term = get_or_422(
        db, SchTerm, data.term_id, company_id=company_id, label="Term", field="term_id"
    )
    check_term_of_class(term, cs.school_class)
    kind = _active_type(db, data.type_id, company_id=company_id)
    require_score(caller, cs)
    ensure_unlocked(db, cs.school_class, term.id)
    name = normalize_name(data.name)
    _check_name(db, name, cs, term)
    _check_date(term, data.date)
    row = ExmAssessment(
        company_id=company_id,
        class_id=cs.class_id,
        class_subject_id=cs.id,
        term_id=term.id,
        type_id=kind.id,
        name=name,
        date=data.date,
        max_marks=data.max_marks,
        description=data.description,
    )
    db.add(row)
    safe_flush(db)
    when = f" on {fmt_day(data.date)}" if data.date else ""
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=row.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=(
            f"Assessment created: {kind.name}, out of {fmt_mark(data.max_marks)}"
            f"{when}, for {cs.subject.name} in {cs.school_class.name}, {term.name}."
        ),
    )
    db.refresh(row)
    return assessment_out(db, row, caller)


def _highest_score(db: Session, assessment_id: UUID):
    return (
        db.query(ExmScore)
        .filter(
            ExmScore.assessment_id == assessment_id,
            ExmScore.status == ScoreStatus.scored,
        )
        .order_by(ExmScore.score.desc())
        .first()
    )


def update_assessment(
    db: Session,
    assessment_id: UUID,
    data: AssessmentPatch,
    *,
    company_id: UUID,
    caller: Caller,
) -> AssessmentOut:
    row = get_assessment(db, assessment_id, company_id=company_id)
    require_score(caller, row.class_subject)
    ensure_unlocked(db, row.school_class, row.term_id)
    patch = data.model_dump(exclude_unset=True)
    for key, label in (("name", "Name"), ("type_id", "Type"), ("max_marks", "Out of")):
        if key in patch and patch[key] is None:
            raise field_error(key, f"{label} is required.")
    if "type_id" in patch:
        row.type_id = _active_type(
            db, patch["type_id"], company_id=company_id, current=row.type_id
        ).id
    if "name" in patch:
        name = normalize_name(patch["name"])
        _check_name(db, name, row.class_subject, row.term, exclude_id=row.id)
        row.name = name
    if "date" in patch:
        _check_date(row.term, patch["date"])
        row.date = patch["date"]
    if "max_marks" in patch:
        top = _highest_score(db, row.id)
        if top is not None and Decimal(top.score) > patch["max_marks"]:
            from api.v1.school.models import SchStudent

            student = db.get(SchStudent, top.student_id)
            raise field_error(
                "max_marks",
                f"Out of can't be below a score already entered "
                f"({fmt_mark(top.score)} for {student.full_name if student else 'a student'}).",
            )
        row.max_marks = patch["max_marks"]
    if "description" in patch:
        row.description = patch["description"]
    safe_commit(db)
    db.refresh(row)
    return assessment_out(db, row, caller)


# ── Deletes ───────────────────────────────────────────────────────────────────


def _delete(db: Session, row: ExmAssessment, *, actor_id: UUID | None) -> None:
    n = (
        db.query(func.count(ExmScore.id))
        .filter(ExmScore.assessment_id == row.id)
        .scalar()
    )
    label = f"{row.class_subject.subject.name} · {row.name} ({row.term.name})"
    class_id, company_id = row.class_id, row.company_id
    db.delete(row)
    safe_flush(db)
    post_note(
        db,
        res_model=CLASS_MODEL,
        res_id=class_id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Assessment deleted: {label}, with {n} score{'s' if n != 1 else ''}.",
    )


def delete_assessment(
    db: Session, assessment_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    row = get_assessment(db, assessment_id, company_id=company_id)
    ensure_unlocked(db, row.school_class, row.term_id)
    _delete(db, row, actor_id=actor_id)


def bulk_delete_assessments(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id: UUID | None
) -> BulkDeleteResult:
    rows = (
        db.query(ExmAssessment)
        .filter(ExmAssessment.company_id == company_id, ExmAssessment.id.in_(ids))
        .order_by(ExmAssessment.created_at, ExmAssessment.id)
        .all()
    )
    failed: list[BulkDeleteFailure] = []
    deleted = 0
    for row in rows:
        if published_set(db, row.class_id, row.term_id) is not None:
            failed.append(
                BulkDeleteFailure(
                    id=row.id, label=row.title, reason=lock_message(row.school_class)
                )
            )
            continue
        _delete(db, row, actor_id=actor_id)
        deleted += 1
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Class subjects (pickers) ──────────────────────────────────────────────────


def class_subject_options(
    db: Session,
    *,
    company_id: UUID,
    caller: Caller,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    class_id: UUID | None = None,
    mine: bool = False,
) -> list[ClassSubjectOption]:
    if academic_year_id is None and term_id is not None:
        term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
        academic_year_id = term.academic_year_id
    if academic_year_id is None and class_id is None:
        year = current_year(db, company_id)
        if year is None:
            return []
        academic_year_id = year.id
    query = (
        db.query(SchClassSubject)
        .join(SchClass, SchClass.id == SchClassSubject.class_id)
        .join(SchSubject, SchSubject.id == SchClassSubject.subject_id)
        .join(SchAcademicYear, SchAcademicYear.id == SchClass.academic_year_id)
        .filter(SchClassSubject.company_id == company_id)
    )
    if academic_year_id is not None:
        query = query.filter(SchClass.academic_year_id == academic_year_id)
    if class_id is not None:
        query = query.filter(SchClassSubject.class_id == class_id)
    if mine:
        query = query.filter(
            SchClassSubject.teacher_id.in_(list(caller.teacher_ids) or [None])
        )
    rows = query.order_by(func.lower(SchClass.name), func.lower(SchSubject.name)).all()
    return [
        ClassSubjectOption(
            id=cs.id,
            name=f"{cs.school_class.name} · {cs.subject.name}",
            school_class=Ref(id=cs.school_class.id, name=cs.school_class.name),
            subject=Ref(id=cs.subject.id, name=cs.subject.name),
            academic_year=Ref(
                id=cs.school_class.academic_year.id,
                name=cs.school_class.academic_year.name,
            ),
            teacher=ref(cs.teacher),
            is_elective=is_elective(cs),
            can_score=caller.can_score(cs),
        )
        for cs in rows
    ]
