"""Add purchase order links to accounting (Invoice and InvoiceLine)

Revision ID: 12c3d4e5f6a7
Revises: 11b2c3d4e5f6
Create Date: 2026-08-21 12:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "12c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "11b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add purchase_order_id to invoices
    op.add_column(
        "invoices",
        sa.Column(
            "purchase_order_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_invoices_purchase_order_id",
        "invoices",
        "purchase_orders",
        ["purchase_order_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_invoices_company_purchase_order_id",
        "invoices",
        ["company_id", "purchase_order_id"],
    )

    # Add purchase_order_line_id to invoice_lines
    op.add_column(
        "invoice_lines",
        sa.Column(
            "purchase_order_line_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_invoice_lines_purchase_order_line_id",
        "invoice_lines",
        "purchase_order_lines",
        ["purchase_order_line_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_invoice_lines_purchase_order_line_id",
        "invoice_lines",
        ["purchase_order_line_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_invoice_lines_purchase_order_line_id", "invoice_lines")
    op.drop_constraint("fk_invoice_lines_purchase_order_line_id", "invoice_lines", type_="foreignkey")
    op.drop_column("invoice_lines", "purchase_order_line_id")

    op.drop_index("ix_invoices_company_purchase_order_id", "invoices")
    op.drop_constraint("fk_invoices_purchase_order_id", "invoices", type_="foreignkey")
    op.drop_column("invoices", "purchase_order_id")
