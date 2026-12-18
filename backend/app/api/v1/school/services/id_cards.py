"""Student ID cards (PDF, ``templates/reports/school/id_cards.html``).

A card is credit-card size (85.6 × 54 mm): the school's logo, name and
motto, the student's photo (or initials), name, student number, class and
year, "Valid until" the year's last day, and a QR code of the student number.
One card prints on a page of its own size; a class prints on A4 sheets of
ten with cut lines.
"""

from __future__ import annotations

import base64
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.report_engine import fetch_logo_as_base64, render_pdf
from core.validators import company_today

from ..models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchSettings,
    SchStudent,
)
from .common import current_year, get_or_404, unprocessable
from .photos import card_photo

TEMPLATE = "school/id_cards.html"


def qr_svg(text: str) -> str:
    """A QR code of ``text`` as an SVG data URI (reportlab, no new
    dependency). Error correction M survives a scuffed card."""
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing

    widget = QrCodeWidget(text, barLevel="M", barBorder=1)
    x1, y1, x2, y2 = widget.getBounds()
    size = 100.0
    drawing = Drawing(
        size,
        size,
        transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0],
    )
    drawing.add(widget)
    svg = renderSVG.drawToString(drawing)
    if isinstance(svg, str):
        svg = svg.encode("utf-8")
    return "data:image/svg+xml;base64," + base64.b64encode(svg).decode("ascii")


def _initials(student: SchStudent) -> str:
    return "".join(p[0] for p in (student.first_name, student.last_name) if p).upper()


def _school(db: Session, company_id: UUID) -> dict:
    company = db.query(Company).filter(Company.id == company_id).first()
    profile = db.query(SchSettings).filter(SchSettings.company_id == company_id).first()
    return {
        "name": (company.company_name if company else None) or "School",
        "logo_b64": fetch_logo_as_base64(company.logo) if company else None,
        "primary_color": (company.primary_color if company else None) or "#ef5425",
        "date_format": (company.date_format if company else None) or "MM/DD/YYYY",
        "timezone": company.timezone if company else None,
        "motto": profile.motto if profile else None,
        "phone": getattr(company, "phone", None) if company else None,
    }


def _card(
    student: SchStudent, cls: SchClass | None, year: SchAcademicYear | None
) -> dict:
    return {
        "name": student.full_name,
        "number": student.student_number,
        "initials": _initials(student),
        "photo": card_photo(student),
        "class_name": cls.name if cls else None,
        "year": year.name if year else None,
        "valid_until": year.end_date if year else None,
        "qr": qr_svg(student.student_number),
    }


def _class_now(db: Session, student: SchStudent) -> SchClass | None:
    """The student's class this year (the current year, else their latest)."""
    q = (
        db.query(SchEnrollment)
        .join(SchAcademicYear, SchAcademicYear.id == SchEnrollment.academic_year_id)
        .filter(
            SchEnrollment.student_id == student.id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .order_by(SchAcademicYear.start_date.desc())
    )
    year = current_year(db, student.company_id)
    if year is not None:
        enr = q.filter(SchEnrollment.academic_year_id == year.id).first()
        if enr is not None:
            return enr.school_class
    enr = q.first()
    return enr.school_class if enr else None


def _render(db: Session, company_id: UUID, cards: list[dict], *, sheet: bool) -> bytes:
    return render_pdf(
        TEMPLATE,
        {
            "company": _school(db, company_id),
            "report": {"print_date": company_today(db, company_id)},
            "cards": cards,
            "sheet": sheet,
        },
    )


def student_card_pdf(
    db: Session, student_id: UUID, *, company_id: UUID
) -> tuple[bytes, str]:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    cls = _class_now(db, student)
    year = cls.academic_year if cls else current_year(db, company_id)
    pdf = _render(db, company_id, [_card(student, cls, year)], sheet=False)
    return pdf, f"id-card-{student.student_number}.pdf"


def class_cards_pdf(
    db: Session, class_id: UUID, *, company_id: UUID
) -> tuple[bytes, str]:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    students = (
        db.query(SchStudent)
        .join(SchEnrollment, SchEnrollment.student_id == SchStudent.id)
        .filter(
            SchEnrollment.class_id == cls.id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .order_by(func.lower(SchStudent.last_name), func.lower(SchStudent.first_name))
        .all()
    )
    if not students:
        raise unprocessable(f"{cls.name} has no students to print cards for.")
    cards = [_card(s, cls, cls.academic_year) for s in students]
    return _render(db, company_id, cards, sheet=True), f"id-cards-{cls.name}.pdf"
