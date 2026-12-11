"""The Exams dashboard: for a term, how far each class has got with its
scores and reports, and the caller's own subjects."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.school.models import SchClass, SchTerm

from ..models import ExmAssessment, ExmReportSet, ExmScore, ReportStatus
from ..schemas import Dashboard, DashboardClass, DashboardSubject, Ref
from .common import (
    Caller,
    class_roster,
    current_term,
    elective_takers,
    get_or_404,
    get_settings_row,
    is_elective,
    subject_roster_ids,
)


def dashboard(
    db: Session, *, company_id: UUID, caller: Caller, term_id: UUID | None = None
) -> Dashboard:
    get_settings_row(db, company_id)
    term = (
        get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
        if term_id is not None
        else current_term(db, company_id)
    )
    if term is None:
        return Dashboard(
            classes=[], my_subjects=[], reports_published=0, reports_total=0
        )
    classes = (
        db.query(SchClass)
        .filter(
            SchClass.company_id == company_id,
            SchClass.academic_year_id == term.academic_year_id,
        )
        .order_by(func.lower(SchClass.name))
        .all()
    )
    sets = {
        rs.class_id: rs
        for rs in db.query(ExmReportSet).filter(ExmReportSet.term_id == term.id)
    }
    assessments = (
        db.query(ExmAssessment)
        .filter(
            ExmAssessment.company_id == company_id, ExmAssessment.term_id == term.id
        )
        .all()
    )
    by_cs: dict[UUID, list[ExmAssessment]] = {}
    for a in assessments:
        by_cs.setdefault(a.class_subject_id, []).append(a)
    entered: dict[UUID, set[UUID]] = {a.id: set() for a in assessments}
    if assessments:
        for aid, sid in db.query(ExmScore.assessment_id, ExmScore.student_id).filter(
            ExmScore.assessment_id.in_(list(entered))
        ):
            entered[aid].add(sid)

    rows: list[DashboardClass] = []
    mine: list[DashboardSubject] = []
    for cls in classes:
        roster = class_roster(db, cls.id, term)
        takers = elective_takers(db, [cs.id for cs in cls.subjects if is_elective(cs)])
        total_entered = total_expected = n_assessments = 0
        rs = sets.get(cls.id)
        locked = rs is not None and rs.status == ReportStatus.published
        for cs in sorted(cls.subjects, key=lambda c: c.subject.name.lower()):
            on = set(subject_roster_ids(cs, roster, takers))
            items = by_cs.get(cs.id, [])
            got = sum(len(entered[a.id] & on) for a in items)
            want = len(on) * len(items)
            total_entered += got
            total_expected += want
            n_assessments += len(items)
            if cs.teacher_id is not None and cs.teacher_id in caller.teacher_ids:
                mine.append(
                    DashboardSubject(
                        class_subject_id=cs.id,
                        name=f"{cls.name} · {cs.subject.name}",
                        assessments=len(items),
                        scores_entered=got,
                        scores_expected=want,
                        locked=locked,
                    )
                )
        rows.append(
            DashboardClass(
                school_class=Ref(id=cls.id, name=cls.name),
                grade_level=Ref(id=cls.grade_level.id, name=cls.grade_level.name),
                subjects=len(cls.subjects),
                assessments=n_assessments,
                scores_entered=total_entered,
                scores_expected=total_expected,
                report_set_id=rs.id if rs else None,
                report_status=rs.status if rs else None,
            )
        )
    return Dashboard(
        term=Ref(id=term.id, name=term.name),
        academic_year=Ref(id=term.academic_year.id, name=term.academic_year.name),
        term_start=term.start_date,
        term_end=term.end_date,
        classes=rows,
        my_subjects=mine,
        reports_published=sum(
            1 for rs in sets.values() if rs.status == ReportStatus.published
        ),
        reports_total=len(classes),
    )
