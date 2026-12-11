"""supply ordering — the purchase link

Revision ID: 8b4c0d1e2f56
Revises: 7a3f9c2d1e45
Create Date: 2026-10-07

Step 3 of the supply_ordering rebuild: an approved item request becomes a
line on an RFQ. The link is a column on the REQUEST, pointing at the purchase
order line (Odoo had it the other way round, on `purchase.order.line`), so the
purchase module's tables are untouched and the dependency runs one way. Unique
so one request is one line — Odoo crashed on two.

Hand-authored.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "8b4c0d1e2f56"
down_revision: str | Sequence[str] | None = "7a3f9c2d1e45"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "so_item_requests",
        sa.Column(
            "purchase_order_line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "purchase_order_lines.id",
                ondelete="SET NULL",
                name="fk_so_item_requests_purchase_order_line",
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "uq_so_item_requests_purchase_order_line",
        "so_item_requests",
        ["purchase_order_line_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_so_item_requests_purchase_order_line", table_name="so_item_requests"
    )
    op.drop_column("so_item_requests", "purchase_order_line_id")
