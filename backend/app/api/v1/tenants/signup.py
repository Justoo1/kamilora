"""Start your school: the public sign-up (Phase 15c).

1. ``GET /tenants/public/signup``: whether sign-up is open, the plans offered,
   the countries and levels, and a signed form token (the spam guard's clock).
2. ``POST /tenants/public/signup``: the school and the person. Checked like
   a website form (hidden field, minimum fill time, links, Turnstile when set
   up), then kept as a ``tnt_signups`` row and a 4-digit code is emailed.
3. ``POST /tenants/public/signup/verify``: the code. The school is opened
   (``opening.open_school``), the person becomes its administrator and is
   signed in. Five wrong codes, or 30 minutes, and the sign-up is gone.

Nothing about a sign-up is kept once it is verified; one that never is goes
at the next sign-up's clean-up.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.orm import Session

from api.v1.website import spam
from core.config import config
from core.db import safe_commit
from core.email_settings import AUTH
from core.email_templates import otp_email
from core.security import (
    create_new_user_secret,
    encrypt_secret,
    generate_otp,
    hash_password,
    validate_password_complexity,
    verify_otp,
)
from core.validators import field_error, normalize_name

from .models import SignupVia, TntPlan, TntSignup
from .opening import (
    COUNTRIES,
    DATE_FORMATS,
    LEVELS,
    LEVELS_BY_KEY,
    OTHER_COUNTRY,
    default_plan,
    email_taken,
    first_admin,
    open_school,
    place_from,
    refuse_closed_signup,
)

_log = logging.getLogger(__name__)

SIGNUP_MINUTES = 30
MAX_ATTEMPTS = 5
#: The spam guard's form token is for this form.
FORM_SUBJECT = "tenants-signup"

EMAIL_TAKEN = (
    "This email address already has an account. Sign in instead, or use another "
    "address."
)


# ── Shapes ────────────────────────────────────────────────────────────────────


class Option(BaseModel):
    key: str
    label: str


class CountryOption(Option):
    currency: str
    timezone: str
    date_format: str


class PublicPlan(BaseModel):
    id: UUID
    name: str
    description: str | None
    period_months: int
    trial_days: int
    base_price: str
    per_student_price: str
    max_students: int | None
    is_free: bool
    currency: str


class SignupInfo(BaseModel):
    open: bool
    plans: list[PublicPlan] = Field(default_factory=list)
    default_plan_id: UUID | None = None
    countries: list[CountryOption] = Field(default_factory=list)
    levels: list[Option] = Field(default_factory=list)
    date_formats: list[str] = Field(default_factory=list)
    form_token: str | None = None
    turnstile_site_key: str | None = None


class SignupIn(BaseModel):
    school_name: str = Field(max_length=200)
    country: str = Field(max_length=16)
    country_name: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=3)
    timezone: str | None = Field(default=None, max_length=64)
    date_format: str | None = Field(default=None, max_length=16)
    level: str = Field(max_length=16)
    full_name: str = Field(max_length=200)
    email: EmailStr
    password: str = Field(max_length=128)
    plan_id: UUID | None = None
    form_token: str = Field(max_length=200)
    # The hidden field people never fill in.
    website: str | None = Field(default=None, max_length=500)
    turnstile_token: str | None = Field(default=None, max_length=4096)

    @field_validator("school_name")
    @classmethod
    def _school(cls, value: str) -> str:
        name = normalize_name(value)
        if name is None:
            raise ValueError("School name is required.")
        return name

    @field_validator("full_name")
    @classmethod
    def _person(cls, value: str) -> str:
        name = normalize_name(value)
        if name is None:
            raise ValueError("Your name is required.")
        return name

    @field_validator("password")
    @classmethod
    def _password(cls, value: str) -> str:
        return validate_password_complexity(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return value.strip().lower()


class SignupStarted(BaseModel):
    signup_id: UUID
    email: str
    minutes: int = SIGNUP_MINUTES


class SignupVerifyIn(BaseModel):
    signup_id: UUID
    code: str = Field(min_length=4, max_length=4, pattern=r"^\d{4}$")


class SignupResendIn(BaseModel):
    signup_id: UUID


# ── Info ──────────────────────────────────────────────────────────────────────


def _public_plans(db: Session) -> list[TntPlan]:
    return (
        db.query(TntPlan)
        .filter(TntPlan.active.is_(True), TntPlan.public.is_(True))
        .order_by(TntPlan.sort, TntPlan.name)
        .all()
    )


def signup_info(db: Session) -> SignupInfo:
    from . import accounts
    from .services import is_free

    settings = accounts.get_settings(db)
    if not settings.signup_enabled:
        return SignupInfo(open=False)
    currency = accounts.billing_currency(db)
    plans = _public_plans(db)
    default = default_plan(db)
    return SignupInfo(
        open=True,
        plans=[
            PublicPlan(
                id=p.id,
                name=p.name,
                description=p.description,
                period_months=p.period_months,
                trial_days=p.trial_days,
                base_price=f"{p.base_price:.2f}",
                per_student_price=f"{p.per_student_price:.2f}",
                max_students=p.max_students,
                is_free=is_free(p),
                currency=currency,
            )
            for p in plans
        ],
        default_plan_id=default.id if default else None,
        countries=[
            CountryOption(
                key=c.key,
                label=c.name,
                currency=c.currency,
                timezone=c.timezone,
                date_format=c.date_format,
            )
            for c in COUNTRIES
        ],
        levels=[Option(key=lv.key, label=lv.label) for lv in LEVELS],
        date_formats=list(DATE_FORMATS),
        form_token=spam.issue_token(FORM_SUBJECT),
        turnstile_site_key=config.TURNSTILE_SITE_KEY
        if spam.turnstile_enabled()
        else None,
    )


# ── Start ─────────────────────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(UTC)


def _clean_up(db: Session) -> None:
    db.query(TntSignup).filter(TntSignup.expires_at < _now()).delete()


def _chosen_plan(db: Session, plan_id: UUID | None) -> TntPlan | None:
    if plan_id is None:
        return default_plan(db)
    plan = db.get(TntPlan, plan_id)
    if plan is None or not plan.active or not plan.public:
        raise field_error("plan_id", "Choose one of the plans offered.")
    return plan


def _send_code(email: str, secret: str) -> None:
    from tasks.email import send_email_task

    send_email_task.delay(
        email,
        f"Your {config.APP_NAME} sign-up code",
        otp_email(generate_otp(secret)),
        category=AUTH,
    )


def start(db: Session, data: SignupIn, *, ip: str | None) -> SignupStarted:
    refuse_closed_signup(db)
    age = spam.token_age(FORM_SUBJECT, data.form_token)
    if age is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This form has been open too long. Reload the page and try again.",
        )
    reason = spam.spam_reason(
        trap=data.website,
        age_seconds=age,
        texts=[data.school_name, data.full_name],
    )
    if reason or not spam.turnstile_passes(data.turnstile_token, ip):
        _log.info("tenants: sign-up refused as spam (%s)", reason or "turnstile")
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "We couldn't accept this sign-up. Wait a moment and try again.",
        )
    if data.level not in LEVELS_BY_KEY:
        raise field_error("level", "Choose what the school teaches.")
    place = place_from(
        data.country,
        country_name=data.country_name,
        currency=data.currency,
        timezone=data.timezone,
        date_format=data.date_format,
    )
    plan = _chosen_plan(db, data.plan_id)
    if email_taken(db, data.email):
        raise field_error("email", EMAIL_TAKEN)

    _clean_up(db)
    # A second sign-up from the same address replaces the first.
    db.query(TntSignup).filter(TntSignup.email == data.email).delete()
    secret = encrypt_secret(create_new_user_secret())
    row = TntSignup(
        email=data.email,
        password_hash=hash_password(data.password),
        secret=secret,
        data={
            "school_name": data.school_name,
            "country": place.country,
            "currency": place.currency,
            "timezone": place.timezone,
            "date_format": place.date_format,
            "level": data.level,
            "full_name": data.full_name,
            "plan_id": str(plan.id) if plan else None,
            "other_country": data.country == OTHER_COUNTRY,
        },
        expires_at=_now() + timedelta(minutes=SIGNUP_MINUTES),
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    _send_code(row.email, secret)
    return SignupStarted(signup_id=row.id, email=row.email)


def resend(db: Session, signup_id: UUID) -> SignupStarted:
    row = _live(db, signup_id)
    _send_code(row.email, row.secret)
    return SignupStarted(signup_id=row.id, email=row.email)


def _live(db: Session, signup_id: UUID) -> TntSignup:
    row = db.get(TntSignup, signup_id)
    if row is None or row.expires_at < _now():
        raise HTTPException(
            status.HTTP_410_GONE,
            "This sign-up has run out of time. Fill in the form again.",
        )
    return row


# ── Verify ────────────────────────────────────────────────────────────────────


def verify(db: Session, data: SignupVerifyIn):
    """Open the school and return its administrator, to be signed in."""
    refuse_closed_signup(db)
    row = _live(db, data.signup_id)
    if not verify_otp(data.code, row.secret):
        row.attempts += 1
        if row.attempts >= MAX_ATTEMPTS:
            db.delete(row)
            safe_commit(db)
            raise HTTPException(
                status.HTTP_410_GONE,
                "That code was wrong too many times. Fill in the form again.",
            )
        safe_commit(db)
        raise field_error(
            "code", "That code is not right. Check the email and try again."
        )
    if email_taken(db, row.email):
        db.delete(row)
        safe_commit(db)
        raise field_error("code", EMAIL_TAKEN)

    facts = row.data
    plan = db.get(TntPlan, UUID(facts["plan_id"])) if facts.get("plan_id") else None
    if plan is not None and not plan.active:
        plan = default_plan(db)
    from .opening import Place

    level = LEVELS_BY_KEY.get(facts.get("level") or "")
    company, _account = open_school(
        db,
        name=facts["school_name"],
        place=Place(
            facts["country"], facts["currency"], facts["timezone"], facts["date_format"]
        ),
        school_type=level.school_type if level else None,
        plan=plan,
        via=SignupVia.self_serve,
    )
    company.email = row.email
    user = first_admin(
        db,
        company,
        email=row.email,
        full_name=facts["full_name"],
        password_hash=row.password_hash,
        secret=row.secret,
    )
    db.delete(row)
    safe_commit(db)
    return user
