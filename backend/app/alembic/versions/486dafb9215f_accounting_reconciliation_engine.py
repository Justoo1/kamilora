"""accounting reconciliation engine

Revision ID: 486dafb9215f
Revises: 4bc2299e3f39
Create Date: 2026-10-27 16:45:23.723070

Adds the invoice <-> payment/credit-note reconciliation engine (matching
codes, outstanding credits): ``acc_full_reconciles``, ``acc_partial_reconciles``,
``acc_reconciliation_log``, five new columns on ``account_move_lines``, and a
dedicated sequence for matching codes (``A<n>``).

Backfill, in order:

1. Every existing line's ``amount_residual`` starts equal to its raw balance
   (``debit - credit``) -- the baseline before any partial exists.
2. Every existing posted ``Payment`` with an invoice already carries, 1:1,
   the exact amount it settled (``Payment.amount`` / ``Payment.invoice_id``)
   -- so for each one, in the order it was created, this calls the very same
   ``reconciliation.reconcile()`` the app uses going forward, pairing the
   payment's own settlement line against the invoice's. This is what makes
   the new, derived-from-partials ``amount_residual`` agree with the
   existing, directly-decremented ``Invoice.amount_residual`` for every
   historical payment, and gives historical payments their matching codes
   too, through the one code path both backfilled and future rows go
   through.

Hand-written: the backfill reuses application code (``reconciliation.py``),
which autogenerate cannot produce. A payment that fails to pair for any
reason is skipped and logged rather than aborting the whole backfill --
existing behaviour (``Invoice.amount_residual``) is untouched either way, so
a skipped payment only means it won't have a matching code yet.
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "486dafb9215f"
down_revision: str | Sequence[str] | None = "4bc2299e3f39"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTION_ENUM = "acc_reconciliation_action_enum"
SEQUENCE_NAME = "acc_matching_code_seq"

logger = logging.getLogger(__name__)


def upgrade() -> None:
    bind = op.get_bind()

    action_enum = postgresql.ENUM(
        "reconcile", "unreconcile", name=ACTION_ENUM, create_type=False
    )
    action_enum.create(bind, checkfirst=True)

    op.execute(f"CREATE SEQUENCE IF NOT EXISTS {SEQUENCE_NAME}")

    op.create_table(
        "acc_full_reconciles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.Column("exchange_move_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["exchange_move_id"], ["account_moves.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "name", name="uq_acc_full_reconcile_name_per_company"
        ),
    )
    op.create_index(op.f("ix_acc_full_reconciles_id"), "acc_full_reconciles", ["id"])
    op.create_index(
        op.f("ix_acc_full_reconciles_company_id"), "acc_full_reconciles", ["company_id"]
    )

    op.create_table(
        "acc_partial_reconciles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("debit_line_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("credit_line_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("amount_currency", sa.Numeric(18, 6), nullable=True),
        sa.Column("max_date", sa.Date(), nullable=False),
        sa.Column("full_reconcile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["debit_line_id"], ["account_move_lines.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["credit_line_id"], ["account_move_lines.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["full_reconcile_id"], ["acc_full_reconciles.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "amount > 0", name="ck_acc_partial_reconcile_amount_positive"
        ),
        sa.CheckConstraint(
            "debit_line_id <> credit_line_id",
            name="ck_acc_partial_reconcile_distinct_lines",
        ),
    )
    op.create_index(
        op.f("ix_acc_partial_reconciles_id"), "acc_partial_reconciles", ["id"]
    )
    op.create_index(
        op.f("ix_acc_partial_reconciles_company_id"),
        "acc_partial_reconciles",
        ["company_id"],
    )
    op.create_index(
        "ix_acc_partial_reconciles_debit_line",
        "acc_partial_reconciles",
        ["debit_line_id"],
    )
    op.create_index(
        "ix_acc_partial_reconciles_credit_line",
        "acc_partial_reconciles",
        ["credit_line_id"],
    )
    op.create_index(
        "ix_acc_partial_reconciles_full_reconcile",
        "acc_partial_reconciles",
        ["full_reconcile_id"],
    )

    op.create_table(
        "acc_reconciliation_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", action_enum, nullable=False),
        sa.Column("line_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "partial_ids", postgresql.JSONB(), nullable=False, server_default="[]"
        ),
        sa.Column("matching_code", sa.String(length=20), nullable=True),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_acc_reconciliation_log_id"), "acc_reconciliation_log", ["id"]
    )
    op.create_index(
        op.f("ix_acc_reconciliation_log_company_id"),
        "acc_reconciliation_log",
        ["company_id"],
    )
    op.create_index(
        "ix_acc_reconciliation_log_company_at",
        "acc_reconciliation_log",
        ["company_id", "created_at"],
    )

    op.add_column(
        "account_move_lines",
        sa.Column(
            "amount_residual", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "account_move_lines",
        sa.Column("amount_residual_currency", sa.Numeric(18, 6), nullable=True),
    )
    op.add_column(
        "account_move_lines",
        sa.Column("full_reconcile_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "account_move_lines",
        sa.Column("matching_number", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "account_move_lines", sa.Column("date_maturity", sa.Date(), nullable=True)
    )
    op.create_foreign_key(
        "fk_account_move_lines_full_reconcile_id",
        "account_move_lines",
        "acc_full_reconciles",
        ["full_reconcile_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_account_move_lines_matching_number",
        "account_move_lines",
        ["matching_number"],
    )
    op.create_index(
        "ix_account_move_lines_account_reconciled_partner",
        "account_move_lines",
        ["account_id", "reconciled", "partner_id"],
    )
    op.create_index(
        "ix_account_move_lines_open_items",
        "account_move_lines",
        ["account_id", "partner_id"],
        postgresql_where=sa.text("reconciled = false AND amount_residual <> 0"),
    )

    # ── Backfill ──────────────────────────────────────────────────────────
    op.execute("UPDATE account_move_lines SET amount_residual = debit - credit")

    from sqlalchemy.orm import Session

    from api.v1.accounting import reconciliation
    from api.v1.accounting.models import (
        Account,
        AccountMoveLine,
        Invoice,
        Payment,
        PaymentState,
    )

    session = Session(bind=bind)
    payments = (
        session.query(Payment)
        .filter(Payment.state == PaymentState.posted, Payment.invoice_id.isnot(None))
        .order_by(Payment.created_at)
        .all()
    )
    paired = 0
    for payment in payments:
        invoice = (
            session.query(Invoice).filter(Invoice.id == payment.invoice_id).first()
        )
        if invoice is None or invoice.move_id is None or payment.move_id is None:
            continue
        invoice_line = (
            session.query(AccountMoveLine)
            .join(Account, AccountMoveLine.account_id == Account.id)
            .filter(
                AccountMoveLine.move_id == invoice.move_id,
                Account.is_reconcilable.is_(True),
            )
            .first()
        )
        if invoice_line is None:
            continue
        payment_line = (
            session.query(AccountMoveLine)
            .filter(
                AccountMoveLine.move_id == payment.move_id,
                AccountMoveLine.account_id == invoice_line.account_id,
            )
            .first()
        )
        if payment_line is None or invoice_line.reconciled or payment_line.reconciled:
            continue
        try:
            reconciliation.reconcile(
                session,
                company_id=payment.company_id,
                line_ids=[invoice_line.id, payment_line.id],
                user_id=None,
                amount_limit=payment.amount,
            )
            paired += 1
        except Exception:
            session.rollback()
            logger.warning(
                "Backfill: could not auto-reconcile payment %s against invoice %s",
                payment.id,
                invoice.id,
                exc_info=True,
            )
    session.commit()
    logger.info("Backfill: reconciled %d historical payment(s)", paired)


def downgrade() -> None:
    op.drop_index("ix_account_move_lines_open_items", table_name="account_move_lines")
    op.drop_index(
        "ix_account_move_lines_account_reconciled_partner",
        table_name="account_move_lines",
    )
    op.drop_index(
        "ix_account_move_lines_matching_number", table_name="account_move_lines"
    )
    op.drop_constraint(
        "fk_account_move_lines_full_reconcile_id",
        "account_move_lines",
        type_="foreignkey",
    )
    op.drop_column("account_move_lines", "date_maturity")
    op.drop_column("account_move_lines", "matching_number")
    op.drop_column("account_move_lines", "full_reconcile_id")
    op.drop_column("account_move_lines", "amount_residual_currency")
    op.drop_column("account_move_lines", "amount_residual")

    op.drop_index(
        "ix_acc_reconciliation_log_company_at", table_name="acc_reconciliation_log"
    )
    op.drop_index(
        op.f("ix_acc_reconciliation_log_company_id"),
        table_name="acc_reconciliation_log",
    )
    op.drop_index(
        op.f("ix_acc_reconciliation_log_id"), table_name="acc_reconciliation_log"
    )
    op.drop_table("acc_reconciliation_log")

    op.drop_index(
        "ix_acc_partial_reconciles_full_reconcile",
        table_name="acc_partial_reconciles",
    )
    op.drop_index(
        "ix_acc_partial_reconciles_credit_line", table_name="acc_partial_reconciles"
    )
    op.drop_index(
        "ix_acc_partial_reconciles_debit_line", table_name="acc_partial_reconciles"
    )
    op.drop_index(
        op.f("ix_acc_partial_reconciles_company_id"),
        table_name="acc_partial_reconciles",
    )
    op.drop_index(
        op.f("ix_acc_partial_reconciles_id"), table_name="acc_partial_reconciles"
    )
    op.drop_table("acc_partial_reconciles")

    op.drop_index(
        op.f("ix_acc_full_reconciles_company_id"), table_name="acc_full_reconciles"
    )
    op.drop_index(op.f("ix_acc_full_reconciles_id"), table_name="acc_full_reconciles")
    op.drop_table("acc_full_reconciles")

    op.execute(f"DROP SEQUENCE IF EXISTS {SEQUENCE_NAME}")
    op.execute(f"DROP TYPE IF EXISTS {ACTION_ENUM}")
