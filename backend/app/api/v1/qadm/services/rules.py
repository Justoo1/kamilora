"""Small service-layer rules shared by every QADM entity.

``core.validators.check_date_order`` raises ``FieldValueError`` — right for a
pydantic ``model_validator``, but a service has no 422 handler around it, so
an un-wrapped raise is a 500. ``date_order`` here is the service-layer form.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.validators import (
    FieldValueError,
    check_date_order,
    check_not_future,
    company_today,
    field_error,
)


def date_order(
    start: date | datetime | None,
    end: date | datetime | None,
    *,
    start_label: str,
    end_label: str,
    end_field: str,
) -> None:
    """end ≥ start, as a field-level 422 (CB-01). Compares calendar dates,
    so a date due "on the day of" a timestamp is allowed."""
    if isinstance(start, datetime):
        start = start.date()
    if isinstance(end, datetime):
        end = end.date()
    try:
        check_date_order(
            start,
            end,
            start_label=start_label,
            end_label=end_label,
            end_field=end_field,
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc


def not_future(
    db: Session,
    company_id: UUID,
    value: date | datetime | None,
    *,
    label: str,
    field: str,
) -> None:
    """Past-only dates, measured in the company's time zone (CB-02)."""
    check_not_future(
        value, today=company_today(db, company_id), label=label, field=field
    )


def read_only(what: str, state_label: str) -> HTTPException:
    """A locked record refused on the API, not only by hiding buttons (CB-27)."""
    return HTTPException(
        status_code=409,
        detail={
            "code": "record.read_only",
            "message": f"This {what} is {state_label} and can no longer be edited.",
        },
    )
