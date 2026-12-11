"""Calendar month definitions used to plan study scheduling (config)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import DateMonth
from ..schemas import DateMonthCreate, DateMonthUpdate
from ._scope import get_or_404, scoped


def list_date_months(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[DateMonth]:
    query = scoped(db, DateMonth, company_id)
    if not include_inactive:
        query = query.filter(DateMonth.is_active.is_(True))
    return query.order_by(DateMonth.start_date).all()


def get_date_month(db: Session, month_id: UUID, *, company_id: UUID) -> DateMonth:
    return get_or_404(db, DateMonth, month_id, company_id, label="Date month")


def create_date_month(
    db: Session, data: DateMonthCreate, *, company_id: UUID
) -> DateMonth:
    record = DateMonth(company_id=company_id, **data.model_dump())
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_date_month(
    db: Session, month_id: UUID, data: DateMonthUpdate, *, company_id: UUID
) -> DateMonth:
    record = get_date_month(db, month_id, company_id=company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_date_month(db: Session, month_id: UUID, *, company_id: UUID) -> None:
    record = get_date_month(db, month_id, company_id=company_id)
    db.delete(record)
    safe_commit(db)
