"""Add Study Radar customer advances, and drop the cached deferred balance.

Spec 9.3. The legacy system had no notion of an advance at all: it inferred
"deferred revenue" from ``invoiced > recognised``, which is a different fact —
that a study was billed ahead of the work, not that a sponsor's cash is sitting
against it. Real money received before an invoice exists is a liability, and now
has a table and an accounting entry of its own.

Two constraints carry the weight:

* ``ck_sr_advance_balance_within_amount`` — an advance cannot be applied for
  more than was received, enforced at the database rather than by a service
  remembering to check.
* ``ck_sr_advance_application_target`` — spec 9.3's mutual exclusivity. An
  application against an invoice must name one; a direct recognition must not.
  Either half alone would post to the wrong account.

``sr_study_financials.deferred_revenue_balance`` goes in the same revision. A
study's unapplied balance is now ``SUM(remaining_balance)`` over its advances,
summed on read. Keeping the column would leave a second figure for the same
money, free to drift from the liability account it mirrors — spec 5.3's third
defect in a new place.

Revision ID: c40eedcfe652
Revises: 2c71764ff085
Create Date: 2026-09-17
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c40eedcfe652"
down_revision = "2c71764ff085"
branch_labels = None
depends_on = None

ADVANCE_STATUSES = ("open", "partially_applied", "applied", "closed")
APPLIED_TO = ("invoice", "direct_recognition")


def _enum(name: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{v}'" for v in values)
    return (
        f"DO $$ BEGIN CREATE TYPE {name} AS ENUM ({joined}); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
            nullable=True,
        ),
    ]


def upgrade() -> None:
    op.execute(_enum("sr_advance_status_enum", ADVANCE_STATUSES))
    op.execute(_enum("sr_advance_applied_to_enum", APPLIED_TO))

    # ── sr_customer_advance ───────────────────────────────────────────────────
    op.create_table(
        "sr_customer_advance",
        *_base_columns(),
        # RESTRICT: an advance is real money in a liability account, and
        # deleting a study must not silently take it with it.
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "partner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(16, 2), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), nullable=False, server_default="USD"
        ),
        sa.Column("received_date", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(length=255), nullable=True),
        # Kept on the row because every later application has to credit its way
        # back out of the same account, whatever the configuration says by then.
        sa.Column(
            "liability_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "move_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("account_moves.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("remaining_balance", sa.Numeric(16, 2), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(name="sr_advance_status_enum", create_type=False),
            nullable=False,
            server_default="open",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("amount > 0", name="ck_sr_advance_amount_positive"),
        # The guard that matters: an advance cannot be applied for more than was
        # received.
        sa.CheckConstraint(
            "remaining_balance >= 0 AND remaining_balance <= amount",
            name="ck_sr_advance_balance_within_amount",
        ),
    )
    # `BaseModel.company_id` is `index=True`, so the models expect
    # `ix_<table>_company_id` by that exact name. Spelled out here rather than
    # left implicit, because a migration creates only what it says.
    op.create_index(
        "ix_sr_customer_advance_company_id", "sr_customer_advance", ["company_id"]
    )
    op.create_index(
        "ix_sr_advance_company_status",
        "sr_customer_advance",
        ["company_id", "status"],
    )
    op.create_index(
        "ix_sr_advance_study", "sr_customer_advance", ["study_id", "status"]
    )
    op.create_index(
        "ix_sr_advance_partner", "sr_customer_advance", ["company_id", "partner_id"]
    )

    # ── sr_advance_application ────────────────────────────────────────────────
    op.create_table(
        "sr_advance_application",
        *_base_columns(),
        sa.Column(
            "advance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_customer_advance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "applied_to",
            postgresql.ENUM(name="sr_advance_applied_to_enum", create_type=False),
            nullable=False,
        ),
        # RESTRICT: an invoice an advance was applied against is part of that
        # application's meaning.
        sa.Column(
            "invoice_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("invoices.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("amount", sa.Numeric(16, 2), nullable=False),
        sa.Column(
            "applied_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "applied_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "move_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("account_moves.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_sr_advance_application_positive"),
        # Spec 9.3's mutual exclusivity, in Postgres rather than only in a
        # service. Either half alone would post to the wrong account.
        sa.CheckConstraint(
            "(applied_to = 'invoice' AND invoice_id IS NOT NULL) "
            "OR (applied_to = 'direct_recognition' AND invoice_id IS NULL)",
            name="ck_sr_advance_application_target",
        ),
    )
    op.create_index(
        "ix_sr_advance_application_company_id", "sr_advance_application", ["company_id"]
    )
    op.create_index(
        "ix_sr_advance_application_advance",
        "sr_advance_application",
        ["advance_id", "applied_at"],
    )
    op.create_index(
        "ix_sr_advance_application_invoice", "sr_advance_application", ["invoice_id"]
    )

    # ── The cached balance goes ───────────────────────────────────────────────
    op.drop_constraint(
        "ck_sr_study_financials_non_negative", "sr_study_financials", type_="check"
    )
    op.create_check_constraint(
        "ck_sr_study_financials_non_negative",
        "sr_study_financials",
        "base_study_value >= 0",
    )
    op.drop_column("sr_study_financials", "deferred_revenue_balance")


def downgrade() -> None:
    op.add_column(
        "sr_study_financials",
        sa.Column(
            "deferred_revenue_balance",
            sa.Numeric(16, 2),
            nullable=False,
            server_default="0",
        ),
    )
    op.drop_constraint(
        "ck_sr_study_financials_non_negative", "sr_study_financials", type_="check"
    )
    op.create_check_constraint(
        "ck_sr_study_financials_non_negative",
        "sr_study_financials",
        "base_study_value >= 0 AND deferred_revenue_balance >= 0",
    )

    op.drop_table("sr_advance_application")
    op.drop_table("sr_customer_advance")

    op.execute("DROP TYPE IF EXISTS sr_advance_applied_to_enum")
    op.execute("DROP TYPE IF EXISTS sr_advance_status_enum")
