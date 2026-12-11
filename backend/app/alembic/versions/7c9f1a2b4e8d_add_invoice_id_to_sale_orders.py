"""add invoice_id to sale_orders

Revision ID: 7c9f1a2b4e8d
Revises: db8e2f3c4a5b
Create Date: 2026-07-21 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c9f1a2b4e8d"
down_revision: Union[str, Sequence[str], None] = "db8e2f3c4a5b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sale_orders",
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_sale_orders_invoice_id",
        "sale_orders",
        "invoices",
        ["invoice_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_sale_orders_invoice_id", "sale_orders", ["invoice_id"])


def downgrade() -> None:
    op.drop_index("ix_sale_orders_invoice_id", table_name="sale_orders")
    op.drop_constraint("fk_sale_orders_invoice_id", "sale_orders", type_="foreignkey")
    op.drop_column("sale_orders", "invoice_id")
