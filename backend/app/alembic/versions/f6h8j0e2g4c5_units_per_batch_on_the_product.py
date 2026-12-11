"""move the pack size onto the product, as one number (NAP-211)

Replaces `stock_lots.packaging_id`, added one revision ago and wrong.

That version hung a named packaging row off each batch — Box, Case, Pallet —
which is Odoo's model and more than this needs. A product tracked by batches
arrives one way; that is what tracking by batch *means*. A list of named packs
is somewhere for two answers to disagree, and a per-batch link let two
deliveries of the same product describe themselves differently.

So: one nullable number on the product. 500 units to a batch. Null means
nobody said, which is most products.

The dropped column never carried data outside a dev database — the feature it
belonged to was one commit old and unreleased.

Revision ID: f6h8j0e2g4c5
Revises: e5g7i9d1f3b4
Create Date: 2026-09-24 09:15:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f6h8j0e2g4c5"
down_revision: Union[str, Sequence[str], None] = "e5g7i9d1f3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "product_templates",
        sa.Column("units_per_batch", sa.Numeric(18, 6), nullable=True),
    )
    op.drop_constraint("fk_stock_lots_packaging_id", "stock_lots", type_="foreignkey")
    op.drop_column("stock_lots", "packaging_id")


def downgrade() -> None:
    """Downgrade schema."""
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
    op.drop_column("product_templates", "units_per_batch")
