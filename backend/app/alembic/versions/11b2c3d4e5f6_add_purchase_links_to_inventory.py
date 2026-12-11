"""Add purchase order links to inventory (StockPicking and StockMove)

Revision ID: 11b2c3d4e5f6
Revises: 10a1b2c3d4e5
Create Date: 2026-08-21 12:15:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "11b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "10a1b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add purchase_order_id to stock_pickings
    op.add_column(
        "stock_pickings",
        sa.Column(
            "purchase_order_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_stock_pickings_purchase_order_id",
        "stock_pickings",
        "purchase_orders",
        ["purchase_order_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_stock_pickings_purchase_order_id",
        "stock_pickings",
        ["purchase_order_id"],
    )

    # Add purchase_order_line_id to stock_moves
    op.add_column(
        "stock_moves",
        sa.Column(
            "purchase_order_line_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_stock_moves_purchase_order_line_id",
        "stock_moves",
        "purchase_order_lines",
        ["purchase_order_line_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_stock_moves_purchase_order_line_id",
        "stock_moves",
        ["purchase_order_line_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_stock_moves_purchase_order_line_id", "stock_moves")
    op.drop_constraint("fk_stock_moves_purchase_order_line_id", "stock_moves", type_="foreignkey")
    op.drop_column("stock_moves", "purchase_order_line_id")

    op.drop_index("ix_stock_pickings_purchase_order_id", "stock_pickings")
    op.drop_constraint("fk_stock_pickings_purchase_order_id", "stock_pickings", type_="foreignkey")
    op.drop_column("stock_pickings", "purchase_order_id")
