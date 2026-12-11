"""Results: a subject's class score, exam score, total and grade for each
student, positions in the class, and the term's totals, averages and
aggregate. Everything is computed from the scores on read; publishing a
class's reports freezes what this returns (``reports.publish``).

The rules (docs/PLATFORM_PLAN.md, Phase 4):

- In each part (class score, exam score) the counted assessments are those
  with a score: a mark, or Absent (0). Exempt and not-entered are left out
  of both the marks and the maximum. The part is (marks ÷ maximum) × its
  weight, rounded half up to 1 dp.
- When one part has nothing counted (or a weight of 0) and the other has,
  the other carries the full 100.
- The total is the sum of the two rounded parts; the grade is the band of
  the class's scale the total falls in.
- Positions are standard competition ranking (1, 2, 2, 4), within the
  class: per subject among the students who take it, overall by average.
- The average is the total of the subject totals over the subjects with a
  total, rounded half up to 2 dp.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.school.models import SchClass, SchClassSubject, SchStudent, SchTerm

from ..models import (
    Component,
    ExmAssessment,
    ExmGradeBand,
    ExmGradingScale,
    ExmScore,
    ScoreStatus,
)
from ..schemas import SubjectResult
from .common import (
    as_float,
    band_for,
    class_roster,
    elective_takers,
    get_settings_row,
    is_elective,
    q0,
    q1,
    q2,
    scale_for_class,
    subject_roster_ids,
)

HUNDRED = Decimal("100")


@dataclass
class Res:
    """One student's result in one subject (Decimals, rounded)."""

    class_score: Decimal | None = None
    exam_score: Decimal | None = None
    total: Decimal | None = None
    band: ExmGradeBand | None = None
    position: int | None = None
    missing: int = 0

    def out(self) -> SubjectResult:
        band = self.band
        return SubjectResult(
            class_score=as_float(self.class_score),
            exam_score=as_float(self.exam_score),
            total=as_float(self.total),
            grade=band.grade if band else None,
            interpretation=band.interpretation if band else None,
            points=as_float(Decimal(band.points))
            if band is not None and band.points is not None
            else None,
            position=self.position,
            missing=self.missing,
        )

    @property
    def points(self) -> Decimal | None:
        if self.band is None or self.band.points is None:
            return None
        return Decimal(self.band.points)


@dataclass
class Overall:
    total: Decimal | None = None
    average: Decimal | None = None
    position: int | None = None
    aggregate: int | None = None
    aggregate_note: str | None = None
    subjects_taken: int = 0
    subjects_passed: int = 0
    missing: int = 0


@dataclass
class ClassResults:
    cls: SchClass
    term: SchTerm
    class_score_weight: int
    exam_weight: int
    pass_mark: Decimal
    scale: ExmGradingScale | None
    #: Class subjects, by subject name.
    subjects: list[SchClassSubject]
    roster: list[SchStudent]
    #: class subject → the roster students who take it, in roster order.
    takers: dict[UUID, list[UUID]]
    assessments: dict[UUID, list[ExmAssessment]]
    #: student → class subject → result (only subjects the student takes).
    results: dict[UUID, dict[UUID, Res]] = field(default_factory=dict)
    overall: dict[UUID, Overall] = field(default_factory=dict)

    @property
    def bands(self) -> list[ExmGradeBand]:
        return list(self.scale.bands) if self.scale is not None else []

    @property
    def missing_scores(self) -> int:
        return sum(o.missing for o in self.overall.values())


# ── Pure maths ────────────────────────────────────────────────────────────────


def subject_result(
    assessments: Iterable[ExmAssessment],
    score_of: dict[UUID, ExmScore],
    *,
    class_score_weight: int,
    exam_weight: int,
    bands: list[ExmGradeBand],
) -> Res:
    """A student's result from their scores (``assessment id → score``)."""
    marks = {Component.class_score: Decimal(0), Component.exam: Decimal(0)}
    maximum = {Component.class_score: Decimal(0), Component.exam: Decimal(0)}
    counted = {Component.class_score: False, Component.exam: False}
    missing = 0
    for a in assessments:
        score = score_of.get(a.id)
        if score is None:
            missing += 1
            continue
        if score.status == ScoreStatus.exempt:
            continue
        component = a.type.component
        got = Decimal(score.score) if score.status == ScoreStatus.scored else Decimal(0)
        marks[component] += got
        maximum[component] += Decimal(a.max_marks)
        counted[component] = True

    def pct(component: Component) -> Decimal:
        return marks[component] / maximum[component]

    has_class = counted[Component.class_score] and class_score_weight > 0
    has_exam = counted[Component.exam] and exam_weight > 0
    res = Res(missing=missing)
    if has_class and has_exam:
        res.class_score = q1(pct(Component.class_score) * class_score_weight)
        res.exam_score = q1(pct(Component.exam) * exam_weight)
    elif has_class:
        res.class_score = q1(pct(Component.class_score) * HUNDRED)
    elif has_exam:
        res.exam_score = q1(pct(Component.exam) * HUNDRED)
    parts = [p for p in (res.class_score, res.exam_score) if p is not None]
    if parts:
        res.total = sum(parts, Decimal(0))
        res.band = band_for(bands, res.total)
    return res


def competition_rank(
    values: dict[Hashable, Decimal | None],
) -> dict[Hashable, int | None]:
    """Standard competition ranking, highest first: 100, 95, 95, 90 →
    1, 2, 2, 4. ``None`` values are not ranked."""
    ranked = sorted((v for v in values.values() if v is not None), reverse=True)
    out: dict[Hashable, int | None] = {}
    for key, value in values.items():
        if value is None:
            out[key] = None
            continue
        out[key] = 1 + sum(1 for v in ranked if v > value)
    return out


def aggregate(
    scale: ExmGradingScale | None,
    subjects: list[SchClassSubject],
    results: dict[UUID, Res],
) -> tuple[int | None, str | None]:
    """Ghana's aggregate: the points of the scale's aggregate subjects the
    class offers, plus the best (fewest points) ``aggregate_best_of`` of
    the student's other graded subjects. Lower is better."""
    if scale is None or not scale.show_aggregate:
        return None, None
    fixed_ids = {s.id for s in scale.aggregate_subjects}
    need = scale.aggregate_best_of or 0
    if not fixed_ids and need == 0:
        return None, "No aggregate subjects are set on the grading scale."
    total = Decimal(0)
    for cs in subjects:
        if cs.subject_id not in fixed_ids:
            continue
        res = results.get(cs.id)
        if res is None or res.points is None:
            return None, f"No result for {cs.subject.name}."
        total += res.points
    others = sorted(
        res.points
        for cs in subjects
        if cs.subject_id not in fixed_ids
        and (res := results.get(cs.id)) is not None
        and res.points is not None
    )
    if len(others) < need:
        short = need - len(others)
        return None, (f"Needs {short} more graded subject{'s' if short != 1 else ''}.")
    total += sum(others[:need], Decimal(0))
    return q0(total), None


# ── Loading ───────────────────────────────────────────────────────────────────


def term_assessments(
    db: Session, class_subject_ids: list[UUID], term_id: UUID
) -> dict[UUID, list[ExmAssessment]]:
    out: dict[UUID, list[ExmAssessment]] = {cid: [] for cid in class_subject_ids}
    if not class_subject_ids:
        return out
    rows = (
        db.query(ExmAssessment)
        .filter(
            ExmAssessment.class_subject_id.in_(class_subject_ids),
            ExmAssessment.term_id == term_id,
        )
        .all()
    )
    # By date (undated last), then class-score parts before the exam, then
    # type order and name, so the sheet reads in the order work was set.
    rows.sort(
        key=lambda a: (
            a.date is None,
            a.date,
            a.type.component != Component.class_score,
            a.type.sequence,
            a.name.lower(),
            str(a.id),
        )
    )
    for a in rows:
        out[a.class_subject_id].append(a)
    return out


def scores_by_student(
    db: Session, assessment_ids: list[UUID]
) -> dict[UUID, dict[UUID, ExmScore]]:
    """student → assessment → score."""
    out: dict[UUID, dict[UUID, ExmScore]] = {}
    if not assessment_ids:
        return out
    for score in db.query(ExmScore).filter(ExmScore.assessment_id.in_(assessment_ids)):
        out.setdefault(score.student_id, {})[score.assessment_id] = score
    return out


def sorted_subjects(cls: SchClass) -> list[SchClassSubject]:
    return sorted(
        cls.subjects, key=lambda cs: (cs.subject.name.lower(), cs.subject.code)
    )


# ── A class for a term ────────────────────────────────────────────────────────


def compute_class(
    db: Session,
    company_id: UUID,
    cls: SchClass,
    term: SchTerm,
    *,
    only: list[SchClassSubject] | None = None,
) -> ClassResults:
    settings = get_settings_row(db, company_id)
    scale = scale_for_class(db, company_id, cls)
    subjects = only if only is not None else sorted_subjects(cls)
    roster = class_roster(db, cls.id, term)
    elective_ids = [cs.id for cs in subjects if is_elective(cs)]
    chosen = elective_takers(db, elective_ids)
    takers = {cs.id: subject_roster_ids(cs, roster, chosen) for cs in subjects}
    assessments = term_assessments(db, [cs.id for cs in subjects], term.id)
    all_ids = [a.id for rows in assessments.values() for a in rows]
    scores = scores_by_student(db, all_ids)
    bands = list(scale.bands) if scale is not None else []

    out = ClassResults(
        cls=cls,
        term=term,
        class_score_weight=settings.class_score_weight,
        exam_weight=settings.exam_weight,
        pass_mark=Decimal(settings.pass_mark),
        scale=scale,
        subjects=subjects,
        roster=roster,
        takers=takers,
        assessments=assessments,
    )
    for student in roster:
        out.results[student.id] = {}
    for cs in subjects:
        per_student: dict[UUID, Decimal | None] = {}
        for sid in takers[cs.id]:
            res = subject_result(
                assessments[cs.id],
                scores.get(sid, {}),
                class_score_weight=settings.class_score_weight,
                exam_weight=settings.exam_weight,
                bands=bands,
            )
            out.results[sid][cs.id] = res
            per_student[sid] = res.total
        for sid, position in competition_rank(per_student).items():
            out.results[sid][cs.id].position = position

    averages: dict[UUID, Decimal | None] = {}
    for student in roster:
        per = out.results[student.id]
        totals = [r.total for r in per.values() if r.total is not None]
        overall = Overall(
            subjects_taken=len(per),
            missing=sum(r.missing for r in per.values()),
            subjects_passed=sum(1 for t in totals if t >= out.pass_mark),
        )
        if totals:
            overall.total = sum(totals, Decimal(0))
            overall.average = q2(overall.total / len(totals))
        overall.aggregate, overall.aggregate_note = aggregate(scale, subjects, per)
        out.overall[student.id] = overall
        averages[student.id] = overall.average
    for sid, position in competition_rank(averages).items():
        out.overall[sid].position = position
    return out
