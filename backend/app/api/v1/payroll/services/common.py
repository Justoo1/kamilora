"""Helpers every payroll service uses: lookups scoped to the company,
errors, the audit trail, money formatting and names."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.company.models import Company
from api.v1.hr.models import Employee
from api.v1.users.models import User
from core.validators import company_today, field_error  # noqa: F401

from ..calculation import q2
from ..models import PaymentMethod, RunState
from ..schemas import Ref

PAYMENT_METHOD_LABELS = {
    PaymentMethod.bank: "Bank",
    PaymentMethod.mobile_money: "Mobile money",
    PaymentMethod.cash: "Cash",
}
RUN_STATE_LABELS = {
    RunState.draft: "Draft",
    RunState.posted: "Posted",
    RunState.paid: "Paid",
    RunState.cancelled: "Cancelled",
}


def today(db: Session, company_id: UUID) -> date:
    return company_today(db, company_id)


def company_currency(db: Session, company_id: UUID) -> str:
    """The company's currency code; payroll is Ghanaian, so GHS by default."""
    company = db.get(Company, company_id)
    return ((company.default_currency if company else None) or "GHS").upper()


def get_or_404(db: Session, model, record_id: UUID, *, company_id: UUID, label: str):
    row = (
        db.query(model)
        .filter(model.id == record_id, model.company_id == company_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found."
        )
    return row


def get_or_422(
    db: Session, model, record_id: UUID, *, company_id: UUID, label: str, field: str
):
    """A linked record named in a request body: missing is the caller's input
    error, filed under the field that named it."""
    row = (
        db.query(model)
        .filter(model.id == record_id, model.company_id == company_id)
        .first()
    )
    if row is None:
        raise field_error(field, f"{label} not found.")
    return row


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def fields_error(problems: dict[str, str]) -> HTTPException:
    """A 422 naming several fields at once (CB-18)."""
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"message": " ".join(problems.values()), "fields": problems},
    )


def post_note(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    actor_id: UUID | None,
    body: str,
) -> None:
    """A system audit entry on a record's thread (undeletable, CB-26).
    ``post_message`` commits, so this also saves the change before it."""
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
        is_system=True,
    )


def money(value: Decimal | float | None) -> str:
    """1,234.50 — money as the audit trail and messages print it."""
    if value is None:
        return "—"
    return f"{q2(Decimal(str(value))):,.2f}"


def rate_text(value: Decimal | float | None) -> str:
    """5.5%, 13%: a rate without padded zeros."""
    if value is None:
        return "—"
    d = Decimal(str(value)).quantize(Decimal("0.01"))
    return f"{format(d.normalize(), 'f')}%"


def as_float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def month_label(value: date | None) -> str:
    return f"{value:%B %Y}" if value else "—"


def day_label(value: date | None) -> str:
    return f"{value.day} {value:%b %Y}" if value else "—"


def employee_name(emp: Employee | None) -> str:
    if emp is None:
        return "—"
    first = (emp.first_name or "").strip()
    return f"{first} {emp.last_name or ''}".strip() or "—"


def employee_ref(emp: Employee) -> Ref:
    return Ref(id=emp.id, name=employee_name(emp))


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    if profile is not None and getattr(profile, "full_name", None):
        return profile.full_name
    return user.email


def user_ref(user: User | None) -> Ref | None:
    name = user_name(user)
    return Ref(id=user.id, name=name) if user is not None and name else None


def yes_no(value: bool) -> str:
    return "Yes" if value else "No"
