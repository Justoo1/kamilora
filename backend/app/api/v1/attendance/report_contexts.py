"""Context builders for Attendance PDF reports (``templates/reports/attendance``)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.report_engine import fetch_logo_as_base64

from .services.common import fmt_day, today
from .services.lesson_reports import lessons_missed
from .services.summaries import class_summary


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """Letterhead, scoped to the caller's company (the SOP reports' fields)."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        # Dates print in the company's time zone (core/report_engine.py).
        "timezone": company.timezone,
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def _rate_text(value: float | None) -> str:
    return f"{value:.1f}%" if value is not None else "—"


def class_summary_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    class_id: UUID,
    term_id: UUID | None,
    sort: str | None = None,
) -> dict:
    summary = class_summary(
        db, company_id=company_id, class_id=class_id, term_id=term_id, sort=sort
    )
    term = summary.term
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": f"Attendance summary — {summary.class_name}",
            "subtitle": (
                f"{summary.academic_year.name}, {term.name} "
                f"({fmt_day(term.start_date)} – {fmt_day(term.end_date)})"
            ),
            "print_date": today(db, company_id),
        },
        "summary": summary,
        "overall_rate": _rate_text(summary.rate),
        "students": [
            {
                "number": s.student_number,
                "name": s.full_name,
                "present": s.present,
                "absent": s.absent,
                "late": s.late,
                "excused": s.excused,
                "marked": s.marked,
                "rate": _rate_text(s.rate),
                "left": not s.in_class,
            }
            for s in summary.students
        ],
    }


def _cell(counts) -> str:
    """ "2 / 14": lessons missed (absent) of lessons marked; "—" when none."""
    return f"{counts.absent} / {counts.total}" if counts.total else "—"


def lessons_missed_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    class_id: UUID,
    term_id: UUID | None,
    sort: str | None = None,
) -> dict:
    missed = lessons_missed(
        db, company_id=company_id, class_id=class_id, term_id=term_id, sort=sort
    )
    term = missed.term
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": f"Lessons missed — {missed.class_name}",
            "subtitle": (
                f"{missed.academic_year.name}, {term.name} "
                f"({fmt_day(term.start_date)} – {fmt_day(term.end_date)})"
            ),
            "print_date": today(db, company_id),
            # Wide when the class has many subjects.
            "landscape": len(missed.subjects) > 5,
        },
        "missed": missed,
        "overall_rate": _rate_text(missed.rate),
        "subjects": [
            {
                "name": s.subject,
                "elective": s.is_elective,
                "registers": s.registers,
            }
            for s in missed.subjects
        ],
        "students": [
            {
                "number": s.student_number,
                "name": s.full_name,
                "cells": [_cell(c) for c in s.subjects],
                "absent": s.counts.absent,
                "late": s.counts.late,
                "marked": s.counts.total,
                "rate": _rate_text(s.rate),
                "left": not s.in_class,
            }
            for s in missed.students
        ],
    }
