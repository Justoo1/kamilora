"""add sales tables

Revision ID: db8e2f3c4a5b
Revises: ca9f1e2d3b4a
Create Date: 2026-07-07 00:01:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import ENUM as PgEnum

# revision identifiers, used by Alembic.
revision: str = "db8e2f3c4a5b"
down_revision: Union[str, Sequence[str], None] = "ca9f1e2d3b4a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "DO $$ BEGIN CREATE TYPE sale_order_state_enum AS ENUM ('draft', 'sent', 'sale', 'cancel'); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )
    op.execute(
        "DO $$ BEGIN CREATE TYPE sale_invoice_status_enum AS ENUM ('nothing', 'to_invoice', 'invoiced'); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )

    # sale_orders
    op.create_table(
        "sale_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("name", sa.String(64), nullable=True),
        sa.Column("state", PgEnum(name="sale_order_state_enum", create_type=False), nullable=False, server_default="draft"),
        sa.Column("partner_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("partners.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("date_order", sa.Date, nullable=False),
        sa.Column("validity_date", sa.Date, nullable=True),
        sa.Column("is_locked", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("amount_untaxed", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("amount_tax", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("amount_total", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("invoice_status", PgEnum(name="sale_invoice_status_enum", create_type=False), nullable=False, server_default="nothing"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("salesperson_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_sale_orders_company_id", "sale_orders", ["company_id"])
    op.create_index("ix_sale_orders_state", "sale_orders", ["state"])
    op.create_index("ix_sale_orders_partner_id", "sale_orders", ["partner_id"])

    # sale_order_lines
    op.create_table(
        "sale_order_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sale_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False, server_default="0"),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product_variants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("qty", sa.Numeric(20, 6), nullable=False, server_default="1"),
        sa.Column("price_unit", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("discount", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("product_uom_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("uoms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("price_subtotal", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("price_tax", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("price_total", sa.Numeric(20, 6), nullable=False, server_default="0"),
    )
    op.create_index("ix_sale_order_lines_order_id", "sale_order_lines", ["order_id"])

    # sale_order_line_taxes M2M
    op.create_table(
        "sale_order_line_taxes",
        sa.Column("line_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sale_order_lines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tax_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("taxes.id", ondelete="CASCADE"), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("sale_order_line_taxes")
    op.drop_table("sale_order_lines")
    op.drop_table("sale_orders")

    op.execute("DROP TYPE IF EXISTS sale_invoice_status_enum")
    op.execute("DROP TYPE IF EXISTS sale_order_state_enum")
