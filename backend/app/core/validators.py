"""Shared input rules for request schemas and services.

These back the "Common bugs across modules" rules (QA, 2026-10-16) so each
module applies them the same way instead of re-deriving them:

- ``FieldValueError``  — a ValueError that names the field it is about, so a
  model-level validator's message lands under that input (CB-18).
- ``check_date_order`` — end ≥ start, with "<End> must be on or after <Start>." (CB-01).
- ``check_not_future`` / ``company_today`` — past-only dates measured in the
  company's time zone, not the server's (CB-02).
- ``clean_text`` / ``normalize_name`` / ``name_key`` — trim, treat
  whitespace-only as empty, and compare names ignoring case and extra spaces (CB-13).
- ``clean_code`` — letters, digits, ``_`` and ``-`` only, one case (CB-12).
- ``money`` / ``quantity`` / ``count`` — Annotated numeric types with a minimum
  of 0 and a maximum that fits the column, so oversize input is a 422 with a
  plain message instead of a 500 from Postgres (CB-06/07/09).
"""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session


class FieldValueError(ValueError):
    """A validation failure that belongs to one field.

    Raise it from a ``model_validator`` (where pydantic would otherwise report
    the error against the whole form) and the 422 handler files the message
    under ``details.fields[field]``.
    """

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def field_error(field: str, message: str, status_code: int = 422) -> HTTPException:
    """The service-layer equivalent: an HTTPException the frontend's error
    mapper attaches to ``field``. ``raise field_error("end_date", "...")``."""
    return HTTPException(
        status_code=status_code,
        detail={"message": message, "fields": {field: message}},
    )


# ── Dates ────────────────────────────────────────────────────────────────────


def check_date_order(
    start: date | datetime | None,
    end: date | datetime | None,
    *,
    start_label: str,
    end_label: str,
    end_field: str,
    strict: bool = False,
) -> None:
    """Raise FieldValueError unless ``end`` is on/after ``start``.

    ``strict=True`` for pairs where equal makes no sense (an event's end time).
    Skipped when either side is missing — "required" is a separate rule.
    Call it from create *and* update paths; on a PATCH, compare the merged
    values (payload over the stored row), not just the payload.
    """
    if start is None or end is None:
        return
    if strict and end <= start:
        raise FieldValueError(end_field, f"{end_label} must be after {start_label}.")
    if end < start:
        raise FieldValueError(
            end_field, f"{end_label} must be on or after {start_label}."
        )


def company_zone(db: Session, company_id: UUID) -> ZoneInfo:
    from api.v1.company.models import Company

    name = db.query(Company.timezone).filter(Company.id == company_id).scalar()
    try:
        return ZoneInfo(name or "America/Chicago")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def company_today(db: Session, company_id: UUID) -> date:
    """Today's date in the company's time zone (the header clock's date)."""
    return datetime.now(company_zone(db, company_id)).date()


def check_not_future(
    value: date | datetime | None,
    *,
    today: date,
    label: str,
    field: str,
) -> None:
    """Past-only dates: received, occurred, completed, implemented, calibrated,
    opened, performed. ``today`` comes from ``company_today``."""
    if value is None:
        return
    as_date = value.date() if isinstance(value, datetime) else value
    if as_date > today:
        raise field_error(field, f"{label} can't be in the future.")


# ── Text ─────────────────────────────────────────────────────────────────────

_SPACES = re.compile(r"\s+")


def clean_text(value: str | None) -> str | None:
    """Trim; whitespace-only becomes None so ``required`` rules catch it."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def normalize_name(value: str | None) -> str | None:
    """Trim and collapse inner runs of whitespace to one space."""
    cleaned = clean_text(value)
    return _SPACES.sub(" ", cleaned) if cleaned else None


def name_key(value: str | None) -> str | None:
    """The comparison key for "is this name already used": normalised + casefolded."""
    normalized = normalize_name(value)
    return normalized.casefold() if normalized else None


def name_taken(
    db: Session,
    column,
    value: str,
    *,
    scope=(),
    exclude_id: UUID | None = None,
    id_column=None,
) -> bool:
    """True if another row's ``column`` equals ``value`` ignoring case and
    extra spaces. ``scope`` is extra filter conditions (company_id == …)."""
    key = name_key(value)
    if key is None:
        return False
    normalized_column = func.lower(
        func.regexp_replace(func.trim(column), r"\s+", " ", "g")
    )
    query = db.query(column).filter(normalized_column == key, *scope)
    if exclude_id is not None and id_column is not None:
        query = query.filter(id_column != exclude_id)
    return db.query(query.exists()).scalar()


_CODE = re.compile(r"^[A-Z0-9_-]+$")


def clean_code(value: str | None, *, label: str = "Code") -> str | None:
    """Codes: trimmed, upper-cased, letters/digits/underscore/hyphen only."""
    cleaned = clean_text(value)
    if cleaned is None:
        return None
    upper = cleaned.upper()
    if not _CODE.match(upper):
        raise ValueError(
            f"{label} can only contain letters, digits, underscores and hyphens."
        )
    return upper


# ── Numbers ──────────────────────────────────────────────────────────────────
# Match the bounds to the column: Numeric(12, 2) holds at most 9,999,999,999.99.

MAX_MONEY = Decimal("9999999999.99")
MAX_QUANTITY = Decimal("9999999999.9999")
MAX_INT = 2_147_483_647  # Postgres INTEGER

money = Annotated[Decimal, Field(ge=0, le=MAX_MONEY, decimal_places=2)]
quantity = Annotated[Decimal, Field(ge=0, le=MAX_QUANTITY, decimal_places=4)]
count = Annotated[int, Field(ge=0, le=MAX_INT)]
