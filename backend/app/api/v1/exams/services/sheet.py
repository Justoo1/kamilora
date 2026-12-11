"""The score sheet: one class subject for one term, its students against
its assessments, and saving the cells that changed.

Who is on the sheet is the subject's roster for the term (the class's
students; for an elective, the ones who take it), plus anyone who already
has a score here but has since left the subject: shown, read-only, and left
out of the results. Every change is noted on the assessment's audit trail,
one note per assessment per save, student by student.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.school.models import SchClassSubject, SchStudent, SchTerm
from core.db import safe_commit, safe_flush

from ..models import ExmAssessment, ExmScore, ScoreStatus
from ..schemas import (
    Ref,
    ScoreCell,
    ScoreIn,
    Sheet,
    SheetColumn,
    SheetSave,
    SheetStudent,
)
from .common import (
    ONLY_OWN_SUBJECTS,
    Caller,
    check_term_of_class,
    fmt_mark,
    get_or_404,
    is_elective,
    lock_message,
    post_note,
    published_set,
    ref,
    require_score,
    student_order,
)
from .results import compute_class, subject_result

RES_MODEL = ExmAssessment.__chatter_model__


def refuse(errors: dict[str, str]) -> HTTPException:
    """422 naming every problem at once, each under its field."""
    messages = list(dict.fromkeys(errors.values()))
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"message": " ".join(messages), "fields": errors},
    )


def load_class_subject(
    db: Session, cs_id: UUID, *, company_id: UUID
) -> SchClassSubject:
    return get_or_404(
        db, SchClassSubject, cs_id, company_id=company_id, label="Class subject"
    )


def load_term(db: Session, term_id: UUID, *, company_id: UUID) -> SchTerm:
    return get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")


def load_pair(
    db: Session, cs_id: UUID, term_id: UUID, *, company_id: UUID
) -> tuple[SchClassSubject, SchTerm]:
    cs = load_class_subject(db, cs_id, company_id=company_id)
    term = load_term(db, term_id, company_id=company_id)
    check_term_of_class(term, cs.school_class)
    return cs, term


def score_text(status_: ScoreStatus | None, score, remark: str | None = None) -> str:
    if status_ is None:
        text = "—"
    elif status_ == ScoreStatus.scored:
        text = fmt_mark(score)
    else:
        text = "Absent" if status_ == ScoreStatus.absent else "Exempt"
    return f"{text} ({remark})" if remark else text


def read_only_reason(
    db: Session, caller: Caller, cs: SchClassSubject, term_id: UUID
) -> str | None:
    if published_set(db, cs.class_id, term_id) is not None:
        return lock_message(cs.school_class)
    if not caller.has("update"):
        return "You can look at scores but not enter them."
    if not caller.can_score(cs):
        return ONLY_OWN_SUBJECTS
    return None


@dataclass
class SheetState:
    cs: SchClassSubject
    term: SchTerm
    assessments: list[ExmAssessment]
    roster: list[SchStudent]
    off_roster: list[SchStudent]
    scores: dict[UUID, dict[UUID, ExmScore]]


def load_state(db: Session, cs: SchClassSubject, term: SchTerm, *, company_id: UUID):
    results = compute_class(db, company_id, cs.school_class, term, only=[cs])
    on = set(results.takers[cs.id])
    roster = [s for s in results.roster if s.id in on]
    assessments = results.assessments[cs.id]
    ids = [a.id for a in assessments]
    scores: dict[UUID, dict[UUID, ExmScore]] = {}
    if ids:
        for score in db.query(ExmScore).filter(ExmScore.assessment_id.in_(ids)):
            scores.setdefault(score.student_id, {})[score.assessment_id] = score
    stranger_ids = [sid for sid in scores if sid not in on]
    off = (
        db.query(SchStudent)
        .filter(SchStudent.id.in_(stranger_ids))
        .order_by(*student_order())
        .all()
        if stranger_ids
        else []
    )
    return results, SheetState(cs, term, assessments, roster, off, scores)


def build_sheet(
    db: Session, cs: SchClassSubject, term: SchTerm, *, company_id: UUID, caller: Caller
) -> Sheet:
    results, state = load_state(db, cs, term, company_id=company_id)
    reason = read_only_reason(db, caller, cs, term.id)

    def cells(student_id: UUID) -> dict[UUID, ScoreCell]:
        return {
            aid: ScoreCell(
                status=s.status,
                score=float(s.score) if s.score is not None else None,
                remark=s.remark,
            )
            for aid, s in state.scores.get(student_id, {}).items()
        }

    students = [
        SheetStudent(
            id=s.id,
            student_number=s.student_number,
            full_name=s.full_name,
            scores=cells(s.id),
            result=results.results[s.id][cs.id].out(),
        )
        for s in state.roster
    ]
    for s in state.off_roster:
        res = subject_result(
            state.assessments,
            state.scores.get(s.id, {}),
            class_score_weight=results.class_score_weight,
            exam_weight=results.exam_weight,
            bands=results.bands,
        )
        students.append(
            SheetStudent(
                id=s.id,
                student_number=s.student_number,
                full_name=s.full_name,
                in_class=False,
                scores=cells(s.id),
                result=res.out(),
            )
        )
    cls = cs.school_class
    year = cls.academic_year
    return Sheet(
        class_subject_id=cs.id,
        school_class=Ref(id=cls.id, name=cls.name),
        subject=Ref(id=cs.subject.id, name=cs.subject.name),
        term=Ref(id=term.id, name=term.name),
        academic_year=Ref(id=year.id, name=year.name),
        teacher=ref(cs.teacher),
        is_elective=is_elective(cs),
        class_score_weight=results.class_score_weight,
        exam_weight=results.exam_weight,
        scale=ref(results.scale),
        assessments=[
            SheetColumn(
                id=a.id,
                name=a.name,
                type=Ref(id=a.type.id, name=a.type.name),
                component=a.type.component,
                max_marks=float(a.max_marks),
                date=a.date,
            )
            for a in state.assessments
        ],
        students=students,
        locked=published_set(db, cs.class_id, term.id) is not None,
        can_edit=reason is None,
        read_only_reason=reason,
    )


def get_sheet(
    db: Session, cs_id: UUID, term_id: UUID, *, company_id: UUID, caller: Caller
) -> Sheet:
    cs, term = load_pair(db, cs_id, term_id, company_id=company_id)
    return build_sheet(db, cs, term, company_id=company_id, caller=caller)


# ── Saving ────────────────────────────────────────────────────────────────────


def check_scores(
    db: Session,
    state: SheetState,
    items: list[ScoreIn],
    *,
    field_prefix: str = "scores",
) -> dict[str, str]:
    """Every problem with the changed cells at once, ``{field: message}``."""
    errors: dict[str, str] = {}
    by_id = {a.id: a for a in state.assessments}
    on = {s.id: s for s in state.roster}
    names = {s.id: s.full_name for s in [*state.roster, *state.off_roster]}
    strangers = [it.student_id for it in items if it.student_id not in names]
    if strangers:
        for s in db.query(SchStudent).filter(
            SchStudent.company_id == state.cs.company_id,
            SchStudent.id.in_(strangers),
        ):
            names[s.id] = s.full_name
    cs = state.cs
    seen: set[tuple[UUID, UUID]] = set()
    for i, item in enumerate(items):
        key = (item.assessment_id, item.student_id)
        if key in seen:
            errors[f"{field_prefix}.{i}"] = "This score is listed twice."
            continue
        seen.add(key)
        assessment = by_id.get(item.assessment_id)
        if assessment is None:
            errors[f"{field_prefix}.{i}.assessment_id"] = (
                "That assessment is not on this sheet."
            )
            continue
        if item.student_id not in on:
            name = names.get(item.student_id)
            errors[f"{field_prefix}.{i}.student_id"] = (
                f"{name} doesn't take {cs.subject.name} in {cs.school_class.name} "
                f"in {state.term.name}."
                if name
                else "Student not found."
            )
            continue
        if (
            item.status == ScoreStatus.scored
            and item.score is not None
            and item.score > Decimal(assessment.max_marks)
        ):
            errors[f"{field_prefix}.{i}.score"] = (
                f"{names[item.student_id]}, {assessment.name}: score can't be above "
                f"{fmt_mark(assessment.max_marks)}."
            )
    return errors


def apply_scores(
    db: Session,
    state: SheetState,
    items: list[ScoreIn],
    *,
    company_id: UUID,
    actor_id: UUID | None,
    heading: str = "Scores",
) -> int:
    """Write the cells (already checked) and note what changed on each
    assessment. Returns how many cells changed. Commits."""
    by_id = {a.id: a for a in state.assessments}
    names = {s.id: s.full_name for s in state.roster}
    changes: dict[UUID, list[str]] = {}
    for item in items:
        current = state.scores.get(item.student_id, {}).get(item.assessment_id)
        old = (
            (
                current.status,
                Decimal(current.score) if current.score is not None else None,
                current.remark,
            )
            if current is not None
            else (None, None, None)
        )
        new = (
            item.status,
            item.score if item.status == ScoreStatus.scored else None,
            item.remark if item.status is not None else None,
        )
        if old == new:
            continue
        name = names[item.student_id]
        if item.status is None:
            db.delete(current)
            state.scores[item.student_id].pop(item.assessment_id, None)
            text = f"{name} {score_text(*old)} → cleared"
        else:
            if current is None:
                current = ExmScore(
                    company_id=company_id,
                    assessment_id=item.assessment_id,
                    student_id=item.student_id,
                )
                db.add(current)
                state.scores.setdefault(item.student_id, {})[item.assessment_id] = (
                    current
                )
            current.status, current.score, current.remark = new
            text = f"{name} {score_text(*old)} → {score_text(*new)}"
        changes.setdefault(item.assessment_id, []).append(text)
    if not changes:
        safe_commit(db)
        return 0
    safe_flush(db)
    for aid, lines in changes.items():
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=aid,
            company_id=company_id,
            actor_id=actor_id,
            body=f"{heading} ({by_id[aid].name}):\n" + "\n".join(lines),
        )
    return sum(len(v) for v in changes.values())


def guard_edit(db: Session, caller: Caller, cs: SchClassSubject, term: SchTerm) -> None:
    from .common import ensure_unlocked

    require_score(caller, cs)
    ensure_unlocked(db, cs.school_class, term.id)


def save_sheet(
    db: Session,
    cs_id: UUID,
    term_id: UUID,
    data: SheetSave,
    *,
    company_id: UUID,
    caller: Caller,
) -> Sheet:
    cs, term = load_pair(db, cs_id, term_id, company_id=company_id)
    guard_edit(db, caller, cs, term)
    _, state = load_state(db, cs, term, company_id=company_id)
    errors = check_scores(db, state, data.scores)
    if errors:
        raise refuse(errors)
    apply_scores(db, state, data.scores, company_id=company_id, actor_id=caller.user_id)
    db.expire_all()
    cs, term = load_pair(db, cs_id, term_id, company_id=company_id)
    return build_sheet(db, cs, term, company_id=company_id, caller=caller)
