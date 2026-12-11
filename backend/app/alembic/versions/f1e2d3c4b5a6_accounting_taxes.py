"""accounting_taxes

Adds Odoo-style tax support to the accounting module:
  - Creates tax_type_enum and tax_amount_type_enum PostgreSQL enums.
  - Creates tax_groups and taxes tables.
  - Creates invoice_line_taxes many-to-many junction table.
  - Adds amount_tax column to invoices.
  - Adds price_tax and price_total columns to invoice_lines.

Revision ID: f1e2d3c4b5a6
Revises: e3f4a5b6c7d8
Create Date: 2026-05-18 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ENUM as PgEnum

revision: str = "f1e2d3c4b5a6"
down_revision: Union[str, Sequence[str], None] = "0a6d6811897e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── 1. Create enums (idempotent via DO...EXCEPTION) ───────────────────────
    op.execute(
        "DO $$ BEGIN "
        "CREATE TYPE tax_type_enum AS ENUM ('sale', 'purchase', 'none'); "
        "EXCEPTION WHEN duplicate_object THEN null; "
        "END $$;"
    )
    op.execute(
        "DO $$ BEGIN "
        "CREATE TYPE tax_amount_type_enum AS ENUM ('percent', 'fixed', 'division', 'posted'); "
        "EXCEPTION WHEN duplicate_object THEN null; "
        "END $$;"
    )

    # ── 2. Create tax_groups ──────────────────────────────────────────────────
    op.create_table(
        "tax_groups",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "company_id",
            sa.UUID(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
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
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "name", name="uq_tax_group_name_per_company"),
    )
    # ── 3. Create taxes ───────────────────────────────────────────────────────
    op.create_table(
        "taxes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "company_id",
            sa.UUID(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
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
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(64), nullable=True),
        sa.Column(
            "type_tax_use",
            PgEnum(name="tax_type_enum", create_type=False),
            nullable=False,
            server_default="sale",
        ),
        sa.Column(
            "amount_type",
            PgEnum(name="tax_amount_type_enum", create_type=False),
            nullable=False,
            server_default="percent",
        ),
        sa.Column("amount", sa.Numeric(16, 4), nullable=False, server_default="0"),
        sa.Column("price_include", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "include_base_amount", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "tax_group_id",
            sa.UUID(),
            sa.ForeignKey("tax_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "account_id",
            sa.UUID(),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "refund_account_id",
            sa.UUID(),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_taxes_company_type", "taxes", ["company_id", "type_tax_use"])
    op.create_index("ix_taxes_active", "taxes", ["company_id", "active"])

    # ── 4. Create invoice_line_taxes junction ─────────────────────────────────
    op.create_table(
        "invoice_line_taxes",
        sa.Column(
            "invoice_line_id",
            sa.UUID(),
            sa.ForeignKey("invoice_lines.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "tax_id",
            sa.UUID(),
            sa.ForeignKey("taxes.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
    )

    # ── 5. Add amount_tax to invoices ─────────────────────────────────────────
    op.add_column(
        "invoices",
        sa.Column(
            "amount_tax",
            sa.Numeric(18, 6),
            nullable=False,
            server_default="0",
        ),
    )
    op.alter_column("invoices", "amount_tax", server_default=None)

    # ── 6. Add price_tax and price_total to invoice_lines ─────────────────────
    op.add_column(
        "invoice_lines",
        sa.Column(
            "price_tax",
            sa.Numeric(18, 6),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "invoice_lines",
        sa.Column(
            "price_total",
            sa.Numeric(18, 6),
            nullable=False,
            server_default="0",
        ),
    )
    op.alter_column("invoice_lines", "price_tax", server_default=None)
    op.alter_column("invoice_lines", "price_total", server_default=None)


def downgrade() -> None:
    # ── 6. Remove price_tax / price_total from invoice_lines ──────────────────
    op.drop_column("invoice_lines", "price_total")
    op.drop_column("invoice_lines", "price_tax")

    # ── 5. Remove amount_tax from invoices ────────────────────────────────────
    op.drop_column("invoices", "amount_tax")

    # ── 4. Drop invoice_line_taxes junction ───────────────────────────────────
    op.drop_table("invoice_line_taxes")

    # ── 3. Drop taxes ─────────────────────────────────────────────────────────
    op.drop_index("ix_taxes_active", table_name="taxes")
    op.drop_index("ix_taxes_company_type", table_name="taxes")
    op.drop_table("taxes")

    # ── 2. Drop tax_groups ────────────────────────────────────────────────────
    op.drop_table("tax_groups")

    # ── 1. Drop enums ─────────────────────────────────────────────────────────
    sa.Enum(name="tax_amount_type_enum").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="tax_type_enum").drop(op.get_bind(), checkfirst=True)
