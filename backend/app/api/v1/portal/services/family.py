"""What a family sees: their children's pages, read one way from School,
Attendance, Exams and Fees through those apps' own services.

Every function here takes a ``MyStudent`` from ``scope.student_or_404`` (or
``fees_or_404``), never a bare id, so nothing reaches a child who isn't the
caller's. A section whose app the school has not installed (Settings →
Apps) is left out.
"""

from datetime import date
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.attendance.models import AttLine, AttRegister
from api.v1.company.models import Company
from api.v1.exams.models import ExmReportSet, ExmStudentReport, ReportStatus
from api.v1.exams.report_contexts import ordinal
from api.v1.exams.schemas import FamilyExamSitting, FamilyExamTimetable
from api.v1.school.models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchPeriod,
    SchTerm,
)
from api.v1.school.services import closures as closure_services
from api.v1.school.services import timetable as timetable_services
from api.v1.school.services.common import closure_on, current_year
from api.v1.school.services.photos import photo_version
from api.v1.school.website_sources import term_dates as school_term_dates
from api.v1.users.models import User
from core.apps import app_enabled
from core.config import config
from core.validators import company_today

from ..schemas import (
    AttendanceCounts,
    AttendanceDay,
    AttendanceTerm,
    ChildAttendance,
    ChildFees,
    ChildOut,
    ChildOverview,
    ChildTimetable,
    DateSpan,
    FeeBillOut,
    FeeReceiptOut,
    FeesBrief,
    LessonSubject,
    MissedLessonOut,
    PortalMe,
    ReportBrief,
    Sections,
    TermDates,
    TimetableCell,
    TimetablePeriod,
    TodayMark,
)
from ..scope import MyStudent, my_students
from . import announcements as announcement_services
from .common import school_name, user_name


def sections(db: Session, company_id: UUID) -> Sections:
    company = db.get(Company, company_id)
    installed = company.installed_apps if company is not None else None

    def on(app_id: str) -> bool:
        return app_enabled(app_id, config.ENABLED_APPS, installed)

    return Sections(
        attendance=on("attendance"),
        reports=on("exams"),
        fees=on("fees"),
        timetable=on("school"),
        exams=on("exams"),
    )


def _classes(db: Session, company_id: UUID, student_ids: list[UUID]) -> dict:
    """student → (class, year) of their active class: this year's when there
    is a current year, otherwise their latest."""
    if not student_ids:
        return {}
    year = current_year(db, company_id)
    q = (
        db.query(SchEnrollment.student_id, SchClass, SchAcademicYear)
        .join(SchClass, SchClass.id == SchEnrollment.class_id)
        .join(SchAcademicYear, SchAcademicYear.id == SchEnrollment.academic_year_id)
        .filter(
            SchEnrollment.student_id.in_(student_ids),
            SchEnrollment.status == EnrollmentStatus.active,
        )
    )
    if year is not None:
        q = q.filter(SchEnrollment.academic_year_id == year.id)
    out: dict = {}
    for sid, cls, yr in q.order_by(SchAcademicYear.start_date.asc()).all():
        out[sid] = (cls, yr)
    return out


def _child(mine: MyStudent, placed: dict, fees_on: bool) -> ChildOut:
    s = mine.student
    cls, yr = placed.get(s.id, (None, None))
    return ChildOut(
        id=s.id,
        name=s.full_name,
        first_name=s.first_name,
        student_number=s.student_number,
        class_name=cls.name if cls is not None else None,
        academic_year=yr.name if yr is not None else None,
        is_primary=mine.is_primary,
        is_self=mine.is_self,
        sees_fees=mine.sees_fees and fees_on,
        photo_version=photo_version(s),
    )


def me(db: Session, user: User) -> PortalMe:
    mine = my_students(db, user)
    found = (
        sections(db, user.company_id)
        if user.company_id
        else Sections(attendance=False, reports=False, fees=False, timetable=False)
    )
    placed = _classes(db, user.company_id, [m.student.id for m in mine])
    kind = user.portal_kind.value if user.portal_kind is not None else "staff"
    return PortalMe(
        kind=kind,
        name=user_name(user),
        school=school_name(db, user.company_id),
        children=[_child(m, placed, found.fees) for m in mine],
        sections=found,
    )


# ── Overview ──────────────────────────────────────────────────────────────────


def _term_on(db: Session, company_id: UUID, day: date) -> SchTerm | None:
    term = (
        db.query(SchTerm)
        .filter(
            SchTerm.company_id == company_id,
            SchTerm.start_date <= day,
            SchTerm.end_date >= day,
        )
        .first()
    )
    if term is not None:
        return term
    return (
        db.query(SchTerm)
        .filter(SchTerm.company_id == company_id, SchTerm.is_current.is_(True))
        .first()
    )


def _today_mark(
    db: Session, company_id: UUID, student_id: UUID, day: date
) -> TodayMark:
    closure = closure_on(db, company_id, day)
    if closure is not None:
        return TodayMark(date=day, status="none", closure=closure.name)
    line = (
        db.query(AttLine)
        .join(AttRegister, AttRegister.id == AttLine.register_id)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.date == day,
            AttLine.student_id == student_id,
        )
        .first()
    )
    if line is None:
        return TodayMark(date=day, status="none")
    return TodayMark(date=day, status=line.status.value, minutes_late=line.minutes_late)


def _published_reports(db: Session, company_id: UUID, student_id: UUID):
    return (
        db.query(ExmStudentReport, ExmReportSet)
        .join(ExmReportSet, ExmReportSet.id == ExmStudentReport.report_set_id)
        .join(SchTerm, SchTerm.id == ExmReportSet.term_id)
        .filter(
            ExmReportSet.company_id == company_id,
            ExmReportSet.status == ReportStatus.published,
            ExmStudentReport.student_id == student_id,
            ExmStudentReport.snapshot.isnot(None),
        )
        .order_by(SchTerm.end_date.desc(), ExmReportSet.published_at.desc())
    )


def _report_brief(report: ExmStudentReport, rs: ExmReportSet) -> ReportBrief:
    snap = report.snapshot or {}
    position = snap.get("position")
    out_of = snap.get("out_of")
    average = snap.get("average")
    return ReportBrief(
        id=report.id,
        term=rs.term.name,
        academic_year=rs.term.academic_year.name,
        class_name=rs.school_class.name,
        published_at=rs.published_at,
        position=(f"{ordinal(position)} of {out_of}" if position and out_of else None),
        average=f"{average:.1f}" if isinstance(average, int | float) else None,
    )


def _span(name: str, start: date, end: date) -> DateSpan:
    return DateSpan(name=name, start_date=start, end_date=end)


def overview(db: Session, user: User, mine: MyStudent) -> ChildOverview:
    company_id = user.company_id
    student = mine.student
    found = sections(db, company_id)
    placed = _classes(db, company_id, [student.id])
    day = company_today(db, company_id)

    today = _today_mark(db, company_id, student.id, day) if found.attendance else None

    fees = None
    if found.fees and mine.sees_fees:
        data = child_fees(db, company_id, mine)
        fees = FeesBrief(
            currency=data.currency,
            balance=data.balance,
            overdue=data.overdue,
            pay_online=data.pay_online,
        )

    latest = None
    if found.reports:
        row = _published_reports(db, company_id, student.id).first()
        if row is not None:
            latest = _report_brief(*row)

    running, later = closure_services.upcoming(db, company_id, day, limit=1)
    nxt = running or (later[0] if later else None)
    term = _term_on(db, company_id, day)

    query = announcement_services.family_query(db, user, [student.id], company_id)
    notes = (
        [announcement_services.brief(r) for r in query.limit(3).all()]
        if query is not None
        else []
    )
    return ChildOverview(
        child=_child(mine, placed, found.fees),
        today=today,
        fees=fees,
        latest_report=latest,
        next_closure=_span(nxt.name, nxt.start_date, nxt.end_date) if nxt else None,
        current_term=_span(
            f"{term.name}, {term.academic_year.name}", term.start_date, term.end_date
        )
        if term
        else None,
        announcements=notes,
    )


# ── Attendance ────────────────────────────────────────────────────────────────


def _not_offered(what: str) -> HTTPException:
    return HTTPException(
        status.HTTP_404_NOT_FOUND, f"The school doesn't use the portal's {what}."
    )


def _term_lessons(db: Session, company_id: UUID, student_id: UUID) -> dict:
    """This term's lessons for the family: per subject and the ones missed.
    Shown when the school takes lesson registers (or the term has any)."""
    from api.v1.attendance.services.lesson_reports import student_lessons

    term = _term_on(db, company_id, company_today(db, company_id))
    if term is None:
        return {}
    in_use, subjects, missed = student_lessons(
        db, company_id=company_id, student_id=student_id, term=term
    )
    if not in_use:
        return {}
    return {
        "lessons_in_use": True,
        "lessons_term": term.name,
        "lesson_subjects": [
            LessonSubject(
                subject=s.subject,
                missed=s.counts.absent,
                late=s.counts.late,
                excused=s.counts.excused,
                marked=s.counts.total,
            )
            for s in subjects
        ],
        "missed_lessons": [
            MissedLessonOut(
                date=m.date,
                period=m.period,
                start_time=m.start_time,
                subject=m.subject,
                status=m.status.value,
                minutes_late=m.minutes_late,
                reason=m.reason,
            )
            for m in missed
        ],
    }


def child_attendance(db: Session, user: User, mine: MyStudent) -> ChildAttendance:
    from api.v1.attendance.services.summaries import student_summary

    company_id = user.company_id
    if not sections(db, company_id).attendance:
        raise _not_offered("attendance page")
    try:
        summary = student_summary(
            db, company_id=company_id, student_id=mine.student.id, academic_year_id=None
        )
    except HTTPException:
        # No current academic year: nothing to show yet.
        return ChildAttendance(
            academic_year=None, terms=[], counts=AttendanceCounts(), rate=None, days=[]
        )

    def counts(c) -> AttendanceCounts:
        return AttendanceCounts(
            present=c.present, absent=c.absent, late=c.late, excused=c.excused
        )

    terms = [
        AttendanceTerm(
            id=t.term.id, name=t.term.name, counts=counts(t.counts), rate=t.rate
        )
        for t in summary.terms
    ]
    term_of: dict[UUID, UUID] = {}
    reg_ids = [d.register_id for d in summary.days]
    if reg_ids:
        term_of = {
            rid: tid
            for rid, tid in db.query(AttRegister.id, AttRegister.term_id)
            .filter(AttRegister.id.in_(reg_ids))
            .all()
        }
    lessons = _term_lessons(db, company_id, mine.student.id)
    return ChildAttendance(
        **lessons,
        academic_year=summary.academic_year.name,
        terms=terms,
        counts=counts(summary.counts),
        rate=summary.rate,
        days=[
            AttendanceDay(
                date=d.date,
                status=d.status.value,
                minutes_late=d.minutes_late,
                reason=d.reason,
                term_id=term_of.get(d.register_id),
            )
            for d in summary.days
        ],
    )


# ── Report cards ──────────────────────────────────────────────────────────────


def child_reports(db: Session, user: User, mine: MyStudent) -> list[ReportBrief]:
    if not sections(db, user.company_id).reports:
        raise _not_offered("report cards")
    return [
        _report_brief(report, rs)
        for report, rs in _published_reports(db, user.company_id, mine.student.id).all()
    ]


def report_card_ctx(db: Session, user: User, mine: MyStudent, report_id: UUID) -> dict:
    """The frozen card of a published report set, through the student."""
    from api.v1.exams.report_contexts import card_pdf_ctx

    if not sections(db, user.company_id).reports:
        raise _not_offered("report cards")
    row = (
        _published_reports(db, user.company_id, mine.student.id)
        .filter(ExmStudentReport.id == report_id)
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report card not found.")
    report, rs = row
    ctx = card_pdf_ctx(db, company_id=user.company_id, rs=rs, reports=[report])
    if not ctx["cards"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report card not found.")
    ctx["filename"] = f"report-card-{mine.student.full_name}-{rs.term.name}"
    return ctx


# ── Fees ──────────────────────────────────────────────────────────────────────


def child_fees(db: Session, company_id: UUID, mine: MyStudent) -> ChildFees:
    from api.v1.fees.services.students import student_fees

    data = student_fees(db, mine.student.id, company_id=company_id)
    bills = []
    for b in data.bills:
        if b.state in ("draft", "cancelled"):
            continue
        if b.term is not None and b.academic_year is not None:
            when = f"{b.term.name} {b.academic_year.name}"
        else:
            when = ""
        what = "Extra bill" if b.kind.value == "extra" else "School fees"
        bills.append(
            FeeBillOut(
                id=b.id,
                number=b.number,
                description=f"{what}, {when}" if when else what,
                date=b.date,
                due_date=b.due_date,
                total=b.total,
                paid=b.paid,
                balance=b.balance,
                status=b.state,
                overdue=b.overdue,
            )
        )
    receipts = [
        FeeReceiptOut(
            id=r.id,
            number=r.number,
            date=r.date,
            amount=r.amount,
            method=r.journal.name if r.journal else None,
            voided=r.status.value == "void",
        )
        for r in data.receipts
    ]
    return ChildFees(
        currency=data.currency,
        billed=data.billed,
        paid=data.paid,
        balance=data.balance,
        overdue=data.overdue,
        bills=bills,
        receipts=receipts,
        credit_held=data.credit_held,
        pay_online=_pay_online(db, company_id),
    )


def _pay_online(db: Session, company_id: UUID) -> bool:
    from api.v1.fees.online import online_available

    return online_available(db, company_id)


def fees_page(db: Session, user: User, mine: MyStudent) -> ChildFees:
    if not sections(db, user.company_id).fees:
        raise _not_offered("fees page")
    return child_fees(db, user.company_id, mine)


def bill_pdf_ctx(db: Session, user: User, mine: MyStudent, bill_id: UUID) -> dict:
    from api.v1.accounting.report_contexts import invoice_pdf_ctx
    from api.v1.fees.models import BillStatus, FeeBill

    if not sections(db, user.company_id).fees:
        raise _not_offered("fees page")
    bill = (
        db.query(FeeBill)
        .filter(
            FeeBill.id == bill_id,
            FeeBill.company_id == user.company_id,
            FeeBill.student_id == mine.student.id,
            FeeBill.status == BillStatus.posted,
        )
        .first()
    )
    if bill is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bill not found.")
    return invoice_pdf_ctx(db, company_id=user.company_id, invoice_id=bill.invoice_id)


def receipt_pdf_ctx(db: Session, user: User, mine: MyStudent, receipt_id: UUID) -> dict:
    from api.v1.fees.models import FeeReceipt
    from api.v1.fees.report_contexts import receipt_ctx

    if not sections(db, user.company_id).fees:
        raise _not_offered("fees page")
    receipt = (
        db.query(FeeReceipt)
        .filter(
            FeeReceipt.id == receipt_id,
            FeeReceipt.company_id == user.company_id,
            FeeReceipt.student_id == mine.student.id,
        )
        .first()
    )
    if receipt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Receipt not found.")
    return receipt_ctx(db, receipt, company_id=user.company_id)


def statement_pdf_ctx(db: Session, user: User, mine: MyStudent) -> dict:
    from api.v1.fees.report_contexts import student_statement_ctx

    if not sections(db, user.company_id).fees:
        raise _not_offered("fees page")
    return student_statement_ctx(db, mine.student, company_id=user.company_id)


# ── Timetable ─────────────────────────────────────────────────────────────────


def child_timetable(db: Session, user: User, mine: MyStudent) -> ChildTimetable:
    company_id = user.company_id
    day = company_today(db, company_id)
    term = _term_on(db, company_id, day)
    periods = (
        db.query(SchPeriod)
        .filter(SchPeriod.company_id == company_id, SchPeriod.is_active.is_(True))
        .order_by(SchPeriod.sequence, SchPeriod.start_time)
        .all()
    )
    period_out = [
        TimetablePeriod(
            id=p.id,
            name=p.name,
            start_time=p.start_time.strftime("%H:%M"),
            end_time=p.end_time.strftime("%H:%M"),
            is_break=p.is_break,
        )
        for p in periods
    ]
    empty = ChildTimetable(
        term=None, class_name=None, weekdays=[], periods=period_out, cells=[]
    )
    if term is None:
        empty.note = "There is no current term."
        return empty
    term_label = f"{term.name}, {term.academic_year.name}"
    cls = (
        db.query(SchClass)
        .join(SchEnrollment, SchEnrollment.class_id == SchClass.id)
        .filter(
            SchEnrollment.student_id == mine.student.id,
            SchEnrollment.status == EnrollmentStatus.active,
            SchClass.academic_year_id == term.academic_year_id,
        )
        .first()
    )
    if cls is None:
        empty.term = term_label
        empty.note = f"{mine.student.first_name} is not in a class this year."
        return empty
    view = timetable_services.get_timetable(
        db, company_id=company_id, term_id=term.id, class_id=cls.id
    )
    # A grid still being drawn is not shown: only once the school has
    # published the term's timetable.
    if not view.calendar_published:
        return ChildTimetable(
            term=term_label,
            class_name=cls.name,
            weekdays=view.school_days,
            periods=period_out,
            cells=[],
            note="The school hasn't published this term's timetable yet.",
        )
    return ChildTimetable(
        term=term_label,
        class_name=cls.name,
        weekdays=view.school_days,
        periods=period_out,
        cells=[
            TimetableCell(
                weekday=s.weekday,
                period_id=s.period_id,
                subject=s.subject_name,
                teacher=s.teacher_name,
                room=s.room,
            )
            for s in view.slots
        ],
    )


# ── Exam timetables ───────────────────────────────────────────────────────────


def child_exams(db: Session, user: User, mine: MyStudent) -> list[FamilyExamTimetable]:
    """The published exam timetables of the child's class this year, with
    their own sittings (electives only for subjects they take)."""
    from api.v1.exams.services import timetables as exam_timetables

    company_id = user.company_id
    if not sections(db, company_id).exams:
        raise _not_offered("Exam timetables")
    placed = _classes(db, company_id, [mine.student.id])
    cls, _ = placed.get(mine.student.id, (None, None))
    if cls is None:
        return []
    out = []
    for tt in exam_timetables.family_timetables(
        db, company_id=company_id, student_id=mine.student.id, class_ids=[cls.id]
    ):
        mine_sittings = exam_timetables.family_sittings(
            db, tt, student_id=mine.student.id, class_ids=[cls.id]
        )
        if not mine_sittings:
            continue
        out.append(
            FamilyExamTimetable(
                id=tt.id,
                name=tt.name,
                term=f"{tt.term.name}, {tt.term.academic_year.name}",
                start_date=tt.start_date,
                end_date=tt.end_date,
                sittings=[
                    FamilyExamSitting(
                        date=s.date,
                        start_time=exam_timetables.hm(s.start_time),
                        end_time=exam_timetables.hm(s.end_time),
                        subject=s.subject.name,
                        paper=s.paper,
                        room=c.room.name if c.room is not None else None,
                    )
                    for s, c in mine_sittings
                ],
            )
        )
    return out


# ── Term dates ────────────────────────────────────────────────────────────────


def term_dates(db: Session, user: User) -> TermDates:
    data = school_term_dates(db, user.company_id)

    def spans(rows) -> list[DateSpan]:
        return [
            DateSpan(
                name=r["name"],
                start_date=date.fromisoformat(r["start_date"]),
                end_date=date.fromisoformat(r["end_date"]),
            )
            for r in rows
        ]

    return TermDates(
        academic_year=data["year"],
        terms=spans(data["terms"]),
        closures=spans(data["closures"]),
    )


# ── Announcements ─────────────────────────────────────────────────────────────


def announcements_query(db: Session, user: User):
    ids = [m.student.id for m in my_students(db, user)]
    return announcement_services.family_query(db, user, ids, user.company_id)
