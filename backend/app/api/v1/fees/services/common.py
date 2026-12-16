"""Helpers every fees service uses: money rounding, tenant-scoped lookups,
the company's currency and today, the settings row, a bill's state and the
labels messages and audit notes print."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice, InvoiceStatus
from api.v1.company.models import Company
from api.v1.school.models import SchGuardianLink, SchStudent
from api.v1.school.services.common import (  # noqa: F401
    get_or_404,
    get_or_422,
    post_note,
)
from api.v1.users.models import User
from core.report_engine import _filter_format_date
from core.validators import company_today

from ..models import BillStatus, FeeBill, FeeSettings
from ..schemas import Ref, StudentRef

APP = "fees"
STUDENT_RES_MODEL = SchStudent.__chatter_model__

TWO_DP = Decimal("0.01")
ZERO = Decimal("0")
#: Less than half a cent left on a bill is nothing owed.
HALF_CENT = Decimal("0.005")

BILL_STATE_LABELS = {
    "draft": "Draft",
    "unpaid": "Unpaid",
    "partly_paid": "Partly paid",
    "paid": "Paid",
    "cancelled": "Cancelled",
}
DISCOUNT_KIND_LABELS = {"percent": "Percent", "fixed": "Fixed amount"}


def q2(value: Decimal | float | int | None) -> Decimal:
    """Money to the cent, half up."""
    if value is None:
        return ZERO.quantize(TWO_DP)
    return Decimal(str(value)).quantize(TWO_DP, rounding=ROUND_HALF_UP)


def f2(value: Decimal | float | int | None) -> float:
    return float(q2(value))


def fmt_money(value: Decimal | float | int | None, currency: str = "") -> str:
    text = f"{q2(value):,.2f}"
    return f"{currency} {text}".strip()


def fmt_day(value: date | None, company: Company | None = None) -> str:
    """A day as the company writes dates on its screens (CB-04)."""
    if value is None:
        return "—"
    fmt = (company.date_format if company else None) or "MM/DD/YYYY"
    return _filter_format_date(value, fmt, company.timezone if company else None)


def today(db: Session, company_id: UUID) -> date:
    return company_today(db, company_id)


def currency(db: Session, company_id: UUID) -> str:
    company = db.get(Company, company_id)
    return ((company.default_currency if company else None) or "USD").upper()


def school_name(db: Session, company_id: UUID) -> str:
    company = db.get(Company, company_id)
    return (company.company_name if company else None) or "the school"


def forbidden(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def unprocessable(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


def ref(obj, name: str | None = None) -> Ref | None:
    if obj is None:
        return None
    return Ref(id=obj.id, name=name if name is not None else obj.name)


def student_ref(student: SchStudent) -> StudentRef:
    return StudentRef(
        id=student.id,
        student_number=student.student_number,
        full_name=student.full_name,
    )


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    if profile is not None and getattr(profile, "full_name", None):
        return profile.full_name
    return user.email


def get_settings_row(db: Session, company_id: UUID) -> FeeSettings:
    """The company's settings, created with the defaults on first read."""
    row = db.query(FeeSettings).filter(FeeSettings.company_id == company_id).first()
    if row is None:
        row = FeeSettings(company_id=company_id)
        db.add(row)
        db.flush()
    return row


def primary_guardian(db: Session, student_id: UUID) -> SchGuardianLink | None:
    return (
        db.query(SchGuardianLink)
        .filter(
            SchGuardianLink.student_id == student_id,
            SchGuardianLink.is_primary.is_(True),
        )
        .first()
    )


# ── A bill's state ────────────────────────────────────────────────────────────


def bill_balance(bill: FeeBill) -> Decimal:
    """What is still owed on a bill (0 unless posted)."""
    inv: Invoice = bill.invoice
    if bill.status != BillStatus.posted or inv is None:
        return ZERO
    residual = Decimal(inv.amount_residual or 0)
    return ZERO if residual < HALF_CENT else q2(residual)


def bill_total(bill: FeeBill) -> Decimal:
    return q2(bill.invoice.amount_total if bill.invoice is not None else 0)


def bill_state(bill: FeeBill) -> str:
    if bill.status == BillStatus.draft:
        return "draft"
    if bill.status == BillStatus.cancelled:
        return "cancelled"
    balance = bill_balance(bill)
    inv = bill.invoice
    if balance == ZERO or (inv is not None and inv.status == InvoiceStatus.paid):
        return "paid"
    if balance < bill_total(bill):
        return "partly_paid"
    return "unpaid"


def bill_number(bill: FeeBill) -> str:
    inv = bill.invoice
    if inv is None or not inv.number or inv.number == "/":
        return "Draft"
    return inv.number


def is_overdue(bill: FeeBill, on: date) -> bool:
    inv = bill.invoice
    return (
        bill.status == BillStatus.posted
        and inv is not None
        and inv.due_date is not None
        and inv.due_date < on
        and bill_balance(bill) > ZERO
    )


def student_balance(db: Session, student_id: UUID, *, company_id: UUID) -> Decimal:
    bills = (
        db.query(FeeBill)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.student_id == student_id,
            FeeBill.status == BillStatus.posted,
        )
        .all()
    )
    return sum((bill_balance(b) for b in bills), ZERO)
