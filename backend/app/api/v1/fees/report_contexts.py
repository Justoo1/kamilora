"""Context builders for Fees PDFs (``templates/reports/fees``): the receipt,
the statements of a student and of a guardian, and the outstanding and
collections reports. A bill prints as accounting's own invoice PDF."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from api.v1.school.models import SchSettings, SchStudent
from core.report_engine import fetch_logo_as_base64

from .models import FeeReceipt
from .schemas import CollectionsReport, OutstandingReport
from .services.common import ZERO, currency, today
from .services.payments import receipt_out
from .services.reports import statement
from .services.students import guardian_students


def company_ctx(db: Session, company_id: UUID) -> dict:
    """The school letterhead: the company, with the school profile's motto
    and code (as on exams' report cards)."""
    company = db.query(Company).filter(Company.id == company_id).first()
    profile = db.query(SchSettings).filter(SchSettings.company_id == company_id).first()
    base: dict = {
        "name": "School",
        "address": "",
        "tax_id": None,
        "logo_b64": None,
        "primary_color": "#ef5425",
        "date_format": "MM/DD/YYYY",
        "timezone": None,
        "currency": "USD",
        "phone": None,
        "email": None,
    }
    if company is not None:
        parts = [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ]
        base.update(
            name=company.company_name or "School",
            address=", ".join(p for p in parts if p),
            tax_id=company.tax_id,
            logo_b64=fetch_logo_as_base64(company.logo),
            primary_color=company.primary_color or "#ef5425",
            date_format=company.date_format or "MM/DD/YYYY",
            timezone=company.timezone,
            currency=company.default_currency or "USD",
            phone=getattr(company, "phone", None),
            email=getattr(company, "email", None),
        )
    base["motto"] = profile.motto if profile else None
    base["school_code"] = profile.school_code if profile else None
    return base


def _range_label(date_from: date | None, date_to: date | None, fmt) -> str:
    if date_from and date_to:
        return f"{fmt(date_from)} to {fmt(date_to)}"
    if date_from:
        return f"From {fmt(date_from)}"
    if date_to:
        return f"Up to {fmt(date_to)}"
    return "All bills and payments"


def _fmt(company: dict):
    from core.report_engine import _filter_format_date

    return lambda d: _filter_format_date(d, company.get("date_format") or "MM/DD/YYYY")


def receipt_ctx(db: Session, receipt: FeeReceipt, *, company_id: UUID) -> dict:
    out = receipt_out(db, receipt, company_id=company_id)
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": f"Receipt {out.number}",
            "subtitle": f"{out.student.full_name} ({out.student.student_number})",
            "print_date": today(db, company_id),
        },
        "receipt": out,
        "currency": out.currency,
        "void": out.status.value == "void",
    }


def student_statement_ctx(
    db: Session,
    student: SchStudent,
    *,
    company_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    company = company_ctx(db, company_id)
    st = statement(
        db, student, company_id=company_id, date_from=date_from, date_to=date_to
    )
    return {
        "company": company,
        "report": {
            "title": "Fees statement",
            "subtitle": (
                f"{student.full_name} ({student.student_number}) — "
                + _range_label(date_from, date_to, _fmt(company))
            ),
            "print_date": today(db, company_id),
        },
        "statement": st,
        "show_opening": date_from is not None,
        "currency": currency(db, company_id),
    }


def guardian_statement_ctx(
    db: Session,
    partner: Partner,
    *,
    company_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """Every child billed to this guardian, one section each, then the total
    across them."""
    company = company_ctx(db, company_id)
    students = guardian_students(db, partner.id, company_id=company_id)
    sections = [
        statement(
            db,
            s,
            company_id=company_id,
            date_from=date_from,
            date_to=date_to,
            partner_id=partner.id,
        )
        for s in students
    ]
    return {
        "company": company,
        "report": {
            "title": "Fees statement",
            "subtitle": (
                f"{partner.name} — " + _range_label(date_from, date_to, _fmt(company))
            ),
            "print_date": today(db, company_id),
        },
        "guardian": partner,
        "sections": sections,
        "show_opening": date_from is not None,
        "opening": sum((s.opening for s in sections), ZERO),
        "charges": sum((s.charges for s in sections), ZERO),
        "payments": sum((s.payments for s in sections), ZERO),
        "closing": sum((s.closing for s in sections), ZERO),
        "currency": currency(db, company_id),
    }


def outstanding_ctx(
    db: Session, report: OutstandingReport, *, company_id: UUID, subtitle: str = ""
) -> dict:
    company = company_ctx(db, company_id)
    return {
        "company": company,
        "report": {
            "title": "Outstanding fees",
            "subtitle": " — ".join(
                p for p in (f"As of {_fmt(company)(report.as_of)}", subtitle) if p
            ),
            "print_date": today(db, company_id),
            "landscape": True,
        },
        "data": report,
        "currency": report.currency,
    }


def collections_ctx(
    db: Session, report: CollectionsReport, *, company_id: UUID, subtitle: str = ""
) -> dict:
    company = company_ctx(db, company_id)
    fmt = _fmt(company)
    return {
        "company": company,
        "report": {
            "title": "Fee collections",
            "subtitle": " — ".join(
                p
                for p in (f"{fmt(report.date_from)} to {fmt(report.date_to)}", subtitle)
                if p
            ),
            "print_date": today(db, company_id),
        },
        "data": report,
        "currency": report.currency,
    }
