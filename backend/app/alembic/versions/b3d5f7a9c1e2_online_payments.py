"""online payments: gateway settings, transactions, payouts; application fee

Kamilora Phase 10. ``opay_settings`` (one per company: gateway keys, who
bears the charge, the Online payments journal and the charges account),
``opay_transactions`` (each attempt to pay, from the gateway's page to the
booking) and ``opay_settlements`` (gateway payouts recorded in the books).
A fee receipt made online points at its transaction
(``fee_receipts.online_transaction_id``). Admissions gains an application
fee: settings ``application_fee``, ``fee_income_account_id``,
``fee_before_review``; each application its fee state and amount.

Revision ID: b3d5f7a9c1e2
Revises: a2c4e6f8b0d1
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b3d5f7a9c1e2"
down_revision: str | Sequence[str] | None = "a2c4e6f8b0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROVIDER = sa.Enum("paystack", "sandbox", name="opay_provider")
TXN_STATUS = sa.Enum(
    "pending",
    "processing",
    "paid",
    "failed",
    "abandoned",
    "needs_attention",
    name="opay_txn_status",
)
CREDIT_STATE = sa.Enum(
    "open", "applied", "refund_pending", "refunded", name="opay_credit_state"
)
STARTED_VIA = sa.Enum("portal", "pay_link", "admissions", name="opay_started_via")
SETTLEMENT_STATUS = sa.Enum("recorded", "undone", name="opay_settlement_status")
FEE_STATE = sa.Enum("not_required", "unpaid", "paid", "waived", name="adm_fee_state")


def _enum(kind: sa.Enum) -> postgresql.ENUM:
    return postgresql.ENUM(*kind.enums, name=kind.name, create_type=False)


def _base() -> list:
    return [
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
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    ]


def _base_indexes(table: str) -> None:
    op.create_index(f"ix_{table}_id", table, ["id"], unique=False)
    op.create_index(f"ix_{table}_company_id", table, ["company_id"], unique=False)


def upgrade() -> None:
    bind = op.get_bind()
    for kind in (
        PROVIDER,
        TXN_STATUS,
        CREDIT_STATE,
        STARTED_VIA,
        SETTLEMENT_STATUS,
        FEE_STATE,
    ):
        kind.create(bind, checkfirst=True)

    op.create_table(
        "opay_settings",
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "provider", _enum(PROVIDER), nullable=False, server_default="paystack"
        ),
        sa.Column("public_key", sa.String(length=200), nullable=True),
        sa.Column("secret_key_enc", sa.Text(), nullable=True),
        sa.Column("secret_key_hint", sa.String(length=8), nullable=True),
        sa.Column("keys_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "payer_bears_charge",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "charge_percent", sa.Numeric(5, 2), nullable=False, server_default="1.95"
        ),
        sa.Column(
            "minimum_amount", sa.Numeric(12, 2), nullable=False, server_default="1.00"
        ),
        sa.Column(
            "pay_links_in_emails",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("journal_id", sa.UUID(), nullable=True),
        sa.Column("charges_account_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["charges_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint("company_id", name="uq_opay_settings_company"),
        sa.CheckConstraint(
            "charge_percent >= 0 AND charge_percent < 20",
            name="ck_opay_settings_charge_percent",
        ),
        sa.CheckConstraint(
            "minimum_amount >= 0.01 AND minimum_amount <= 9999999999.99",
            name="ck_opay_settings_minimum",
        ),
    )
    _base_indexes("opay_settings")

    op.create_table(
        "opay_settlements",
        sa.Column("provider", _enum(PROVIDER), nullable=False),
        sa.Column("provider_settlement_id", sa.String(length=64), nullable=False),
        sa.Column("settled_on", sa.Date(), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("bank_journal_id", sa.UUID(), nullable=False),
        sa.Column("amount_received", sa.Numeric(12, 2), nullable=False),
        sa.Column("charges", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("move_id", sa.UUID(), nullable=True),
        sa.Column(
            "status",
            _enum(SETTLEMENT_STATUS),
            nullable=False,
            server_default="recorded",
        ),
        sa.Column("undo_reason", sa.String(length=500), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_by_id", sa.UUID(), nullable=True),
        sa.Column("recorded_by_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(
            ["bank_journal_id"], ["journals.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["move_id"], ["account_moves.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["undone_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "amount_received >= 0 AND amount_received <= 9999999999.99",
            name="ck_opay_settlements_received",
        ),
        sa.CheckConstraint(
            "charges >= 0 AND charges <= 9999999999.99",
            name="ck_opay_settlements_charges",
        ),
    )
    _base_indexes("opay_settlements")
    op.create_index(
        "uq_opay_settlements_recorded",
        "opay_settlements",
        ["company_id", "provider", "provider_settlement_id"],
        unique=True,
        postgresql_where=sa.text("status = 'recorded'"),
    )

    op.create_table(
        "opay_transactions",
        sa.Column("reference", sa.String(length=40), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column(
            "context",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("subject_id", sa.UUID(), nullable=True),
        sa.Column("subject_label", sa.String(length=200), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column(
            "status", _enum(TXN_STATUS), nullable=False, server_default="pending"
        ),
        sa.Column("provider", _enum(PROVIDER), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("charge", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("total", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("payer_email", sa.String(length=254), nullable=False),
        sa.Column("payer_name", sa.String(length=120), nullable=True),
        sa.Column("started_via", _enum(STARTED_VIA), nullable=False),
        sa.Column("started_by_id", sa.UUID(), nullable=True),
        sa.Column("return_url", sa.String(length=1000), nullable=True),
        sa.Column("provider_txn_id", sa.String(length=64), nullable=True),
        sa.Column("channel", sa.String(length=30), nullable=True),
        sa.Column("gateway_fee", sa.Numeric(12, 2), nullable=True),
        sa.Column("gateway_status", sa.String(length=30), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("booked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attention", sa.String(length=500), nullable=True),
        sa.Column("result_model", sa.String(length=60), nullable=True),
        sa.Column("result_id", sa.UUID(), nullable=True),
        sa.Column("result_label", sa.String(length=200), nullable=True),
        sa.Column("charge_move_id", sa.UUID(), nullable=True),
        sa.Column(
            "credit_amount", sa.Numeric(12, 2), nullable=False, server_default="0"
        ),
        sa.Column("credit_state", _enum(CREDIT_STATE), nullable=True),
        sa.Column("credit_payment_id", sa.UUID(), nullable=True),
        sa.Column("credit_move_id", sa.UUID(), nullable=True),
        sa.Column("refund_provider_id", sa.String(length=64), nullable=True),
        sa.Column("refund_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("refund_reason", sa.String(length=500), nullable=True),
        sa.Column("refund_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refund_requested_by_id", sa.UUID(), nullable=True),
        sa.Column("refund_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refund_move_id", sa.UUID(), nullable=True),
        sa.Column("settlement_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["started_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["refund_requested_by_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["charge_move_id"], ["account_moves.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["credit_move_id"], ["account_moves.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["refund_move_id"], ["account_moves.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["credit_payment_id"], ["payments.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["settlement_id"], ["opay_settlements.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint("reference", name="uq_opay_transactions_reference"),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99", name="ck_opay_transactions_amount"
        ),
        sa.CheckConstraint("charge >= 0", name="ck_opay_transactions_charge"),
        sa.CheckConstraint(
            "total = amount + charge", name="ck_opay_transactions_total"
        ),
        sa.CheckConstraint("credit_amount >= 0", name="ck_opay_transactions_credit"),
    )
    _base_indexes("opay_transactions")
    op.create_index(
        "ix_opay_transactions_subject_id", "opay_transactions", ["subject_id"]
    )
    op.create_index(
        "ix_opay_transactions_settlement_id", "opay_transactions", ["settlement_id"]
    )
    op.create_index(
        "ix_opay_transactions_company_created",
        "opay_transactions",
        ["company_id", "created_at"],
    )
    op.create_index(
        "ix_opay_transactions_company_status",
        "opay_transactions",
        ["company_id", "status"],
    )

    op.add_column(
        "fee_receipts", sa.Column("online_transaction_id", sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        "fk_fee_receipts_online_transaction_id",
        "fee_receipts",
        "opay_transactions",
        ["online_transaction_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_fee_receipts_online_transaction_id",
        "fee_receipts",
        ["online_transaction_id"],
    )

    op.add_column(
        "adm_settings", sa.Column("application_fee", sa.Numeric(12, 2), nullable=True)
    )
    op.add_column(
        "adm_settings", sa.Column("fee_income_account_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "adm_settings",
        sa.Column(
            "fee_before_review",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_foreign_key(
        "fk_adm_settings_fee_income_account_id",
        "adm_settings",
        "accounts",
        ["fee_income_account_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_adm_settings_fee",
        "adm_settings",
        "application_fee IS NULL OR (application_fee >= 0 "
        "AND application_fee <= 9999999999.99)",
    )
    op.add_column(
        "adm_applications",
        sa.Column(
            "fee_state", _enum(FEE_STATE), nullable=False, server_default="not_required"
        ),
    )
    op.add_column(
        "adm_applications", sa.Column("fee_amount", sa.Numeric(12, 2), nullable=True)
    )
    op.add_column(
        "adm_applications",
        sa.Column("fee_paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "adm_applications", sa.Column("fee_transaction_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "adm_applications", sa.Column("fee_move_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "adm_applications",
        sa.Column("fee_waived_reason", sa.String(length=1000), nullable=True),
    )
    op.create_foreign_key(
        "fk_adm_applications_fee_transaction_id",
        "adm_applications",
        "opay_transactions",
        ["fee_transaction_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_adm_applications_fee_move_id",
        "adm_applications",
        "account_moves",
        ["fee_move_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_adm_applications_fee_move_id", "adm_applications", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_adm_applications_fee_transaction_id", "adm_applications", type_="foreignkey"
    )
    for column in (
        "fee_waived_reason",
        "fee_move_id",
        "fee_transaction_id",
        "fee_paid_at",
        "fee_amount",
        "fee_state",
    ):
        op.drop_column("adm_applications", column)
    op.drop_constraint("ck_adm_settings_fee", "adm_settings", type_="check")
    op.drop_constraint(
        "fk_adm_settings_fee_income_account_id", "adm_settings", type_="foreignkey"
    )
    for column in ("fee_before_review", "fee_income_account_id", "application_fee"):
        op.drop_column("adm_settings", column)

    op.drop_index("ix_fee_receipts_online_transaction_id", table_name="fee_receipts")
    op.drop_constraint(
        "fk_fee_receipts_online_transaction_id", "fee_receipts", type_="foreignkey"
    )
    op.drop_column("fee_receipts", "online_transaction_id")

    op.drop_table("opay_transactions")
    op.drop_table("opay_settlements")
    op.drop_table("opay_settings")

    bind = op.get_bind()
    for kind in (
        FEE_STATE,
        SETTLEMENT_STATUS,
        STARTED_VIA,
        CREDIT_STATE,
        TXN_STATUS,
        PROVIDER,
    ):
        kind.drop(bind, checkfirst=True)
