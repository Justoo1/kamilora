"""Small helpers every veterinary service shares."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import false
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

# Search goes through the platform helper (CB-15: `%` and `_` match only
# themselves). Re-exported so every service imports search from one place.
from core.search import ilike_any  # noqa: F401

from ..domain.errors import DomainError
from ..schemas import NamedRef


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    """UTC today — only for server-side arithmetic. Anything a user sees or a
    past-only rule checks uses `company_today` (the company's wall clock)."""
    return now().date()


def company_today(db: Session, company_id: UUID) -> date:
    """Today in the company time zone — the date the header clock shows, and
    the bound for every past-only date (CB-02)."""
    from core.validators import company_today as _company_today

    return _company_today(db, company_id)


def not_future(
    db: Session,
    value: date | datetime | None,
    *,
    company_id: UUID,
    label: str,
    field: str,
) -> None:
    """Past-only dates (observed, examined, given, scored, requested) may not
    be after today in the company time zone — 422 under `field`."""
    from core.validators import check_not_future

    check_not_future(
        value, today=company_today(db, company_id), label=label, field=field
    )


def search_cond(q: str, *columns) -> ColumnElement[bool]:
    """`ilike_any` for a term the caller already knows is non-blank (inside an
    `if q and q.strip()` block) — never None, so it can go straight into
    `filter()` / `or_()`."""
    cond = ilike_any(q, *columns)
    return cond if cond is not None else false()


def not_found(label: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{label} not found.")


def invalid(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


def forbidden(message: str) -> HTTPException:
    return HTTPException(status_code=403, detail=message)


def from_domain(err: DomainError) -> HTTPException:
    return HTTPException(status_code=err.status_hint, detail=err.message)


def user_label(user) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return (profile.full_name if profile and profile.full_name else None) or user.email


def user_ref(user) -> NamedRef | None:
    if user is None:
        return None
    return NamedRef(id=user.id, name=user_label(user) or "—")


def named(obj, attr: str = "name") -> NamedRef | None:
    if obj is None:
        return None
    return NamedRef(id=obj.id, name=str(getattr(obj, attr, None) or "—"))


def study_ref(study) -> NamedRef | None:
    if study is None:
        return None
    label = study.study_number or study.title
    if study.study_number and study.title:
        label = f"{study.study_number} · {study.title}"
    return NamedRef(id=study.id, name=label or "—")


def get_scoped(db: Session, model, row_id: UUID, *, company_id: UUID, label: str):
    row = (
        db.query(model)
        .filter(model.id == row_id, model.company_id == company_id)
        .first()
    )
    if row is None:
        raise not_found(label)
    return row


def resolve_company_user(db: Session, user_id: UUID | None, *, company_id: UUID):
    """A user picked on a form must belong to the caller's company — an id
    from another tenant is a 422, not a silent cross-tenant link."""
    if user_id is None:
        return None
    from api.v1.users.models import User

    user = (
        db.query(User).filter(User.id == user_id, User.company_id == company_id).first()
    )
    if user is None:
        raise invalid("Selected user was not found.")
    return user


def company_tz(db: Session, company_id: UUID):
    """The facility's wall clock. Dose times ("08:00") and round due times are
    local; everything stored is UTC."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from api.v1.company.models import Company

    name = db.query(Company.timezone).filter(Company.id == company_id).scalar()
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def local_today(db: Session, company_id: UUID) -> date:
    return now().astimezone(company_tz(db, company_id)).date()
