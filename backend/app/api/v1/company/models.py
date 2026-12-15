from sqlalchemy import (
    UUID,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY

from core.model import BaseModel, CoreModel


class Company(CoreModel):
    """Singleton company/organisation record.

    Inherits from BaseModel (not TenantModel) because the Company IS the
    tenant root — it cannot reference itself.
    """

    __tablename__ = "companies"

    # Identity
    company_name = Column(String(200), nullable=False, default="My Organisation")
    tagline = Column(String(500), nullable=True)
    website = Column(String(2048), nullable=True)
    email = Column(String(254), nullable=True)
    phone = Column(String(32), nullable=True)
    fax = Column(String(32), nullable=True)

    # Address
    address_line1 = Column(String(255), nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    postal_code = Column(String(20), nullable=True)
    country = Column(String(100), nullable=True)

    # Financial & Legal
    default_currency = Column(String(3), nullable=True, default="USD")
    fiscal_year_end = Column(String(20), nullable=True, default="December")
    tax_id = Column(String(64), nullable=True)
    registration_number = Column(String(64), nullable=True)
    default_terms_and_conditions = Column(Text, nullable=True)
    expiration_duration = Column(Integer, nullable=True, default=90)

    # Payment details printed on the invoice's remittance page. All optional:
    # a company that leaves them blank gets a page naming the payee and its
    # address only. `bank_branch_code` is whatever the bank's country uses to
    # route a payment (US ABA routing number, UK sort code, Kenyan/Ghanaian
    # bank branch code).
    bank_name = Column(String(200), nullable=True)
    bank_account_name = Column(String(200), nullable=True)
    bank_account_number = Column(String(64), nullable=True)
    bank_branch_code = Column(String(64), nullable=True)
    bank_swift_code = Column(String(16), nullable=True)
    payment_instructions = Column(Text, nullable=True)

    # Branding — file paths served via /uploads
    logo = Column(String(2048), nullable=True)
    favicon = Column(String(2048), nullable=True)

    # Branding — hex color strings e.g. "#ef5425"
    primary_color = Column(String(20), nullable=True, default="#ef5425")
    secondary_color = Column(String(20), nullable=True)
    accent_color = Column(String(20), nullable=True)

    # Localization — system-wide defaults applied to all users
    timezone = Column(String(64), nullable=True, default="UTC")
    language = Column(String(16), nullable=True, default="en_US")
    date_format = Column(String(16), nullable=True, default="MM/DD/YYYY")
    number_format = Column(String(16), nullable=True, default="1,000.00")
    decimal_accuracy = Column(Integer, nullable=True, default=2)

    # Synapse — company-wide message-retention policy (days). Null = disabled
    # (messages are kept forever). Owned exclusively by the synapse module's
    # own settings endpoints (services.get_retention_settings /
    # update_retention_settings) — deliberately NOT exposed via
    # CompanyBase/CompanyUpdate/PATCH /company/update, whose Form-field
    # "None = not sent" convention can't represent "explicitly clear".
    synapse_message_retention_days = Column(Integer, nullable=True)

    # Synapse — reply/read reminder-email timeout (minutes). Null = disabled.
    # Same ownership convention as synapse_message_retention_days above.
    synapse_reply_reminder_minutes = Column(Integer, nullable=True)

    # Synapse — AI catch-up (ADR 0001 D12). Off until an administrator turns it
    # on in Settings → Technical → Synapse, because it sends message text to the
    # configured AI provider. Same ownership convention as above.
    synapse_ai_catchup_enabled = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # Apps this company uses (Settings → Apps), as launcher ids
    # (frontend/lib/apps-registry.ts). NULL = every app the deployment offers
    # (config.ENABLED_APPS), so a company that never chose keeps everything.
    # Owned by the company module's /apps endpoints and core/apps.py, not
    # PATCH /company/update (same reason as the Synapse columns above).
    installed_apps = Column(ARRAY(String(64)), nullable=True)

    # Working with no connection (registers, score entry, read-only School
    # data kept on a device). ``offline_allowed`` is the switch for the whole
    # company; a device still has to be set up by its user. A device that has
    # not synced for ``offline_max_days`` wipes what it holds.
    offline_allowed = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    offline_max_days = Column(
        Integer, nullable=False, default=14, server_default=text("14")
    )

    def __repr__(self):
        return f"<Company(name={self.company_name})>"


class SequenceConfig(CoreModel):
    """Sequence number formatting configuration (Odoo-style - one row per model per company)."""

    __tablename__ = "sequence_configs"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )
    model_code = Column(String(50), nullable=False)

    prefix = Column(String(50), nullable=False, default="")
    suffix = Column(String(50), nullable=False, default="")
    padding = Column(Integer, nullable=False, default=5)
    separator = Column(String(5), nullable=False, default="/")
    reset_frequency = Column(String(20), nullable=False, default="yearly")

    __table_args__ = (
        Index("ix_sequence_configs_company", "company_id"),
        Index("ix_sequence_configs_model", "model_code"),
    )


class EmailNotificationSetting(BaseModel):
    """One kind of notification email an administrator switched on or off on
    Settings → Technical → Email Configuration (core/email_settings.py). No
    row means the kind follows EMAIL_NOTIFICATIONS_DEFAULT."""

    __tablename__ = "email_notification_settings"

    category = Column(String(64), nullable=False)
    enabled = Column(Boolean, nullable=False)
    updated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "category", name="uq_email_notification_settings_kind"
        ),
    )
