import re
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from api.v1.partners.schemas import PartnerSummary
from core.org_chart_layout import OrgChartLayoutMode
from core.validators import (
    MAX_INT,
    MAX_MONEY,
    FieldValueError,
    check_date_order,
    clean_text,
    normalize_name,
)

from .models import ConsultantStatus

# ── Shared input rules (QA common bugs CB-01/06/07/09/10) ──────────────────────

# Labels as the form shows them, so a message reads the way the screen does.
CONTRACT_START_LABEL = "Contract start date"
CONTRACT_END_LABEL = "Contract end date"

# Trim; whitespace-only → None (so "required" catches it, and an optional field
# isn't saved as a run of spaces).
OptionalText = Annotated[
    str | None, BeforeValidator(lambda v: clean_text(v) if isinstance(v, str) else v)
]


_RATE_LABELS = {"hourly_rate": "Hourly rate", "daily_rate": "Daily rate"}


def _at_most_two_decimals(value: float | None, field: str) -> float | None:
    if value is None:
        return value
    exponent = Decimal(str(value)).as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValueError(f"{_RATE_LABELS[field]} can have at most 2 decimal places.")
    return value


# Rates are money: never negative, capped to a sane maximum, 2 decimal places.
# (The columns are Float, so the cap is the platform money cap, not a column
# precision.) Refused rather than rounded or sign-flipped (CB-06/07/09).
Rate = Annotated[float | None, Field(ge=0, le=float(MAX_MONEY))]

# CV ordering — a non-negative Postgres INTEGER.
SortOrder = Annotated[int, Field(ge=0, le=MAX_INT)]


def _clean_name(value: str | None, label: str) -> str:
    normalized = normalize_name(value)
    if normalized is None:
        raise ValueError(f"{label} is required.")
    return normalized


def _clean_currency(value: str | None) -> str | None:
    if value is None:
        return value
    code = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("Currency must be a 3-letter code such as USD.")
    return code


# ── Tags ───────────────────────────────────────────────────────────────────────

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _validate_hex_color(value: str | None) -> str | None:
    if value is None:
        return value
    if not _HEX_COLOR.match(value):
        raise ValueError("Color must be a 6-digit hex value like #22c55e.")
    return value


class TagSummary(BaseModel):
    id: UUID
    name: str
    color: str | None = None

    model_config = ConfigDict(from_attributes=True)


class TagCreate(BaseModel):
    name: str = Field(max_length=64)
    color: str | None = Field(default=None, max_length=7)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _clean_name(v, "Name") if isinstance(v, str) or v is None else v

    @field_validator("color")
    @classmethod
    def _hex(cls, v):
        return _validate_hex_color(v)


class TagUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    color: str | None = Field(default=None, max_length=7)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        # Explicit null is "clear the name", which a tag can't have.
        return _clean_name(v, "Name") if isinstance(v, str) or v is None else v

    @field_validator("color")
    @classmethod
    def _hex(cls, v):
        return _validate_hex_color(v)


class TagResponse(BaseModel):
    id: UUID
    name: str
    color: str | None = None
    consultant_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class SetTagsRequest(BaseModel):
    tag_ids: list[UUID]


# ── Manager summary (read-only) — reused for both an Employee manager and a
# consultant-as-manager, since both shapes are just (id, name, job_title).
class ManagerSummary(BaseModel):
    id: UUID
    name: str
    job_title: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ── CV sections ────────────────────────────────────────────────────────────────

# Experience dates are free text ("Jan 2020", "Present") in the column, but the
# form sends ISO dates and old rows hold bare years. When both ends parse as one
# of those, they must be in order (CB-01); anything else is left as typed.
_YEAR = re.compile(r"^\d{4}$")


def _cv_bound(value: str | None, *, end: bool) -> date | None:
    if not value:
        return None
    text = value.strip()
    if _YEAR.match(text):
        return date(int(text), 12, 31) if end else date(int(text), 1, 1)
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def check_experience_dates(date_from: str | None, date_to: str | None) -> None:
    check_date_order(
        _cv_bound(date_from, end=False),
        _cv_bound(date_to, end=True),
        start_label="From date",
        end_label="To date",
        end_field="date_to",
    )


class CvExperienceCreate(BaseModel):
    company_name: OptionalText = Field(default=None, max_length=255)
    location: OptionalText = Field(default=None, max_length=255)
    job_position: OptionalText = Field(default=None, max_length=255)
    date_from: OptionalText = Field(default=None, max_length=64)
    date_to: OptionalText = Field(default=None, max_length=64)
    description: OptionalText = None
    sequence: SortOrder = 0

    @model_validator(mode="after")
    def _dates(self):
        check_experience_dates(self.date_from, self.date_to)
        return self


class CvExperienceUpdate(BaseModel):
    company_name: OptionalText = Field(default=None, max_length=255)
    location: OptionalText = Field(default=None, max_length=255)
    job_position: OptionalText = Field(default=None, max_length=255)
    date_from: OptionalText = Field(default=None, max_length=64)
    date_to: OptionalText = Field(default=None, max_length=64)
    description: OptionalText = None
    sequence: SortOrder | None = None


class CvExperienceResponse(BaseModel):
    id: UUID
    company_name: str | None = None
    location: str | None = None
    job_position: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    description: str | None = None
    sequence: int = 0

    model_config = ConfigDict(from_attributes=True)


class CvEducationCreate(BaseModel):
    certificate: OptionalText = Field(default=None, max_length=255)
    institution: OptionalText = Field(default=None, max_length=255)
    year: OptionalText = Field(default=None, max_length=64)
    sequence: SortOrder = 0


class CvEducationUpdate(BaseModel):
    certificate: OptionalText = Field(default=None, max_length=255)
    institution: OptionalText = Field(default=None, max_length=255)
    year: OptionalText = Field(default=None, max_length=64)
    sequence: SortOrder | None = None


class CvEducationResponse(BaseModel):
    id: UUID
    certificate: str | None = None
    institution: str | None = None
    year: str | None = None
    sequence: int = 0

    model_config = ConfigDict(from_attributes=True)


# Professional organisations, publications/presentations, and external
# courses/meetings all share the same (name, sequence) shape — one schema set
# reused for all three CV sections instead of three near-identical copies.
# The name is the whole entry, so a blank one is refused rather than saved as
# an empty row.
class CvSimpleItemCreate(BaseModel):
    name: str
    sequence: SortOrder = 0

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _clean_name(v, "Name") if isinstance(v, str) or v is None else v


class CvSimpleItemUpdate(BaseModel):
    name: str | None = None
    sequence: SortOrder | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _clean_name(v, "Name") if isinstance(v, str) or v is None else v


class CvSimpleItemResponse(BaseModel):
    id: UUID
    name: str | None = None
    sequence: int = 0

    model_config = ConfigDict(from_attributes=True)


# ── Consultant ─────────────────────────────────────────────────────────────────


def _clean_email(value):
    return clean_text(value) if isinstance(value, str) else value


class ConsultantCreate(BaseModel):
    name: str = Field(max_length=255)
    work_email: Annotated[EmailStr | None, BeforeValidator(_clean_email)] = None
    work_phone: OptionalText = Field(default=None, max_length=64)
    job_title: OptionalText = Field(default=None, max_length=255)
    manager_id: UUID | None = None
    consultant_manager_id: UUID | None = None
    partner_id: UUID | None = None
    # Optional links to this person's user account / employee record; their
    # photo becomes the consultant's photo.
    user_id: UUID | None = None
    employee_id: UUID | None = None
    hourly_rate: Rate = None
    daily_rate: Rate = None
    currency: str = Field(default="USD", max_length=3)
    start_date: date | None = None
    end_date: date | None = None
    status: ConsultantStatus = ConsultantStatus.onboarding
    notes: OptionalText = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return _clean_name(v, "Name") if isinstance(v, str) or v is None else v

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v):
        if v is None:
            raise ValueError("Currency is required.")
        return _clean_currency(v) if isinstance(v, str) else v

    @field_validator("hourly_rate", "daily_rate")
    @classmethod
    def _rate_decimals(cls, v, info):
        return _at_most_two_decimals(v, info.field_name)

    @model_validator(mode="after")
    def _contract_dates(self):
        check_date_order(
            self.start_date,
            self.end_date,
            start_label=CONTRACT_START_LABEL,
            end_label=CONTRACT_END_LABEL,
            end_field="end_date",
        )
        return self


class ConsultantUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    work_email: Annotated[EmailStr | None, BeforeValidator(_clean_email)] = None
    work_phone: OptionalText = Field(default=None, max_length=64)
    job_title: OptionalText = Field(default=None, max_length=255)
    manager_id: UUID | None = None
    consultant_manager_id: UUID | None = None
    user_id: UUID | None = None
    employee_id: UUID | None = None
    hourly_rate: Rate = None
    daily_rate: Rate = None
    currency: str | None = Field(default=None, max_length=3)
    start_date: date | None = None
    end_date: date | None = None
    status: ConsultantStatus | None = None
    notes: OptionalText = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        # Explicit null would clear a NOT NULL column — same "required" message.
        return _clean_name(v, "Name") if isinstance(v, str) or v is None else v

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v):
        if v is None:
            raise ValueError("Currency is required.")
        return _clean_currency(v) if isinstance(v, str) else v

    @field_validator("hourly_rate", "daily_rate")
    @classmethod
    def _rate_decimals(cls, v, info):
        return _at_most_two_decimals(v, info.field_name)

    @model_validator(mode="after")
    def _required_when_sent(self):
        if "status" in self.model_fields_set and self.status is None:
            raise FieldValueError("status", "Status is required.")
        return self

    # The date pair is checked in the service, against the merged values
    # (payload over the stored row) — a PATCH may send only one side.


class LinkedUserSummary(BaseModel):
    id: UUID
    name: str
    email: str


class LinkedEmployeeSummary(BaseModel):
    id: UUID
    name: str
    job_title: str | None = None


PhotoSource = Literal["user", "employee", "upload"]


class ConsultantListItem(BaseModel):
    id: UUID
    name: str
    job_title: str | None = None
    # Plain str, not EmailStr: this reads already-trusted DB data (from_attributes),
    # and re-validating it as strictly as user input would crash the whole list
    # over a single stored address using an RFC 2606 special-use TLD (demo seed
    # data uses kamilorademo.test) or any other legacy value that predates stricter
    # validation.
    work_email: str | None = None
    work_phone: str | None = None
    status: ConsultantStatus
    manager: ManagerSummary | None = None
    consultant_manager: ManagerSummary | None = None
    partner: PartnerSummary | None = None
    tags: list[str] = []
    # Linked user's / employee's photo, else the uploaded one (models.py).
    photo: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ConsultantBulkDeleteRequest(BaseModel):
    consultant_ids: list[UUID] = Field(min_length=1)


class BulkDeleteFailure(BaseModel):
    id: UUID
    reason: str


class BulkDeleteResult(BaseModel):
    deleted_ids: list[UUID]
    failed: list[BulkDeleteFailure]


class ConsultantResponse(BaseModel):
    """Read model — plain types, no input rules, so a legacy row that predates a
    rule (an unrounded rate, say) still loads."""

    id: UUID
    created_at: datetime
    updated_at: datetime
    name: str
    work_email: str | None = None
    work_phone: str | None = None
    job_title: str | None = None
    manager_id: UUID | None = None
    consultant_manager_id: UUID | None = None
    partner_id: UUID | None = None
    hourly_rate: float | None = None
    daily_rate: float | None = None
    currency: str = "USD"
    start_date: date | None = None
    end_date: date | None = None
    status: ConsultantStatus
    notes: str | None = None
    manager: ManagerSummary | None = None
    consultant_manager: ManagerSummary | None = None
    partner: PartnerSummary | None = None
    user_id: UUID | None = None
    employee_id: UUID | None = None
    linked_user: LinkedUserSummary | None = Field(
        default=None, validation_alias="linked_user_ref"
    )
    linked_employee: LinkedEmployeeSummary | None = Field(
        default=None, validation_alias="linked_employee_ref"
    )
    photo: str | None = None
    photo_source: PhotoSource | None = None
    tags: list[TagSummary] = []
    experience: list[CvExperienceResponse] = []
    education: list[CvEducationResponse] = []
    professional_orgs: list[CvSimpleItemResponse] = []
    publications: list[CvSimpleItemResponse] = []
    courses: list[CvSimpleItemResponse] = []

    model_config = ConfigDict(from_attributes=True)


class LinkableUser(BaseModel):
    """An account the consultant form's "Linked user" picker can offer."""

    id: UUID
    name: str
    email: str


class LinkPartnerRequest(BaseModel):
    partner_id: UUID


# ── Org Chart ──────────────────────────────────────────────────────────────────


class ConsultantOrgChartVariant(str, Enum):
    standard = "standard"
    with_images = "with_images"
    redacted = "redacted"


class ConsultantOrgChartNode(BaseModel):
    id: str
    name: str
    job_title: str | None = None
    avatar: str | None = None
    manager_id: str | None = None


class ConsultantOrgChartDataResponse(BaseModel):
    variant: ConsultantOrgChartVariant
    records: list | None = None
    # "rules": records were laid out from the layout rules, not a saved
    # layout — there is nothing to drag or rebuild.
    layout_mode: OrgChartLayoutMode = OrgChartLayoutMode.manual


class ConsultantOrgChartSaveRequest(BaseModel):
    records: list


class ConsultantOrgChartSignatureResponse(BaseModel):
    signed: bool
    signed_by_name: str | None = None
    signed_by_title: str | None = None
    signed_at: datetime | None = None
    signature: str | None = None


class ConsultantOrgChartSignRequest(BaseModel):
    signature: str = Field(min_length=1)
    pin: str = Field(min_length=4, max_length=6)
