"""Term reports: a class's report set for a term, each student's report
(conduct, attitude, interest, the class teacher's and the head's comments),
filling comments from the bank, publishing (which freezes each student's
report card and locks the class's scores for the term) and reopening.

A draft set follows the class: every read adds a report for a student new
to the class and drops the report of a student who has left it, unless
someone already wrote on it (then it is kept, marked not in the class, and
gets no card).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.school.models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchStudent,
    SchTerm,
)
from api.v1.school.services.common import get_or_422
from core.apps import app_enabled
from core.config import config
from core.db import safe_commit, safe_flush
from core.email_settings import EXAMS_REPORT_CARDS, email_enabled
from core.search import ilike_any
from core.sorting import apply_sort

from ..models import (
    CommentKind,
    ExmCommentTemplate,
    ExmReportSet,
    ExmStudentReport,
    ReportStatus,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    EmailResult,
    FillComments,
    FillResult,
    Ref,
    ReportSetCreate,
    ReportSetListItem,
    ReportSetOut,
    StudentReportPatch,
    StudentReportRow,
)
from .common import (
    ONLY_OWN_CLASS,
    Caller,
    as_float,
    band_max,
    check_term_of_class,
    class_roster,
    conflict,
    fmt_mark,
    forbidden,
    get_or_404,
    post_note,
    ref,
    user_ref,
)
from .results import ClassResults, compute_class

RES_MODEL = ExmReportSet.__chatter_model__
CLASS_MODEL = SchClass.__chatter_model__

COMMENT_FIELDS = {
    "conduct": "Conduct",
    "attitude": "Attitude",
    "interest": "Interest",
    "class_teacher_comment": "Class teacher's comment",
    "head_comment": "Head teacher's comment",
}

PUBLISHED_READ_ONLY = "Published reports can't be changed. Reopen them first."


def get_set(db: Session, set_id: UUID, *, company_id: UUID) -> ExmReportSet:
    return get_or_404(
        db, ExmReportSet, set_id, company_id=company_id, label="Term reports"
    )


def _written(report: ExmStudentReport) -> bool:
    return any(getattr(report, f) for f in COMMENT_FIELDS)


# ── The calendar around a term ────────────────────────────────────────────────


def next_term_begins(db: Session, term: SchTerm) -> date | None:
    later = (
        db.query(SchTerm)
        .filter(
            SchTerm.academic_year_id == term.academic_year_id,
            SchTerm.sequence > term.sequence,
        )
        .order_by(SchTerm.sequence)
        .first()
    )
    if later is not None:
        return later.start_date
    year = term.academic_year
    next_year = (
        db.query(SchAcademicYear)
        .filter(
            SchAcademicYear.company_id == year.company_id,
            SchAcademicYear.start_date > year.start_date,
        )
        .order_by(SchAcademicYear.start_date)
        .first()
    )
    if next_year is None:
        return None
    first = sorted(next_year.terms, key=lambda t: t.sequence)
    return first[0].start_date if first else next_year.start_date


def is_last_term(db: Session, term: SchTerm) -> bool:
    return not db.query(
        db.query(SchTerm)
        .filter(
            SchTerm.academic_year_id == term.academic_year_id,
            SchTerm.sequence > term.sequence,
        )
        .exists()
    ).scalar()


def promotion_text(db: Session, cls: SchClass, student_id: UUID) -> str | None:
    """The year's outcome in this class, for the last term's report."""
    enrollment = (
        db.query(SchEnrollment)
        .filter(
            SchEnrollment.class_id == cls.id, SchEnrollment.student_id == student_id
        )
        .first()
    )
    if enrollment is None:
        return None
    if enrollment.status == EnrollmentStatus.promoted:
        nxt = (
            db.query(SchEnrollment)
            .join(SchClass, SchClass.id == SchEnrollment.class_id)
            .join(SchAcademicYear, SchAcademicYear.id == SchClass.academic_year_id)
            .filter(
                SchEnrollment.student_id == student_id,
                SchAcademicYear.start_date > cls.academic_year.start_date,
            )
            .order_by(SchAcademicYear.start_date, SchEnrollment.enrolled_on)
            .first()
        )
        if nxt is not None:
            return f"Promoted to {nxt.school_class.grade_level.name}"
        return "Promoted"
    if enrollment.status == EnrollmentStatus.repeated:
        return f"Repeats {cls.grade_level.name}"
    if enrollment.status == EnrollmentStatus.completed:
        return "Completed"
    if enrollment.status == EnrollmentStatus.active:
        return "Decision pending"
    return None


# ── Attendance on the card ────────────────────────────────────────────────────


def attendance_installed(db: Session, company_id: UUID) -> bool:
    installed = (
        db.query(Company.installed_apps).filter(Company.id == company_id).scalar()
    )
    return app_enabled("attendance", config.ENABLED_APPS, installed)


def attendance_counts(
    db: Session, company_id: UUID, term: SchTerm, student_ids: list[UUID]
) -> dict[UUID, dict]:
    """student → {present, absent, late, excused, marked, rate} over the
    term's registers (any class)."""
    from api.v1.attendance.models import AttLine, AttRegister

    out = {
        sid: {
            "present": 0,
            "absent": 0,
            "late": 0,
            "excused": 0,
            "marked": 0,
            "rate": None,
        }
        for sid in student_ids
    }
    if not student_ids:
        return out
    rows = (
        db.query(AttLine.student_id, AttLine.status, func.count(AttLine.id))
        .join(AttRegister, AttRegister.id == AttLine.register_id)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.date >= term.start_date,
            AttRegister.date <= term.end_date,
            AttLine.student_id.in_(student_ids),
        )
        .group_by(AttLine.student_id, AttLine.status)
        .all()
    )
    for sid, status_, n in rows:
        out[sid][status_.value] = n
        out[sid]["marked"] += n
    for counts in out.values():
        if counts["marked"]:
            value = Decimal(counts["present"] + counts["late"]) * 100 / counts["marked"]
            counts["rate"] = float(value.quantize(Decimal("0.1")))
    return out


# ── The card ──────────────────────────────────────────────────────────────────


def card_payloads(
    db: Session, company_id: UUID, results: ClassResults
) -> dict[UUID, dict]:
    """Every roster student's report card figures, JSON-ready: what
    publishing freezes into ``ExmStudentReport.snapshot``."""
    cls, term = results.cls, results.term
    last = is_last_term(db, term)
    nxt = next_term_begins(db, term)
    attendance = (
        attendance_counts(db, company_id, term, [s.id for s in results.roster])
        if attendance_installed(db, company_id)
        else None
    )
    scale = results.scale
    bands = []
    if scale is not None:
        tops = band_max(list(scale.bands))
        for b in sorted(scale.bands, key=lambda b: b.min_score, reverse=True):
            bands.append(
                {
                    "grade": b.grade,
                    "min": fmt_mark(b.min_score),
                    "max": fmt_mark(tops[b.id]),
                    "interpretation": b.interpretation,
                    "points": fmt_mark(b.points) if b.points is not None else None,
                }
            )
    teacher = cls.class_teacher.name if cls.class_teacher else None
    out: dict[UUID, dict] = {}
    for student in results.roster:
        overall = results.overall[student.id]
        subjects = []
        for cs in results.subjects:
            res = results.results[student.id].get(cs.id)
            if res is None:
                continue
            r = res.out()
            subjects.append(
                {
                    "class_subject_id": str(cs.id),
                    "subject_id": str(cs.subject_id),
                    "name": cs.subject.name,
                    "code": cs.subject.code,
                    "is_elective": not cs.subject.is_core,
                    **r.model_dump(),
                }
            )
        out[student.id] = {
            "student": {
                "id": str(student.id),
                "name": student.full_name,
                "number": student.student_number,
                "gender": student.gender.value.capitalize() if student.gender else None,
                "date_of_birth": student.date_of_birth.isoformat()
                if student.date_of_birth
                else None,
            },
            "class": cls.name,
            "grade_level": cls.grade_level.name,
            "term": term.name,
            "year": term.academic_year.name,
            "term_start": term.start_date.isoformat(),
            "term_end": term.end_date.isoformat(),
            "subjects": subjects,
            "total": as_float(overall.total),
            "average": as_float(overall.average),
            "position": overall.position,
            "out_of": len(results.roster),
            "aggregate": overall.aggregate,
            "aggregate_note": overall.aggregate_note,
            "subjects_passed": overall.subjects_passed,
            "subjects_taken": overall.subjects_taken,
            "missing": overall.missing,
            "show_aggregate": bool(scale and scale.show_aggregate),
            "scale": scale.name if scale else None,
            "bands": bands,
            "class_score_weight": results.class_score_weight,
            "exam_weight": results.exam_weight,
            "pass_mark": float(results.pass_mark),
            "attendance": attendance.get(student.id)
            if attendance is not None
            else None,
            "promotion": promotion_text(db, cls, student.id) if last else None,
            "is_last_term": last,
            "next_term_begins": nxt.isoformat() if nxt else None,
            "class_teacher": teacher,
        }
    return out


# ── Syncing a draft with the class ────────────────────────────────────────────


def sync_reports(db: Session, rs: ExmReportSet, roster: list[SchStudent]) -> None:
    """Add reports for roster students; drop untouched reports of students
    who left. Flushes."""
    on = {s.id for s in roster}
    have = {r.student_id: r for r in rs.reports}
    for student in roster:
        if student.id not in have:
            rs.reports.append(
                ExmStudentReport(company_id=rs.company_id, student_id=student.id)
            )
    for sid, report in have.items():
        if sid not in on and not _written(report):
            rs.reports.remove(report)
    safe_flush(db)


# ── Output ────────────────────────────────────────────────────────────────────


def _row(
    report: ExmStudentReport, figures: dict | None, in_class: bool
) -> StudentReportRow:
    f = figures or {}
    return StudentReportRow(
        id=report.id,
        student=Ref(id=report.student.id, name=report.student.full_name),
        student_number=report.student.student_number,
        in_class=in_class,
        total=f.get("total"),
        average=f.get("average"),
        position=f.get("position"),
        aggregate=f.get("aggregate"),
        conduct=report.conduct,
        attitude=report.attitude,
        interest=report.interest,
        class_teacher_comment=report.class_teacher_comment,
        head_comment=report.head_comment,
        emailed_at=report.emailed_at,
    )


def publish_problems(results: ClassResults) -> list[str]:
    cls, term = results.cls, results.term
    if not results.roster:
        return [f"There are no students in {cls.name} for {term.name}."]
    problems = []
    for cs in results.subjects:
        takers = results.takers.get(cs.id, [])
        if not takers:
            continue
        if not results.assessments.get(cs.id):
            problems.append(f"{cs.subject.name} has no assessments.")
            continue
        missing = sum(results.results[sid][cs.id].missing for sid in takers)
        if missing:
            problems.append(
                f"{cs.subject.name}: {missing} score{'s' if missing != 1 else ''} "
                "not entered."
            )
    return problems


def _order(reports: list[ExmStudentReport]) -> list[ExmStudentReport]:
    return sorted(
        reports,
        key=lambda r: (
            r.student.last_name.lower(),
            r.student.first_name.lower(),
            r.student.student_number,
        ),
    )


def report_set_out(
    db: Session, rs: ExmReportSet, *, company_id: UUID, caller: Caller
) -> ReportSetOut:
    cls, term = rs.school_class, rs.term
    problems: list[str] = []
    if rs.status == ReportStatus.draft:
        results = compute_class(db, company_id, cls, term)
        sync_reports(db, rs, results.roster)
        safe_commit(db)
        db.refresh(rs)
        problems = publish_problems(results)
        on = {s.id for s in results.roster}
        figures = {
            sid: {
                "total": as_float(o.total),
                "average": as_float(o.average),
                "position": o.position,
                "aggregate": o.aggregate,
            }
            for sid, o in results.overall.items()
        }
        rows = [
            _row(r, figures.get(r.student_id), r.student_id in on)
            for r in _order(rs.reports)
        ]
    else:
        rows = [_row(r, r.snapshot, r.snapshot is not None) for r in _order(rs.reports)]
    draft = rs.status == ReportStatus.draft
    return ReportSetOut(
        id=rs.id,
        school_class=Ref(id=cls.id, name=cls.name),
        term=Ref(id=term.id, name=term.name),
        academic_year=Ref(id=term.academic_year.id, name=term.academic_year.name),
        class_teacher=ref(cls.class_teacher),
        status=rs.status,
        published_at=rs.published_at,
        published_by=user_ref(rs.published_by),
        next_term_begins=next_term_begins(db, term),
        is_last_term=is_last_term(db, term),
        reports=rows,
        publish_problems=problems,
        can_edit_comments=draft and caller.can_write_reports(cls),
        can_edit_head_comment=draft and caller.has("publish"),
        can_publish=caller.has("publish"),
        emails_enabled=email_enabled(EXAMS_REPORT_CARDS, company_id, db=db),
    )


def get_report_set(
    db: Session, set_id: UUID, *, company_id: UUID, caller: Caller
) -> ReportSetOut:
    rs = get_set(db, set_id, company_id=company_id)
    return report_set_out(db, rs, company_id=company_id, caller=caller)


# ── The list ──────────────────────────────────────────────────────────────────


def report_sets_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    academic_year_id: UUID | None = None,
    term_id: UUID | None = None,
    class_id: UUID | None = None,
    status: ReportStatus | None = None,
    sort: str | None = None,
):
    students = (
        select(func.count(ExmStudentReport.id))
        .where(ExmStudentReport.report_set_id == ExmReportSet.id)
        .correlate(ExmReportSet)
        .scalar_subquery()
    )
    query = (
        db.query(ExmReportSet)
        .join(SchClass, SchClass.id == ExmReportSet.class_id)
        .join(SchTerm, SchTerm.id == ExmReportSet.term_id)
        .filter(ExmReportSet.company_id == company_id)
    )
    cond = ilike_any(q, SchClass.name)
    if cond is not None:
        query = query.filter(cond)
    if academic_year_id is not None:
        query = query.filter(SchTerm.academic_year_id == academic_year_id)
    if term_id is not None:
        query = query.filter(ExmReportSet.term_id == term_id)
    if class_id is not None:
        query = query.filter(ExmReportSet.class_id == class_id)
    if status is not None:
        query = query.filter(ExmReportSet.status == status)
    columns = {
        "class": func.lower(SchClass.name),
        "term": SchTerm.start_date,
        "status": ExmReportSet.status,
        "students": students,
        "published_at": ExmReportSet.published_at,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[SchTerm.start_date.desc(), func.lower(SchClass.name)],
        tiebreak=ExmReportSet.id,
    )


def decorate(db: Session, rows: list[ExmReportSet]) -> list[ReportSetListItem]:
    ids = [r.id for r in rows]
    counts: dict[UUID, tuple[int, int]] = {}
    if ids:
        for set_id, n, written in (
            db.query(
                ExmStudentReport.report_set_id,
                func.count(ExmStudentReport.id),
                func.count(ExmStudentReport.class_teacher_comment),
            )
            .filter(ExmStudentReport.report_set_id.in_(ids))
            .group_by(ExmStudentReport.report_set_id)
        ):
            counts[set_id] = (n, written)
    return [
        ReportSetListItem(
            id=r.id,
            school_class=Ref(id=r.school_class.id, name=r.school_class.name),
            term=Ref(id=r.term.id, name=r.term.name),
            academic_year=Ref(
                id=r.term.academic_year.id, name=r.term.academic_year.name
            ),
            status=r.status,
            students=counts.get(r.id, (0, 0))[0],
            comments_written=counts.get(r.id, (0, 0))[1],
            published_at=r.published_at,
            published_by=user_ref(r.published_by),
        )
        for r in rows
    ]


# ── Creating and deleting ─────────────────────────────────────────────────────


def _new_set(db: Session, cls: SchClass, term: SchTerm, *, actor_id) -> ExmReportSet:
    rs = ExmReportSet(company_id=cls.company_id, class_id=cls.id, term_id=term.id)
    db.add(rs)
    safe_flush(db)
    sync_reports(db, rs, class_roster(db, cls.id, term))
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=rs.id,
        company_id=cls.company_id,
        actor_id=actor_id,
        body=f"Term reports started for {len(rs.reports)} student"
        f"{'s' if len(rs.reports) != 1 else ''}.",
    )
    return rs


def create_report_set(
    db: Session, data: ReportSetCreate, *, company_id: UUID, caller: Caller
) -> ReportSetOut:
    cls = get_or_422(
        db,
        SchClass,
        data.class_id,
        company_id=company_id,
        label="Class",
        field="class_id",
    )
    term = get_or_422(
        db, SchTerm, data.term_id, company_id=company_id, label="Term", field="term_id"
    )
    check_term_of_class(term, cls)
    if not caller.can_write_reports(cls):
        raise forbidden(ONLY_OWN_CLASS)
    existing = (
        db.query(ExmReportSet)
        .filter(ExmReportSet.class_id == cls.id, ExmReportSet.term_id == term.id)
        .first()
    )
    if existing is not None:
        raise conflict(f"{cls.name} already has term reports for {term.name}.")
    rs = _new_set(db, cls, term, actor_id=caller.user_id)
    db.refresh(rs)
    return report_set_out(db, rs, company_id=company_id, caller=caller)


def bulk_create(db: Session, term_id: UUID, *, company_id: UUID, caller: Caller) -> int:
    term = get_or_422(
        db, SchTerm, term_id, company_id=company_id, label="Term", field="term_id"
    )
    have = {
        cid
        for (cid,) in db.query(ExmReportSet.class_id).filter(
            ExmReportSet.term_id == term.id
        )
    }
    classes = (
        db.query(SchClass)
        .filter(
            SchClass.company_id == company_id,
            SchClass.academic_year_id == term.academic_year_id,
        )
        .order_by(func.lower(SchClass.name))
        .all()
    )
    created = 0
    for cls in classes:
        if cls.id in have:
            continue
        _new_set(db, cls, term, actor_id=caller.user_id)
        created += 1
    return created


def _delete(db: Session, rs: ExmReportSet, *, actor_id) -> None:
    class_id, company_id, term_name = rs.class_id, rs.company_id, rs.term.name
    n = len(rs.reports)
    db.delete(rs)
    safe_flush(db)
    post_note(
        db,
        res_model=CLASS_MODEL,
        res_id=class_id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Draft term reports for {term_name} deleted ({n} students).",
    )


CANT_DELETE_PUBLISHED = "Published reports can't be deleted. Reopen them first."


def delete_report_set(db: Session, set_id: UUID, *, company_id: UUID, actor_id) -> None:
    rs = get_set(db, set_id, company_id=company_id)
    if rs.status == ReportStatus.published:
        raise conflict(CANT_DELETE_PUBLISHED)
    _delete(db, rs, actor_id=actor_id)


def bulk_delete(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id
) -> BulkDeleteResult:
    rows = (
        db.query(ExmReportSet)
        .filter(ExmReportSet.company_id == company_id, ExmReportSet.id.in_(ids))
        .all()
    )
    failed = []
    deleted = 0
    for rs in rows:
        if rs.status == ReportStatus.published:
            failed.append(
                BulkDeleteFailure(
                    id=rs.id, label=rs.title, reason=CANT_DELETE_PUBLISHED
                )
            )
            continue
        _delete(db, rs, actor_id=actor_id)
        deleted += 1
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Writing on reports ────────────────────────────────────────────────────────


def _require_draft(rs: ExmReportSet) -> None:
    if rs.status != ReportStatus.draft:
        raise conflict(PUBLISHED_READ_ONLY)


def _require_kind(caller: Caller, cls: SchClass, kind: CommentKind) -> None:
    if kind == CommentKind.head:
        if not caller.has("publish"):
            raise forbidden(
                "Only someone who publishes term reports writes the head teacher's "
                "comment."
            )
    elif not caller.can_write_reports(cls):
        raise forbidden(ONLY_OWN_CLASS)


def update_report(
    db: Session,
    set_id: UUID,
    report_id: UUID,
    data: StudentReportPatch,
    *,
    company_id: UUID,
    caller: Caller,
) -> StudentReportRow:
    rs = get_set(db, set_id, company_id=company_id)
    report = (
        db.query(ExmStudentReport)
        .filter(
            ExmStudentReport.id == report_id,
            ExmStudentReport.report_set_id == rs.id,
        )
        .first()
    )
    if report is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Report not found.")
    _require_draft(rs)
    patch = data.model_dump(exclude_unset=True)
    if "head_comment" in patch:
        _require_kind(caller, rs.school_class, CommentKind.head)
    if set(patch) - {"head_comment"}:
        _require_kind(caller, rs.school_class, CommentKind.class_teacher)
    changes = []
    for key, value in patch.items():
        old = getattr(report, key)
        if (old or None) != (value or None):
            changes.append(f"{COMMENT_FIELDS[key]}: {old or '—'} → {value or '—'}")
            setattr(report, key, value)
    if changes:
        safe_flush(db)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=rs.id,
            company_id=company_id,
            actor_id=caller.user_id,
            body=f"Report for {report.student.full_name}:\n" + "\n".join(changes),
        )
    else:
        safe_commit(db)
    db.refresh(report)
    results = compute_class(db, company_id, rs.school_class, rs.term)
    o = results.overall.get(report.student_id)
    figures = (
        {
            "total": as_float(o.total),
            "average": as_float(o.average),
            "position": o.position,
            "aggregate": o.aggregate,
        }
        if o is not None
        else None
    )
    return _row(report, figures, o is not None)


def fill_comments(
    db: Session, set_id: UUID, data: FillComments, *, company_id: UUID, caller: Caller
) -> FillResult:
    rs = get_set(db, set_id, company_id=company_id)
    _require_draft(rs)
    _require_kind(caller, rs.school_class, data.kind)
    results = compute_class(db, company_id, rs.school_class, rs.term)
    sync_reports(db, rs, results.roster)
    templates = (
        db.query(ExmCommentTemplate)
        .filter(
            ExmCommentTemplate.company_id == company_id,
            ExmCommentTemplate.kind == data.kind,
            ExmCommentTemplate.is_active.is_(True),
        )
        .order_by(
            ExmCommentTemplate.min_average.desc(),
            ExmCommentTemplate.created_at,
            ExmCommentTemplate.id,
        )
        .all()
    )
    column = (
        "head_comment" if data.kind == CommentKind.head else "class_teacher_comment"
    )
    by_student = {r.student_id: r for r in rs.reports}
    filled = no_template = 0
    for index, student in enumerate(results.roster):
        report = by_student.get(student.id)
        if report is None:
            continue
        if getattr(report, column) and not data.overwrite:
            continue
        average = results.overall[student.id].average
        matches = (
            [
                t
                for t in templates
                if Decimal(t.min_average) <= average <= Decimal(t.max_average)
            ]
            if average is not None
            else []
        )
        if not matches:
            no_template += 1
            continue
        setattr(report, column, matches[index % len(matches)].body)
        filled += 1
    if filled:
        safe_flush(db)
        who = "Head teacher's" if data.kind == CommentKind.head else "Class teacher's"
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=rs.id,
            company_id=company_id,
            actor_id=caller.user_id,
            body=(
                f"{who} comments filled from the comment bank for {filled} "
                f"student{'s' if filled != 1 else ''}."
            ),
        )
    else:
        safe_commit(db)
    db.expire_all()
    rs = get_set(db, set_id, company_id=company_id)
    return FillResult(
        filled=filled,
        no_template=no_template,
        report_set=report_set_out(db, rs, company_id=company_id, caller=caller),
    )


# ── Publishing ────────────────────────────────────────────────────────────────


def publish(
    db: Session, set_id: UUID, *, company_id: UUID, caller: Caller
) -> ReportSetOut:
    rs = get_set(db, set_id, company_id=company_id)
    if rs.status == ReportStatus.published:
        raise conflict("These term reports are already published.")
    results = compute_class(db, company_id, rs.school_class, rs.term)
    sync_reports(db, rs, results.roster)
    problems = publish_problems(results)
    if problems:
        raise conflict("Can't publish yet: " + " ".join(problems))
    cards = card_payloads(db, company_id, results)
    for report in rs.reports:
        report.snapshot = cards.get(report.student_id)
    rs.status = ReportStatus.published
    rs.published_at = datetime.now(UTC)
    rs.published_by_id = caller.user_id
    safe_flush(db)
    n = len(cards)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=rs.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=(
            f"Term reports published for {n} student{'s' if n != 1 else ''}. "
            f"Scores for {rs.term.name} are locked."
        ),
    )
    from .notices import queue_report_cards

    queue_report_cards(db, rs, company_id=company_id)
    db.expire_all()
    rs = get_set(db, set_id, company_id=company_id)
    return report_set_out(db, rs, company_id=company_id, caller=caller)


def reopen(
    db: Session, set_id: UUID, reason: str, *, company_id: UUID, caller: Caller
) -> ReportSetOut:
    rs = get_set(db, set_id, company_id=company_id)
    if rs.status != ReportStatus.published:
        raise conflict("Only published term reports can be reopened.")
    for report in rs.reports:
        report.snapshot = None
    rs.status = ReportStatus.draft
    rs.published_at = None
    rs.published_by_id = None
    safe_flush(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=rs.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=f"Reopened: {reason}\nScores for {rs.term.name} can be changed again.",
    )
    db.expire_all()
    rs = get_set(db, set_id, company_id=company_id)
    return report_set_out(db, rs, company_id=company_id, caller=caller)


def email_cards(db: Session, set_id: UUID, *, company_id: UUID) -> EmailResult:
    from .notices import queue_report_cards

    rs = get_set(db, set_id, company_id=company_id)
    if rs.status != ReportStatus.published:
        raise conflict("Publish the term reports before emailing report cards.")
    if not email_enabled(EXAMS_REPORT_CARDS, company_id, db=db):
        raise conflict(
            "The 'Report cards to guardians' email is switched off. An administrator "
            "can switch it on in Settings → Technical → Email Configuration."
        )
    return queue_report_cards(db, rs, company_id=company_id)
