"""Request and response shapes for the operator console and a school's own
subscription view (Phase 15)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from core.validators import (
    MAX_INT,
    FieldValueError,
    clean_code,
    clean_text,
    money,
    normalize_name,
)

from .models import AccountState


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure] = Field(default_factory=list)


# ── Plans ─────────────────────────────────────────────────────────────────────

PERIODS = (1, 3, 4, 6, 12)
_limit = Field(default=None, ge=0, le=MAX_INT)


class PlanIn(BaseModel):
    code: str = Field(max_length=32)
    name: str = Field(max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    active: bool = True
    public: bool = False
    sort: int = Field(default=0, ge=0, le=MAX_INT)
    period_months: int = 12
    trial_days: int = Field(default=30, ge=0, le=365)
    base_price: money = Decimal("0")
    per_student_price: money = Decimal("0")
    max_students: int | None = _limit
    max_staff: int | None = _limit
    max_storage_mb: int | None = _limit
    apps: list[str] | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        code = clean_code(value)
        if code is None:
            raise ValueError("Code is required.")
        return code

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        name = normalize_name(value)
        if name is None:
            raise ValueError("Name is required.")
        return name

    @field_validator("description")
    @classmethod
    def _description(cls, value: str | None) -> str | None:
        return clean_text(value)

    @model_validator(mode="after")
    def _period(self) -> PlanIn:
        if self.period_months not in PERIODS:
            raise FieldValueError(
                "period_months", "Billing period must be 1, 3, 4, 6 or 12 months."
            )
        return self


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    description: str | None
    active: bool
    public: bool
    sort: int
    period_months: int
    trial_days: int
    base_price: Decimal
    per_student_price: Decimal
    max_students: int | None
    max_staff: int | None
    max_storage_mb: int | None
    apps: list[str] | None
    schools: int = 0
    is_free: bool = False
    # The billing company's currency, which prices are in.
    currency: str = "USD"
    created_at: datetime | None = None


class PlanRef(BaseModel):
    id: UUID
    code: str
    name: str


# ── Schools ───────────────────────────────────────────────────────────────────


class UsageOut(BaseModel):
    students: int
    staff: int
    storage_mb: Decimal
    max_students: int | None = None
    max_staff: int | None = None
    max_storage_mb: int | None = None


class SchoolListItem(BaseModel):
    id: UUID
    school_id: UUID | None
    school_name: str
    plan: PlanRef | None
    state: AccountState
    state_label: str
    held: bool
    covered_until: date | None
    students: int
    staff: int
    storage_mb: Decimal
    last_active_at: datetime | None
    created_at: datetime | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    body: str
    actor_name: str | None
    visible_to_school: bool
    created_at: datetime | None


class SchoolDetail(SchoolListItem):
    next_plan: PlanRef | None
    state_since: datetime | None
    state_reason: str | None
    closed_at: datetime | None
    delete_after: date | None
    deleted_at: datetime | None
    support_until: datetime | None
    signed_up_via: str
    setup_done_at: datetime | None
    usage: UsageOut
    admins: list[str]
    events: list[EventOut]


class PlanChange(BaseModel):
    plan_id: UUID | None
    # True: from the next billing period; False: at once.
    at_next_period: bool = False
    reason: str = Field(max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return _required(value, "Reason")


class StateChange(BaseModel):
    state: AccountState
    reason: str = Field(max_length=500)
    # Keep the state: the daily job leaves it alone until released.
    hold: bool = False

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return _required(value, "Reason")

    @model_validator(mode="after")
    def _not_closed(self) -> StateChange:
        if self.state == AccountState.closed:
            raise FieldValueError("state", "Close a school with Close school.")
        return self


class HoldChange(BaseModel):
    held: bool
    reason: str = Field(max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return _required(value, "Reason")


class CoverExtend(BaseModel):
    until: date
    reason: str = Field(max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return _required(value, "Reason")


def _required(value: str, label: str) -> str:
    cleaned = clean_text(value)
    if cleaned is None:
        raise ValueError(f"{label} is required.")
    return cleaned


# ── Settings ──────────────────────────────────────────────────────────────────


class SettingsIn(BaseModel):
    billing_company_id: UUID | None = None
    signup_enabled: bool = True
    default_plan_id: UUID | None = None
    grace_days: int = Field(default=14, ge=0, le=365)
    read_only_days: int = Field(default=30, ge=0, le=365)
    delete_after_days: int = Field(default=90, ge=30, le=3650)
    invoice_days_before: int = Field(default=14, ge=0, le=90)


class CompanyRef(BaseModel):
    id: UUID
    name: str


class SettingsOut(SettingsIn):
    model_config = ConfigDict(from_attributes=True)

    companies: list[CompanyRef] = Field(default_factory=list)
    plans: list[PlanRef] = Field(default_factory=list)


# ── The school's own view ─────────────────────────────────────────────────────


class MySubscription(BaseModel):
    state: AccountState
    state_label: str
    state_reason: str | None
    covered_until: date | None
    days_left: int | None
    plan: PlanOut | None
    next_plan: PlanRef | None
    usage: UsageOut
    support_until: datetime | None
    events: list[EventOut]


class SchoolStatus(BaseModel):
    """On ``/users/me``: what the banner and the guard's pages need."""

    state: AccountState
    state_label: str
    trial_days_left: int | None = None
    covered_until: date | None = None
    support_session: bool = False
    support_until: datetime | None = None
    # The set-up wizard is finished or skipped (or the school was here before
    # sign-up existed): the dashboard stops offering it.
    setup_done: bool = True


# ── Opening a school (15c) ────────────────────────────────────────────────────


class SchoolCreate(BaseModel):
    """An operator opens a school; its administrator gets an invitation."""

    school_name: str = Field(max_length=200)
    country: str = Field(max_length=16)
    country_name: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=3)
    timezone: str | None = Field(default=None, max_length=64)
    date_format: str | None = Field(default=None, max_length=16)
    level: str = Field(max_length=16)
    plan_id: UUID | None = None
    admin_name: str = Field(max_length=200)
    admin_email: EmailStr

    @field_validator("school_name", "admin_name")
    @classmethod
    def _names(cls, value: str, info) -> str:
        name = normalize_name(value)
        if name is None:
            label = "School name" if info.field_name == "school_name" else "Name"
            raise ValueError(f"{label} is required.")
        return name

    @field_validator("admin_email")
    @classmethod
    def _email(cls, value: str) -> str:
        return value.strip().lower()


class OpeningOptions(BaseModel):
    """What the operator's New school form offers."""

    countries: list[dict]
    levels: list[dict]
    date_formats: list[str]
    plans: list[PlanRef]
    default_plan_id: UUID | None


class InviteIn(BaseModel):
    email: EmailStr
    full_name: str = Field(max_length=200)
    role: str = Field(max_length=16)

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str) -> str:
        name = normalize_name(value)
        if name is None:
            raise ValueError("Name is required.")
        return name


class InviteBatch(BaseModel):
    people: list[InviteIn] = Field(min_length=1, max_length=50)


class InviteResult(BaseModel):
    email: str
    ok: bool
    message: str | None = None


class SetupDone(BaseModel):
    skipped: bool = False
