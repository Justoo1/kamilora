"""The class broadsheet (every student against every subject, with totals,
averages, positions and the aggregate) and one student's results.

Once a class's term reports are published, both read the frozen figures
(``ExmStudentReport.snapshot``), so what the screen shows is what the cards
say; until then they are computed live.
"""

from __future__ import annotations

import io
import re
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.school.models import (
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchStudent,
    SchTerm,
)

from ..models import ExmReportSet, ExmStudentReport, ReportStatus
from ..schemas import (
    Broadsheet,
    BroadsheetStudent,
    BroadsheetSubject,
    Ref,
    StudentResults,
    StudentTermResult,
    StudentTermSubject,
    SubjectResult,
)
from .common import (
    as_float,
    check_term_of_class,
    get_or_404,
    in_class_for_term,
    is_elective,
    ref,
    scale_for_class,
)
from .results import ClassResults, compute_class

_RESULT_KEYS = tuple(SubjectResult.model_fields)


def _subject_result(payload: dict) -> SubjectResult:
    return SubjectResult(**{k: payload.get(k) for k in _RESULT_KEYS if k in payload})


def report_set_for(db: Session, class_id: UUID, term_id: UUID) -> ExmReportSet | None:
    return (
        db.query(ExmReportSet)
        .filter(ExmReportSet.class_id == class_id, ExmReportSet.term_id == term_id)
        .first()
    )


def live_broadsheet(results: ClassResults, rs: ExmReportSet | None) -> Broadsheet:
    cls, term = results.cls, results.term
    subjects = [
        BroadsheetSubject(
            class_subject_id=cs.id,
            subject=Ref(id=cs.subject.id, name=cs.subject.name),
            code=cs.subject.code,
            is_elective=is_elective(cs),
        )
        for cs in results.subjects
    ]
    students = []
    for s in results.roster:
        o = results.overall[s.id]
        students.append(
            BroadsheetStudent(
                id=s.id,
                student_number=s.student_number,
                full_name=s.full_name,
                subjects={cid: r.out() for cid, r in results.results[s.id].items()},
                subjects_taken=o.subjects_taken,
                total=as_float(o.total),
                average=as_float(o.average),
                position=o.position,
                aggregate=o.aggregate,
                aggregate_note=o.aggregate_note,
                subjects_passed=o.subjects_passed,
                missing=o.missing,
            )
        )
    return Broadsheet(
        school_class=Ref(id=cls.id, name=cls.name),
        term=Ref(id=term.id, name=term.name),
        academic_year=Ref(id=term.academic_year.id, name=term.academic_year.name),
        grade_level=Ref(id=cls.grade_level.id, name=cls.grade_level.name),
        scale=ref(results.scale),
        show_aggregate=bool(results.scale and results.scale.show_aggregate),
        class_score_weight=results.class_score_weight,
        exam_weight=results.exam_weight,
        pass_mark=float(results.pass_mark),
        subjects=subjects,
        students=students,
        missing_scores=results.missing_scores,
        published=False,
        report_set_id=rs.id if rs else None,
    )


def published_broadsheet(
    db: Session, company_id: UUID, cls: SchClass, term: SchTerm, rs: ExmReportSet
) -> Broadsheet:
    reports = [r for r in rs.reports if r.snapshot is not None]
    reports.sort(
        key=lambda r: (
            r.student.last_name.lower(),
            r.student.first_name.lower(),
            r.student.student_number,
        )
    )
    seen: dict[str, dict] = {}
    for r in reports:
        for s in r.snapshot.get("subjects", []):
            seen.setdefault(s["class_subject_id"], s)
    subjects = [
        BroadsheetSubject(
            class_subject_id=UUID(cid),
            subject=Ref(id=UUID(s["subject_id"]), name=s["name"]),
            code=s.get("code") or "",
            is_elective=bool(s.get("is_elective")),
        )
        for cid, s in sorted(
            seen.items(),
            key=lambda kv: (kv[1]["name"].lower(), kv[1].get("code") or ""),
        )
    ]
    students = []
    first = reports[0].snapshot if reports else {}
    for r in reports:
        d = r.snapshot
        students.append(
            BroadsheetStudent(
                id=r.student_id,
                student_number=r.student.student_number,
                full_name=r.student.full_name,
                subjects={
                    UUID(s["class_subject_id"]): _subject_result(s)
                    for s in d.get("subjects", [])
                },
                subjects_taken=d.get("subjects_taken", len(d.get("subjects", []))),
                total=d.get("total"),
                average=d.get("average"),
                position=d.get("position"),
                aggregate=d.get("aggregate"),
                aggregate_note=d.get("aggregate_note"),
                subjects_passed=d.get("subjects_passed", 0),
                missing=d.get("missing", 0),
            )
        )
    scale = scale_for_class(db, company_id, cls)
    return Broadsheet(
        school_class=Ref(id=cls.id, name=cls.name),
        term=Ref(id=term.id, name=term.name),
        academic_year=Ref(id=term.academic_year.id, name=term.academic_year.name),
        grade_level=Ref(id=cls.grade_level.id, name=cls.grade_level.name),
        scale=Ref(id=scale.id, name=first.get("scale") or scale.name)
        if scale
        else None,
        show_aggregate=bool(first.get("show_aggregate")),
        class_score_weight=first.get("class_score_weight", 0),
        exam_weight=first.get("exam_weight", 0),
        pass_mark=first.get("pass_mark", 0),
        subjects=subjects,
        students=students,
        missing_scores=sum(s.missing for s in students),
        published=True,
        report_set_id=rs.id,
    )


def broadsheet(
    db: Session, class_id: UUID, term_id: UUID, *, company_id: UUID
) -> Broadsheet:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    check_term_of_class(term, cls)
    rs = report_set_for(db, cls.id, term.id)
    if rs is not None and rs.status == ReportStatus.published:
        return published_broadsheet(db, company_id, cls, term, rs)
    return live_broadsheet(compute_class(db, company_id, cls, term), rs)


def broadsheet_xlsx(sheet: Broadsheet) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    ws = book.active
    ws.title = "Broadsheet"
    status = "published" if sheet.published else "draft figures"
    ws.append(
        [
            f"{sheet.school_class.name} · {sheet.term.name} {sheet.academic_year.name} "
            f"({status})"
        ]
    )
    ws["A1"].font = Font(bold=True, size=13)
    headers = ["Student number", "Student name"]
    for s in sheet.subjects:
        headers += [f"{s.subject.name} total", f"{s.subject.name} grade"]
    headers += ["Total", "Average", "Position", "Subjects passed"]
    if sheet.show_aggregate:
        headers.append("Aggregate")
    ws.append(headers)
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for st in sheet.students:
        row: list = [st.student_number, st.full_name]
        for s in sheet.subjects:
            r = st.subjects.get(s.class_subject_id)
            row += [r.total if r else None, r.grade if r else None]
        row += [st.total, st.average, st.position, st.subjects_passed]
        if sheet.show_aggregate:
            row.append(st.aggregate)
        ws.append(row)
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 28
    buf = io.BytesIO()
    book.save(buf)
    raw = f"broadsheet-{sheet.school_class.name}-{sheet.term.name}"
    return buf.getvalue(), re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-") + ".xlsx"


# ── One student ───────────────────────────────────────────────────────────────


def student_results(
    db: Session,
    student_id: UUID,
    *,
    company_id: UUID,
    academic_year_id: UUID | None = None,
) -> StudentResults:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    if academic_year_id is not None:
        year = get_or_404(
            db,
            SchAcademicYear,
            academic_year_id,
            company_id=company_id,
            label="Academic year",
        )
    else:
        latest = (
            db.query(SchEnrollment)
            .filter(SchEnrollment.student_id == student.id)
            .order_by(SchEnrollment.enrolled_on.desc())
            .first()
        )
        year = db.get(SchAcademicYear, latest.academic_year_id) if latest else None
    out = StudentResults(
        student=Ref(id=student.id, name=student.full_name),
        student_number=student.student_number,
        academic_year=Ref(id=year.id, name=year.name) if year else None,
        terms=[],
    )
    if year is None:
        return out
    for term in sorted(year.terms, key=lambda t: t.sequence):
        enrollment = (
            db.query(SchEnrollment)
            .filter(
                SchEnrollment.student_id == student.id,
                SchEnrollment.academic_year_id == year.id,
                in_class_for_term(term),
            )
            .order_by(SchEnrollment.enrolled_on.desc())
            .first()
        )
        if enrollment is None:
            continue
        cls = enrollment.school_class
        rs = report_set_for(db, cls.id, term.id)
        report = (
            db.query(ExmStudentReport)
            .filter(
                ExmStudentReport.report_set_id == rs.id,
                ExmStudentReport.student_id == student.id,
            )
            .first()
            if rs is not None
            else None
        )
        if (
            rs is not None
            and rs.status == ReportStatus.published
            and report
            and report.snapshot
        ):
            d = report.snapshot
            subjects = [
                StudentTermSubject(
                    subject=Ref(id=UUID(s["subject_id"]), name=s["name"]),
                    result=_subject_result(s),
                )
                for s in d.get("subjects", [])
            ]
            total, average = d.get("total"), d.get("average")
            position, out_of, agg = (
                d.get("position"),
                d.get("out_of", 0),
                d.get("aggregate"),
            )
        else:
            results = compute_class(db, company_id, cls, term)
            if student.id not in results.overall:
                continue
            per = results.results[student.id]
            subjects = [
                StudentTermSubject(
                    subject=Ref(id=cs.subject.id, name=cs.subject.name),
                    result=per[cs.id].out(),
                )
                for cs in results.subjects
                if cs.id in per
            ]
            o = results.overall[student.id]
            total, average = as_float(o.total), as_float(o.average)
            position, out_of, agg = o.position, len(results.roster), o.aggregate
        out.terms.append(
            StudentTermResult(
                term=Ref(id=term.id, name=term.name),
                academic_year=Ref(id=year.id, name=year.name),
                school_class=Ref(id=cls.id, name=cls.name),
                report_set_id=rs.id if rs else None,
                report_id=report.id if report else None,
                report_status=rs.status if rs else None,
                subjects=subjects,
                total=total,
                average=average,
                position=position,
                out_of=out_of,
                aggregate=agg,
            )
        )
    return out
