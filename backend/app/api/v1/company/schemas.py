from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class CompanyBase(BaseModel):
    company_name: str | None = Field(default=None, max_length=200)
    tagline: str | None = Field(default=None, max_length=500)
    website: str | None = Field(default=None, max_length=2048)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    fax: str | None = Field(default=None, max_length=32)

    address_line1: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, max_length=100)

    default_currency: str | None = Field(default=None, max_length=3)
    fiscal_year_end: str | None = Field(default=None, max_length=20)
    tax_id: str | None = Field(default=None, max_length=64)
    registration_number: str | None = Field(default=None, max_length=64)
    default_terms_and_conditions: str | None = Field(default=None)
    expiration_duration: int | None = Field(default=None, ge=0)

    primary_color: str | None = Field(default=None, max_length=20)
    secondary_color: str | None = Field(default=None, max_length=20)
    accent_color: str | None = Field(default=None, max_length=20)

    # Localization
    timezone: str | None = Field(default=None, max_length=64)
    language: str | None = Field(default=None, max_length=16)
    date_format: str | None = Field(default=None, max_length=16)
    number_format: str | None = Field(default=None, max_length=16)
    decimal_accuracy: int | None = None


class CompanyUpdate(CompanyBase):
    pass


class CompanyResponse(CompanyBase):
    id: UUID
    logo: str | None = None
    favicon: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SequenceConfigItem(BaseModel):
    """Configuration for a single model's sequence numbering."""

    prefix: str = Field(default="", max_length=50)
    suffix: str = Field(default="", max_length=50)
    padding: int = Field(default=5, ge=1, le=20)
    separator: str = Field(default="/", max_length=5)
    reset_frequency: str = Field(default="yearly", pattern="^(yearly|daily|none)$")


class SequenceConfigResponse(BaseModel):
    """Sequence config for a specific model."""

    model_code: str
    prefix: str
    suffix: str
    padding: int
    separator: str
    reset_frequency: str

    class Config:
        from_attributes = True


class SequenceNumberConfigResponse(BaseModel):
    """Complete sequence configuration for all document types."""

    po: SequenceConfigItem
    so: SequenceConfigItem
    bill: SequenceConfigItem
    rinv: SequenceConfigItem
    rbill: SequenceConfigItem
    pay: SequenceConfigItem
    stm: SequenceConfigItem
    misc: SequenceConfigItem
    invoice: SequenceConfigItem

    class Config:
        from_attributes = True


class SequenceNumberConfigUpdate(BaseModel):
    """Update sequence configuration for specific models."""

    po: SequenceConfigItem | None = None
    so: SequenceConfigItem | None = None
    bill: SequenceConfigItem | None = None
    rinv: SequenceConfigItem | None = None
    rbill: SequenceConfigItem | None = None
    pay: SequenceConfigItem | None = None
    stm: SequenceConfigItem | None = None
    misc: SequenceConfigItem | None = None
    invoice: SequenceConfigItem | None = None


# ── Email Configuration (Settings → Technical; core/email_settings.py) ────────


class EmailKindSetting(BaseModel):
    key: str
    area: str
    label: str
    description: str
    enabled: bool
    # False = no administrator has switched it; it follows `default_enabled`.
    customized: bool


class EmailSettingsResponse(BaseModel):
    # EMAIL_NOTIFICATIONS_DEFAULT: what a kind nobody has switched does.
    default_enabled: bool
    kinds: list[EmailKindSetting]
    updated_by_name: str | None = None
    updated_at: datetime | None = None


class EmailSettingsUpdate(BaseModel):
    # Kind key → on/off. Only the kinds sent change.
    settings: dict[str, bool] = Field(max_length=64)


# ── Apps (Settings → Apps) ────────────────────────────────────────────────────


class CompanyAppsResponse(BaseModel):
    """Which apps the company uses, and what it may choose from.

    All ids are launcher ids (frontend/lib/apps-registry.ts). ``None`` means
    "no restriction" at that level (see core/apps.py).
    """

    # What the company chose. None = every app the deployment offers.
    installed_apps: list[str] | None
    # What this deployment offers at all (config.ENABLED_APPS). None = all.
    offered_apps: list[str] | None
    # Always installed; the page shows them locked on.
    core_apps: list[str]
    # The school's plan leaves some apps out (Phase 15): the page says so.
    plan_limits_apps: bool = False


class CompanyAppsUpdate(BaseModel):
    # None = go back to "every app the deployment offers".
    installed_apps: list[str] | None = Field(default=None, max_length=200)


# ── Payment details (invoice remittance) ──────────────────────────────────────


class CompanyPaymentDetails(BaseModel):
    """Bank and remittance details printed on customer invoices. Every field is
    optional; blank or whitespace-only clears it. Admin-only to read and
    write, unlike GET /company, which every signed-in user can read."""

    bank_name: str | None = Field(default=None, max_length=200)
    bank_account_name: str | None = Field(default=None, max_length=200)
    bank_account_number: str | None = Field(default=None, max_length=64)
    bank_branch_code: str | None = Field(default=None, max_length=64)
    bank_swift_code: str | None = Field(default=None, max_length=16)
    payment_instructions: str | None = Field(default=None, max_length=4000)

    model_config = {"from_attributes": True}


OFFLINE_MAX_DAYS_LIMIT = 90


OFFLINE_MAX_DAYS_LABEL = "Days a device may go without syncing"


class CompanyOfflineSettings(BaseModel):
    """Working with no connection: whether devices may be set up for it, and
    how long a device may go without syncing before it wipes what it holds.
    Every signed-in user can read it (their device follows it); only an
    administrator changes it."""

    offline_allowed: bool = True
    offline_max_days: int = 14

    model_config = {"from_attributes": True}

    @field_validator("offline_max_days")
    @classmethod
    def _days_in_range(cls, days: int) -> int:
        # Named as the settings page names the field, not "Offline max days".
        label = OFFLINE_MAX_DAYS_LABEL
        if days < 1:
            raise ValueError(f"{label} must be 1 or more.")
        if days > OFFLINE_MAX_DAYS_LIMIT:
            raise ValueError(f"{label} must be {OFFLINE_MAX_DAYS_LIMIT} or less.")
        return days
