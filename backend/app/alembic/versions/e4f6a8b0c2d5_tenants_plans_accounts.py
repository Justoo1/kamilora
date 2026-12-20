"""Phase 15b: plans, school accounts, billing and storage tables (tnt_*).

Every company that exists gets an account: active, no plan (no limits, never
billed or switched off by the daily job), signed up "existing". When there is
exactly one company it is also made the billing company (the one that runs the
server); with several, an operator picks it in the operator console.

Revision ID: e4f6a8b0c2d5
Revises: d3e5f7a9b1c4
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e4f6a8b0c2d5"
down_revision: str | None = "d3e5f7a9b1c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = [
    "tnt_invoices",
    "tnt_events",
    "tnt_storage_objects",
    "tnt_settings",
    "tnt_exports",
    "tnt_accounts",
    "tnt_signups",
    "tnt_plans",
]


def upgrade() -> None:
    op.create_table(
        "tnt_plans",
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "public", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column("period_months", sa.Integer(), server_default="12", nullable=False),
        sa.Column("trial_days", sa.Integer(), server_default="30", nullable=False),
        sa.Column(
            "base_price",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "per_student_price",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("max_students", sa.Integer(), nullable=True),
        sa.Column("max_staff", sa.Integer(), nullable=True),
        sa.Column("max_storage_mb", sa.Integer(), nullable=True),
        sa.Column("apps", postgresql.ARRAY(sa.String(length=64)), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(max_students IS NULL OR max_students >= 0) AND (max_staff IS NULL OR max_staff >= 0) AND (max_storage_mb IS NULL OR max_storage_mb >= 0)",
            name="ck_tnt_plans_limits",
        ),
        sa.CheckConstraint(
            "base_price >= 0 AND per_student_price >= 0", name="ck_tnt_plans_price"
        ),
        sa.CheckConstraint(
            "period_months IN (1, 3, 4, 6, 12)", name="ck_tnt_plans_period"
        ),
        sa.CheckConstraint("trial_days BETWEEN 0 AND 365", name="ck_tnt_plans_trial"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tnt_plans_id"), "tnt_plans", ["id"], unique=False)
    op.create_index(
        "uq_tnt_plans_code",
        "tnt_plans",
        [sa.literal_column("lower(code)")],
        unique=True,
    )
    op.create_table(
        "tnt_signups",
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("secret", sa.String(length=255), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_tnt_signups_email"), "tnt_signups", ["email"], unique=False
    )
    op.create_index(op.f("ix_tnt_signups_id"), "tnt_signups", ["id"], unique=False)
    op.create_table(
        "tnt_accounts",
        sa.Column("school_id", sa.UUID(), nullable=True),
        sa.Column("school_name", sa.String(length=200), nullable=False),
        sa.Column("plan_id", sa.UUID(), nullable=True),
        sa.Column("next_plan_id", sa.UUID(), nullable=True),
        sa.Column(
            "state",
            sa.Enum(
                "trial",
                "active",
                "read_only",
                "off",
                "closed",
                name="tnt_account_state",
            ),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "state_since",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column("state_reason", sa.Text(), nullable=True),
        sa.Column(
            "held", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("covered_until", sa.Date(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delete_after", sa.Date(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("support_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("customer_partner_id", sa.UUID(), nullable=True),
        sa.Column(
            "signed_up_via",
            sa.Enum("self_serve", "operator", "existing", name="tnt_signup_via"),
            server_default="existing",
            nullable=False,
        ),
        sa.Column("setup_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "notices_sent",
            postgresql.ARRAY(sa.String(length=32)),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["next_plan_id"],
            ["tnt_plans.id"],
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["tnt_plans.id"],
        ),
        sa.ForeignKeyConstraint(["school_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tnt_accounts_id"), "tnt_accounts", ["id"], unique=False)
    op.create_index(
        "uq_tnt_accounts_school",
        "tnt_accounts",
        ["school_id"],
        unique=True,
        postgresql_where=sa.text("school_id IS NOT NULL"),
    )
    op.create_table(
        "tnt_exports",
        sa.Column("school_id", sa.UUID(), nullable=False),
        sa.Column("requested_by_id", sa.UUID(), nullable=True),
        sa.Column("requested_by_name", sa.String(length=200), nullable=True),
        sa.Column(
            "state",
            sa.Enum("queued", "running", "ready", "failed", name="tnt_export_state"),
            server_default="queued",
            nullable=False,
        ),
        sa.Column("backend", sa.String(length=16), nullable=True),
        sa.Column("key", sa.String(length=1024), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["school_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tnt_exports_id"), "tnt_exports", ["id"], unique=False)
    op.create_index(
        op.f("ix_tnt_exports_school_id"), "tnt_exports", ["school_id"], unique=False
    )
    op.create_table(
        "tnt_settings",
        sa.Column("billing_company_id", sa.UUID(), nullable=True),
        sa.Column(
            "signup_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("default_plan_id", sa.UUID(), nullable=True),
        sa.Column("grace_days", sa.Integer(), server_default="14", nullable=False),
        sa.Column("read_only_days", sa.Integer(), server_default="30", nullable=False),
        sa.Column(
            "delete_after_days", sa.Integer(), server_default="90", nullable=False
        ),
        sa.Column(
            "invoice_days_before", sa.Integer(), server_default="14", nullable=False
        ),
        sa.Column("income_account_id", sa.UUID(), nullable=True),
        sa.Column("journal_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "delete_after_days BETWEEN 30 AND 3650", name="ck_tnt_delete_after_days"
        ),
        sa.CheckConstraint("grace_days BETWEEN 0 AND 365", name="ck_tnt_grace_days"),
        sa.CheckConstraint(
            "invoice_days_before BETWEEN 0 AND 90", name="ck_tnt_invoice_days_before"
        ),
        sa.CheckConstraint(
            "read_only_days BETWEEN 0 AND 365", name="ck_tnt_read_only_days"
        ),
        sa.ForeignKeyConstraint(
            ["billing_company_id"], ["companies.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["default_plan_id"], ["tnt_plans.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tnt_settings_id"), "tnt_settings", ["id"], unique=False)
    op.create_table(
        "tnt_storage_objects",
        sa.Column("school_id", sa.UUID(), nullable=False),
        sa.Column("backend", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=1024), nullable=False),
        sa.Column("size", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["school_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_tnt_storage_objects_id"), "tnt_storage_objects", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_tnt_storage_objects_school_id"),
        "tnt_storage_objects",
        ["school_id"],
        unique=False,
    )
    op.create_index(
        "uq_tnt_storage_objects_key",
        "tnt_storage_objects",
        ["backend", "key"],
        unique=True,
    )
    op.create_table(
        "tnt_events",
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("actor_name", sa.String(length=200), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "visible_to_school",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["tnt_accounts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_tnt_events_account_id"), "tnt_events", ["account_id"], unique=False
    )
    op.create_index(op.f("ix_tnt_events_id"), "tnt_events", ["id"], unique=False)
    op.create_table(
        "tnt_invoices",
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("plan_id", sa.UUID(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("students", sa.Integer(), server_default="0", nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["tnt_accounts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["tnt_plans.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tnt_invoices_id"), "tnt_invoices", ["id"], unique=False)
    op.create_index(
        "uq_tnt_invoices_invoice", "tnt_invoices", ["invoice_id"], unique=True
    )
    op.create_index(
        "uq_tnt_invoices_period",
        "tnt_invoices",
        ["account_id", "period_start"],
        unique=True,
    )

    op.execute(
        """
        INSERT INTO tnt_accounts (id, school_id, school_name, state, signed_up_via)
        SELECT gen_random_uuid(), c.id, c.company_name, 'active', 'existing'
        FROM companies c
        """
    )
    op.execute(
        """
        INSERT INTO tnt_settings (id, billing_company_id)
        SELECT gen_random_uuid(),
               CASE WHEN (SELECT count(*) FROM companies) = 1
                    THEN (SELECT id FROM companies LIMIT 1) END
        """
    )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)
    for enum_name in ("tnt_export_state", "tnt_signup_via", "tnt_account_state"):
        sa.Enum(name=enum_name).drop(op.get_bind(), checkfirst=True)
