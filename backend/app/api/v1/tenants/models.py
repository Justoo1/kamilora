"""Many schools on one server (Phase 15) — ORM models (tables ``tnt_*``).

Platform tables, kept by the operators who run the server, not by any one
school. They inherit ``CoreModel`` and name their school ``school_id`` (a
company), never ``company_id``: the per-school export and deletion walk every
table with a ``company_id`` column, and these rows are about a school rather
than its own data. An account and its history outlive the school's deletion
(``school_id`` set to NULL, the name kept in ``school_name``).

- ``TntSettings``: one row: the billing company, sign-up, the grace periods.
- ``TntPlan``: what a school pays and the limits it gets.
- ``TntAccount``: one per school: plan, state, the date it is covered until.
- ``TntInvoice``: an invoice the billing company issued for a school's period.
- ``TntEvent``: a school's history, some of it shown to the school.
- ``TntSignup``: a sign-up waiting for its emailed code.
- ``TntStorageObject``: every stored file, by school (storage use, export).
- ``TntExport``: a requested export of a school's data.
"""

import enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import relationship

from core.model import CoreModel


class AccountState(str, enum.Enum):
    """Where a school stands.

    trial and active work fully; read_only signs in and reads, saves nothing;
    off and closed answer nothing but sign-in, the school's own subscription
    and export. closed is a school that left: deleted for good after
    ``delete_after``."""

    trial = "trial"
    active = "active"
    read_only = "read_only"
    off = "off"
    closed = "closed"


STATE_LABELS = {
    AccountState.trial: "Trial",
    AccountState.active: "Active",
    AccountState.read_only: "Read-only",
    AccountState.off: "Switched off",
    AccountState.closed: "Closed",
}


class SignupVia(str, enum.Enum):
    self_serve = "self_serve"
    operator = "operator"
    existing = "existing"


class ExportState(str, enum.Enum):
    queued = "queued"
    running = "running"
    ready = "ready"
    failed = "failed"


class TntSettings(CoreModel):
    __tablename__ = "tnt_settings"

    # The company that runs the server and bills the schools (its Accounting
    # issues the invoices, its Paystack settings take the payments).
    billing_company_id = Column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    signup_enabled = Column(Boolean, nullable=False, server_default=text("true"))
    default_plan_id = Column(
        UUID(as_uuid=True), ForeignKey("tnt_plans.id", ondelete="SET NULL")
    )
    grace_days = Column(Integer, nullable=False, server_default="14")
    read_only_days = Column(Integer, nullable=False, server_default="30")
    delete_after_days = Column(Integer, nullable=False, server_default="90")
    invoice_days_before = Column(Integer, nullable=False, server_default="14")
    # In the billing company: where subscription income is booked and the
    # sales journal its invoices go in.
    income_account_id = Column(UUID(as_uuid=True))
    journal_id = Column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint("grace_days BETWEEN 0 AND 365", name="ck_tnt_grace_days"),
        CheckConstraint(
            "read_only_days BETWEEN 0 AND 365", name="ck_tnt_read_only_days"
        ),
        CheckConstraint(
            "delete_after_days BETWEEN 30 AND 3650", name="ck_tnt_delete_after_days"
        ),
        CheckConstraint(
            "invoice_days_before BETWEEN 0 AND 90", name="ck_tnt_invoice_days_before"
        ),
    )


class TntPlan(CoreModel):
    __tablename__ = "tnt_plans"

    code = Column(String(32), nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(Text)
    active = Column(Boolean, nullable=False, server_default=text("true"))
    # Offered on the public sign-up page.
    public = Column(Boolean, nullable=False, server_default=text("false"))
    sort = Column(Integer, nullable=False, server_default="0")
    period_months = Column(Integer, nullable=False, server_default="12")
    trial_days = Column(Integer, nullable=False, server_default="30")
    # In the billing company's currency.
    base_price = Column(Numeric(12, 2), nullable=False, server_default="0")
    per_student_price = Column(Numeric(12, 2), nullable=False, server_default="0")
    # Limits: NULL = none.
    max_students = Column(Integer)
    max_staff = Column(Integer)
    max_storage_mb = Column(Integer)
    # Launcher ids the plan includes; NULL = every app.
    apps = Column(ARRAY(String(64)))

    __table_args__ = (
        Index("uq_tnt_plans_code", text("lower(code)"), unique=True),
        CheckConstraint(
            "period_months IN (1, 3, 4, 6, 12)", name="ck_tnt_plans_period"
        ),
        CheckConstraint("trial_days BETWEEN 0 AND 365", name="ck_tnt_plans_trial"),
        CheckConstraint(
            "base_price >= 0 AND per_student_price >= 0", name="ck_tnt_plans_price"
        ),
        CheckConstraint(
            "(max_students IS NULL OR max_students >= 0) AND "
            "(max_staff IS NULL OR max_staff >= 0) AND "
            "(max_storage_mb IS NULL OR max_storage_mb >= 0)",
            name="ck_tnt_plans_limits",
        ),
    )


class TntAccount(CoreModel):
    __tablename__ = "tnt_accounts"

    school_id = Column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    # Kept for after the school's data is deleted.
    school_name = Column(String(200), nullable=False)
    plan_id = Column(UUID(as_uuid=True), ForeignKey("tnt_plans.id"))
    # The plan from the next period on (a school changing plan mid-period).
    next_plan_id = Column(UUID(as_uuid=True), ForeignKey("tnt_plans.id"))
    state = Column(
        Enum(AccountState, name="tnt_account_state"),
        nullable=False,
        server_default=AccountState.active.value,
    )
    state_since = Column(DateTime(timezone=True), server_default=text("now()"))
    state_reason = Column(Text)
    # Set by an operator: the daily job leaves the state as it is.
    held = Column(Boolean, nullable=False, server_default=text("false"))
    # The last day the school is paid (or on trial) for. NULL = no end (a
    # school with no plan, such as the company that runs the server).
    covered_until = Column(Date)
    closed_at = Column(DateTime(timezone=True))
    delete_after = Column(Date)
    deleted_at = Column(DateTime(timezone=True))
    # Support access granted by the school, until this moment.
    support_until = Column(DateTime(timezone=True))
    # The school as a customer of the billing company.
    customer_partner_id = Column(UUID(as_uuid=True))
    signed_up_via = Column(
        Enum(SignupVia, name="tnt_signup_via"),
        nullable=False,
        server_default=SignupVia.existing.value,
    )
    setup_done_at = Column(DateTime(timezone=True))
    # Reminder emails already sent for the current period ("trial_7", ...).
    notices_sent = Column(ARRAY(String(32)), nullable=False, server_default="{}")

    plan = relationship("TntPlan", foreign_keys=[plan_id])
    next_plan = relationship("TntPlan", foreign_keys=[next_plan_id])

    __table_args__ = (
        Index(
            "uq_tnt_accounts_school",
            "school_id",
            unique=True,
            postgresql_where=text("school_id IS NOT NULL"),
        ),
    )


class TntInvoice(CoreModel):
    __tablename__ = "tnt_invoices"

    account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tnt_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The billing company's Accounting invoice.
    invoice_id = Column(UUID(as_uuid=True), nullable=False)
    plan_id = Column(UUID(as_uuid=True), ForeignKey("tnt_plans.id"))
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)
    students = Column(Integer, nullable=False, server_default="0")
    amount = Column(Numeric(12, 2), nullable=False)
    # covered_until was moved to period_end when it was paid.
    applied_at = Column(DateTime(timezone=True))
    # Emailed to the school's administrators (once).
    emailed_at = Column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_tnt_invoices_period", "account_id", "period_start", unique=True),
        Index("uq_tnt_invoices_invoice", "invoice_id", unique=True),
    )


class TntEvent(CoreModel):
    __tablename__ = "tnt_events"

    account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tnt_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id = Column(UUID(as_uuid=True))
    actor_name = Column(String(200))
    kind = Column(String(32), nullable=False)
    body = Column(Text, nullable=False)
    # Shown to the school's administrators (support visits, exports, state).
    visible_to_school = Column(Boolean, nullable=False, server_default=text("false"))


class TntSignup(CoreModel):
    __tablename__ = "tnt_signups"

    email = Column(String(254), nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    # The emailed code's secret (Fernet-encrypted, as users.secret).
    secret = Column(String(255), nullable=False)
    data = Column(JSONB, nullable=False)
    attempts = Column(Integer, nullable=False, server_default="0")
    expires_at = Column(DateTime(timezone=True), nullable=False)


class TntStorageObject(CoreModel):
    __tablename__ = "tnt_storage_objects"

    school_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    backend = Column(String(16), nullable=False)
    key = Column(String(1024), nullable=False)
    size = Column(BigInteger, nullable=False, server_default="0")

    __table_args__ = (
        Index("uq_tnt_storage_objects_key", "backend", "key", unique=True),
    )


class TntExport(CoreModel):
    __tablename__ = "tnt_exports"

    school_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_by_id = Column(UUID(as_uuid=True))
    requested_by_name = Column(String(200))
    state = Column(
        Enum(ExportState, name="tnt_export_state"),
        nullable=False,
        server_default=ExportState.queued.value,
    )
    backend = Column(String(16))
    key = Column(String(1024))
    size = Column(BigInteger)
    error = Column(Text)
    finished_at = Column(DateTime(timezone=True))
    expires_at = Column(DateTime(timezone=True))
