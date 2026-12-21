"""Opening a new school (Phase 15c): from the public sign-up or from the
operator console.

``open_school`` makes the company (seeded like any other,
``company/services.create_company``), runs the business modules' opening steps
(School sets its school type from the level given), gives it an account on its
plan (a trial when the plan has one), and its first administrator.

Also here: the ready-made answers the sign-up offers (countries, levels) and
the staff invitations of the set-up wizard, which grant a role's groups.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.security_groups.models import SecurityGroup
from api.v1.users.models import User
from core.db import safe_commit
from core.validators import field_error

from . import accounts
from .accounts import log
from .models import AccountState, SignupVia, TntAccount, TntPlan

_log = logging.getLogger(__name__)

_OPENING_STEPS: list[Callable[[Session, UUID, dict], None]] = []


def register_opening_step(fn: Callable[[Session, UUID, dict], None]) -> None:
    """A business module's part in opening a school: ``fn(db, school_id,
    facts)``, flushes, never commits. ``facts`` holds what the sign-up asked
    (``school_type``)."""
    if fn not in _OPENING_STEPS:
        _OPENING_STEPS.append(fn)


# ── Ready-made answers ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Country:
    key: str
    name: str
    currency: str
    timezone: str
    date_format: str


COUNTRIES: tuple[Country, ...] = (
    Country("gh", "Ghana", "GHS", "Africa/Accra", "DD/MM/YYYY"),
    Country("ng", "Nigeria", "NGN", "Africa/Lagos", "DD/MM/YYYY"),
    Country("ke", "Kenya", "KES", "Africa/Nairobi", "DD/MM/YYYY"),
    Country("ug", "Uganda", "UGX", "Africa/Kampala", "DD/MM/YYYY"),
    Country("tz", "Tanzania", "TZS", "Africa/Dar_es_Salaam", "DD/MM/YYYY"),
    Country("rw", "Rwanda", "RWF", "Africa/Kigali", "DD/MM/YYYY"),
    Country("za", "South Africa", "ZAR", "Africa/Johannesburg", "YYYY-MM-DD"),
    Country("sl", "Sierra Leone", "SLE", "Africa/Freetown", "DD/MM/YYYY"),
    Country("lr", "Liberia", "LRD", "Africa/Monrovia", "DD/MM/YYYY"),
    Country("gm", "The Gambia", "GMD", "Africa/Banjul", "DD/MM/YYYY"),
    Country("gb", "United Kingdom", "GBP", "Europe/London", "DD/MM/YYYY"),
    Country("us", "United States", "USD", "America/New_York", "MM/DD/YYYY"),
)
COUNTRIES_BY_KEY = {c.key: c for c in COUNTRIES}
OTHER_COUNTRY = "other"

DATE_FORMATS = ("DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD", "DD-MON-YYYY", "MON-DD-YYYY")


@dataclass(frozen=True)
class Level:
    key: str
    label: str
    # Written as the school type, which School's ready-made lists read.
    school_type: str


LEVELS: tuple[Level, ...] = (
    Level("primary", "Nursery, kindergarten and primary", "Primary school"),
    Level("basic", "Basic school (primary and junior high)", "Basic school"),
    Level("jhs", "Junior high school", "Junior High School"),
    Level("shs", "Senior high school", "Senior High School"),
    Level("all", "Primary to senior high", "Primary, JHS and SHS"),
    Level("other", "Something else", ""),
)
LEVELS_BY_KEY = {lv.key: lv for lv in LEVELS}

#: The apps a new school starts with (Settings → Apps can add the rest its
#: plan allows).
SCHOOL_APPS = (
    "dashboard",
    "settings",
    "school",
    "attendance",
    "exams",
    "fees",
    "website",
    "accounting",
    "hr",
    "partners",
    "calendar",
    "synapse",
    "document_library",
)


def fields_error(errors: dict[str, str]) -> HTTPException:
    """Every field's problem at once (CB-18)."""
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"message": next(iter(errors.values())), "fields": errors},
    )


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


@dataclass
class Place:
    country: str
    currency: str
    timezone: str
    date_format: str


def place_from(
    country_key: str,
    *,
    country_name: str | None = None,
    currency: str | None = None,
    timezone: str | None = None,
    date_format: str | None = None,
) -> Place:
    """The country, currency, time zone and date format a school starts
    with: the preset's, or those given for "Other"."""
    preset = COUNTRIES_BY_KEY.get(country_key)
    if preset is not None:
        return Place(preset.name, preset.currency, preset.timezone, preset.date_format)
    if country_key != OTHER_COUNTRY:
        raise field_error("country", "Choose a country from the list, or Other.")
    errors: dict[str, str] = {}
    name = (country_name or "").strip()
    if not name:
        errors["country_name"] = "Country is required."
    code = (currency or "").strip().upper()
    if len(code) != 3 or not code.isalpha():
        errors["currency"] = "Currency must be a 3-letter code, such as USD."
    zone = (timezone or "").strip()
    if not valid_timezone(zone):
        errors["timezone"] = "Time zone must be one such as Africa/Accra."
    if date_format not in DATE_FORMATS:
        errors["date_format"] = "Choose a date format from the list."
    if errors:
        raise fields_error(errors)
    return Place(name[:100], code, zone, date_format)


# ── Opening ───────────────────────────────────────────────────────────────────


def default_plan(db: Session) -> TntPlan | None:
    settings = accounts.get_settings(db)
    if settings.default_plan_id is None:
        return None
    plan = db.get(TntPlan, settings.default_plan_id)
    return plan if plan is not None and plan.active else None


def email_taken(db: Session, email: str) -> bool:
    from api.v1.users.services import find_user_by_email

    return find_user_by_email(db, email) is not None


def start_account(
    db: Session,
    company: Company,
    plan: TntPlan | None,
    *,
    via: SignupVia,
    actor_id: UUID | None = None,
) -> TntAccount:
    """The new school's account: a trial of its plan when the plan has one,
    else its first period. Flushes."""
    from .services import add_months

    today = accounts.today_for(db, company.id)
    account = TntAccount(
        school_id=company.id,
        school_name=company.company_name,
        plan_id=plan.id if plan else None,
        signed_up_via=via,
        state=AccountState.active,
    )
    if plan is not None:
        if plan.trial_days:
            account.state = AccountState.trial
            account.covered_until = today + timedelta(days=plan.trial_days)
        else:
            account.covered_until = add_months(today, plan.period_months)
    db.add(account)
    db.flush()
    how = (
        "signed up online" if via == SignupVia.self_serve else "created by an operator"
    )
    plan_text = f" on {plan.name}" if plan else ""
    trial_text = (
        f", trial until {accounts.day_text(account.covered_until)}"
        if account.state == AccountState.trial
        else ""
    )
    log(
        db,
        account,
        "opened",
        f"School {how}{plan_text}{trial_text}.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    return account


def open_school(
    db: Session,
    *,
    name: str,
    place: Place,
    school_type: str | None,
    plan: TntPlan | None,
    via: SignupVia,
    actor_id: UUID | None = None,
) -> tuple[Company, TntAccount]:
    """A new company with everything it needs, and its account. Commits."""
    from api.v1.company.services import create_company

    from .limits import load_hooks

    company = create_company(
        db,
        name,
        country=place.country,
        default_currency=place.currency,
        timezone=place.timezone,
        date_format=place.date_format,
        installed_apps=list(SCHOOL_APPS),
    )
    load_hooks()
    facts = {"school_type": school_type}
    for step in _OPENING_STEPS:
        try:
            step(db, company.id, facts)
        except Exception:
            # A school's ready-made settings are a convenience: one that fails
            # never stops the school opening.
            db.rollback()
            _log.exception("tenants: opening step %s failed", step.__name__)
    account = start_account(db, company, plan, via=via, actor_id=actor_id)
    safe_commit(db)
    db.refresh(account)
    accounts.forget(company.id)
    return company, account


def first_admin(
    db: Session,
    company: Company,
    *,
    email: str,
    full_name: str,
    password_hash: str,
    secret: str,
) -> User:
    """The administrator who signed up: verified (they typed the emailed
    code) and active. Commits."""
    from api.v1.security_groups.services import assign_default_groups_to_user
    from api.v1.users.services import create_user_profile

    user = User(
        id=uuid4(),
        email=email,
        password=password_hash,
        secret=secret,
        email_verified=True,
        active=True,
        is_admin=True,
        company_id=company.id,
    )
    db.add(user)
    safe_commit(db)
    db.refresh(user)
    assign_default_groups_to_user(db, user)
    create_user_profile(
        db, {"user_id": user.id, "full_name": full_name, "picture": None}
    )
    return user


# ── Staff invitations by role ─────────────────────────────────────────────────

#: The built-in groups each role of the set-up wizard grants. Companion
#: groups (School Viewer and the like) come with them.
ROLE_GROUPS: dict[str, list[tuple[str, str]]] = {
    "teacher": [
        ("school", "School User"),
        ("attendance", "Attendance User"),
        ("exams", "Exams User"),
    ],
    "bursar": [("fees", "Fees Manager"), ("school", "School Viewer")],
    "administrator": [],
}
ROLE_LABELS = {
    "teacher": "Teacher",
    "bursar": "Bursar",
    "administrator": "Administrator",
}


def role_group_ids(db: Session, role: str) -> list[UUID]:
    ids: list[UUID] = []
    for app_name, name in ROLE_GROUPS[role]:
        row = (
            db.query(SecurityGroup.id)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == name,
                SecurityGroup.company_id.is_(None),
            )
            .first()
        )
        if row is not None:
            ids.append(row.id)
    return ids


def invite(
    db: Session,
    company_id: UUID,
    *,
    email: str,
    full_name: str,
    role: str,
    actor_id: UUID,
) -> User:
    """A staff account with the role's groups (or an administrator), and its
    activation email. Raises what ``create_new_user`` raises (the address is
    taken, the plan's staff limit)."""
    from api.v1.users.schemas import UserCreate
    from api.v1.users.services import create_new_user, set_user_groups

    if role not in ROLE_GROUPS:
        raise field_error("role", "Choose Teacher, Bursar or Administrator.")
    user = create_new_user(
        UserCreate(email=email, full_name=full_name), db, company_id=company_id
    )
    if role == "administrator":
        user.is_admin = True
        safe_commit(db)
    else:
        groups = role_group_ids(db, role)
        if groups:
            set_user_groups(user.id, groups, db)
    return user


def finish_setup(
    db: Session, company_id: UUID, *, actor_id: UUID, skipped: bool
) -> None:
    account = accounts.account_for(db, company_id)
    if account.setup_done_at is not None:
        return
    account.setup_done_at = datetime.now(UTC)
    log(
        db,
        account,
        "setup",
        "Set-up skipped." if skipped else "Set-up finished.",
        actor_id=actor_id,
    )
    safe_commit(db)


def account_or_none(db: Session, company_id: UUID | None) -> TntAccount | None:
    return accounts.find_account(db, company_id) if company_id else None


def refuse_closed_signup(db: Session) -> None:
    if not accounts.get_settings(db).signup_enabled:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Sign-up is not open on this server."
        )
