"""Purchase: an order line can name the shelf its goods go to

Inventory's Replenish now raises RFQs instead of draft receipts (Nii,
2026-10-20). A reordering rule can watch a sub-shelf (a bay); the RFQ line
remembers that shelf so the receipt raised from the order lands where the rule
looks. Empty means the receipt's own default shelf, as before.

Revision ID: eaf6f2627fbf
Revises: d6e7f8a9b0c1
Create Date: 2026-10-20 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "eaf6f2627fbf"
down_revision: str | Sequence[str] | None = "d6e7f8a9b0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "purchase_order_lines",
        sa.Column("location_dest_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "purchase_order_lines_location_dest_id_fkey",
        "purchase_order_lines",
        "stock_locations",
        ["location_dest_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "purchase_order_lines_location_dest_id_fkey",
        "purchase_order_lines",
        type_="foreignkey",
    )
    op.drop_column("purchase_order_lines", "location_dest_id")
