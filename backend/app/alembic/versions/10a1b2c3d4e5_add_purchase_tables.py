"""Add purchase order tables and sequences

Revision ID: 10a1b2c3d4e5
Revises: 9a97e8146973
Create Date: 2026-08-21 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "10a1b2c3d4e5"
down_revision: str | Sequence[str] | None = "9a97e8146973"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create purchase_sequences table
    op.create_table(
        "purchase_sequences",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence_code", sa.String(8), nullable=False, server_default="PO"),
        sa.Column("sequence_number", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "sequence_code", name="uq_purchase_sequence_per_company"),
        sa.Index("ix_purchase_sequences_company_id", "company_id"),
    )

    # Create purchase_orders table
    op.create_table(
        "purchase_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(64), nullable=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("vendor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("date_order", sa.Date(), nullable=False),
        sa.Column("date_planned", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("amount_untaxed", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("amount_tax", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("amount_total", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("buyer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["vendor_id"], ["partners.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["buyer_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_purchase_orders_company_id", "company_id"),
        sa.Index("ix_purchase_orders_state", "state"),
        sa.Index("ix_purchase_orders_vendor_id", "vendor_id"),
    )

    # Create purchase_order_lines table
    op.create_table(
        "purchase_order_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("product_qty", sa.Numeric(20, 6), nullable=False, server_default="1"),
        sa.Column("price_unit", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("product_uom_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("price_subtotal", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("price_tax", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("price_total", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["purchase_orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["product_variants.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_uom_id"], ["uoms.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_purchase_order_lines_company_id", "company_id"),
        sa.Index("ix_purchase_order_lines_order_id", "order_id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("purchase_order_lines")
    op.drop_table("purchase_orders")
    op.drop_table("purchase_sequences")
    op.execute("DROP TYPE IF EXISTS purchase_order_state_enum")
