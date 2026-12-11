"""PROD-801a: add invoice_lines.product_id (Phase-3 satellites gate).

SET NULL / nullable FK to product_variants — the sales-module precedent
(DEV-P3-10). Non-CASCADE, so the products D-5 registry counts invoice
references automatically.

Revision ID: f3a4b5c6d7e8
Revises: d0e1f2a3b4c5
Create Date: 2026-07-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "f3a4b5c6d7e8"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoice_lines",
        sa.Column("product_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoice_lines_product_id",
        "invoice_lines",
        "product_variants",
        ["product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_invoice_lines_product", "invoice_lines", ["product_id"])


def downgrade() -> None:
    op.drop_index("ix_invoice_lines_product", table_name="invoice_lines")
    op.drop_constraint(
        "fk_invoice_lines_product_id", "invoice_lines", type_="foreignkey"
    )
    op.drop_column("invoice_lines", "product_id")
