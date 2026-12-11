"""Report cards to guardians: email each student's card (PDF) to their
guardians when a class's term reports are published.

Only when an administrator has "Report cards to guardians" switched on
(``core.email_settings.EXAMS_REPORT_CARDS``). Each guardian contact with an
email address gets the card, one email per address (two guardians sharing
an address get one). A report's ``emailed_at`` is stamped when its card has
gone and never cleared, so a card is emailed at most once; "Email report
cards" later sends only the ones that have not gone (a guardian added since,
say). Rendering and sending run in the Celery task
``app.tasks.exams.email_report_cards``.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from api.v1.school.models import SchGuardianLink
from core.email_settings import EXAMS_REPORT_CARDS, email_enabled

from ..models import ExmReportSet, ExmStudentReport, ReportStatus
from ..schemas import EmailResult
from .common import post_note

_log = logging.getLogger(__name__)


def guardian_addresses(
    db: Session, student_ids: list[UUID]
) -> dict[UUID, dict[str, tuple[str, list[str]]]]:
    """student → {address (lower-cased): (address, [guardian names])}."""
    out: dict[UUID, dict[str, tuple[str, list[str]]]] = {}
    if not student_ids:
        return out
    links = (
        db.query(SchGuardianLink.student_id, Partner.name, Partner.email)
        .join(Partner, Partner.id == SchGuardianLink.partner_id)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            Partner.is_active.is_(True),
            Partner.email.isnot(None),
        )
        .order_by(SchGuardianLink.is_primary.desc(), func.lower(Partner.name))
        .all()
    )
    for student_id, name, email in links:
        address = (email or "").strip()
        if not address:
            continue
        entry = out.setdefault(student_id, {}).setdefault(
            address.lower(), (address, [])
        )
        if name and name not in entry[1]:
            entry[1].append(name)
    return out


def _pending(db: Session, rs: ExmReportSet) -> list[ExmStudentReport]:
    return (
        db.query(ExmStudentReport)
        .filter(
            ExmStudentReport.report_set_id == rs.id,
            ExmStudentReport.snapshot.isnot(None),
            ExmStudentReport.emailed_at.is_(None),
        )
        .all()
    )


def queue_report_cards(
    db: Session, rs: ExmReportSet, *, company_id: UUID
) -> EmailResult:
    """Queue the cards of a published set that have not been emailed. Notes
    on the set the students with no guardian address."""
    if rs.status != ReportStatus.published or not email_enabled(
        EXAMS_REPORT_CARDS, company_id, db=db
    ):
        return EmailResult(queued=0, no_address=0)
    pending = _pending(db, rs)
    addresses = guardian_addresses(db, [r.student_id for r in pending])
    with_address = [r for r in pending if addresses.get(r.student_id)]
    without = [r for r in pending if not addresses.get(r.student_id)]
    if without:
        names = ", ".join(sorted(r.student.full_name for r in without))
        post_note(
            db,
            res_model=ExmReportSet.__chatter_model__,
            res_id=rs.id,
            company_id=company_id,
            actor_id=None,
            body=f"No guardian email address for: {names}.",
        )
    if with_address:
        from tasks.exams import email_report_cards

        email_report_cards.delay([str(r.id) for r in with_address], str(company_id))
    return EmailResult(queued=len(with_address), no_address=len(without))


def card_email(*, student: str, term: str, school: str, guardians: list[str]) -> str:
    """The email body. Every value is escaped: names are typed by people."""
    e = html.escape
    greeting = " and ".join(e(n) for n in guardians if n) or "parent or guardian"
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <p>Dear {greeting},</p>
      <p>Please find attached the report card of <strong>{e(student)}</strong>
      for {e(term)}.</p>
      <p>If you have any questions, please contact {e(school)}.</p>
      <p>{e(school)}</p>
    </div>
    """


def send_report_cards(db: Session, report_ids: list[UUID], company_id: UUID) -> int:
    """Render and email each card; stamp each report once its emails are
    sent. Returns how many students' cards went. Runs in the worker."""
    from core.mail_engines import send_email
    from core.report_engine import render_pdf

    from ..report_contexts import card_pdf_ctx

    if not email_enabled(EXAMS_REPORT_CARDS, company_id, db=db):
        return 0
    company = db.get(Company, company_id)
    school = (company.company_name if company else None) or "the school"
    sent_by_set: dict[UUID, list[str]] = {}
    for report_id in report_ids:
        report = (
            db.query(ExmStudentReport)
            .filter(
                ExmStudentReport.id == report_id,
                ExmStudentReport.company_id == company_id,
                ExmStudentReport.emailed_at.is_(None),
                ExmStudentReport.snapshot.isnot(None),
            )
            # Only the report row: its eager-loaded relations are outer joins.
            .with_for_update(of=ExmStudentReport)
            .first()
        )
        if report is None:
            db.rollback()
            continue
        rs = report.report_set
        to = guardian_addresses(db, [report.student_id]).get(report.student_id)
        if not to:
            db.rollback()
            continue
        try:
            pdf = render_pdf(
                "exams/report_card.html",
                card_pdf_ctx(db, company_id=company_id, rs=rs, reports=[report]),
            )
            name = report.student.full_name
            term = f"{rs.term.name} {rs.term.academic_year.name}"
            slug = re.sub(
                r"[^a-z0-9]+", "-", f"report-card-{name}-{rs.term.name}".lower()
            )
            for address, guardian_names in to.values():
                send_email(
                    to=address,
                    subject=" ".join(f"{name}: report card for {term}".split()),
                    html_body=card_email(
                        student=name, term=term, school=school, guardians=guardian_names
                    ),
                    attachments=[
                        {"filename": f"{slug.strip('-')}.pdf", "content": list(pdf)}
                    ],
                )
            report.emailed_at = datetime.now(UTC)
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("exams: report card %s not emailed", report_id)
            continue
        sent_by_set.setdefault(rs.id, []).append(name)
    for set_id, names in sent_by_set.items():
        n = len(names)
        post_note(
            db,
            res_model=ExmReportSet.__chatter_model__,
            res_id=set_id,
            company_id=company_id,
            actor_id=None,
            body=(
                f"Report cards emailed to the guardians of {n} "
                f"student{'s' if n != 1 else ''}: {', '.join(sorted(names))}."
            ),
        )
    return sum(len(v) for v in sent_by_set.values())
