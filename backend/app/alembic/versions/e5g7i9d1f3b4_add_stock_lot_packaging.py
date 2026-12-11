"""add stock_lots.packaging_id — how a batch arrived (NAP-211)

10 boxes of 500 rather than 5000 loose units. Points at the product's own
packaging row, because a box size is a fact about the product and recording
it here as well would be a second place for it to disagree.

Nullable with no server default, and that is the design: null means "nobody
said". Most batches arrive as a plain quantity, and a default pack would
silently multiply somebody's typed figure by the pack size.

ON DELETE SET NULL. Removing a packaging row must never take a batch — and the
stock on it — with it.

Revision ID: e5g7i9d1f3b4
Revises: d4f6h8c0e2a3
Create Date: 2026-09-23 10:40:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e5g7i9d1f3b4"
down_revision: Union[str, Sequence[str], None] = "d4f6h8c0e2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "stock_lots",
        sa.Column("packaging_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_stock_lots_packaging_id",
        "stock_lots",
        "product_packagings",
        ["packaging_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_stock_lots_packaging_id", "stock_lots", type_="foreignkey")
    op.drop_column("stock_lots", "packaging_id")
