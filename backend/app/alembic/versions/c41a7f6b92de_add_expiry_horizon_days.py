"""add expiry_horizon_days to product_categories and inventory_settings

Both nullable with no server default, and that is deliberate rather than
lazy: NULL means "not my decision", which is what the resolution chain
reads as "ask my parent", then "ask the tenant", then "use the built-in
30 days". A server default of 30 would look identical in the database but
would freeze every existing category at 30 forever, because there would
be no way left to say "I have not decided".

Revision ID: c41a7f6b92de
Revises: 2f2cfb953f46
Create Date: 2026-09-14 16:20:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c41a7f6b92de"
down_revision: Union[str, Sequence[str], None] = "2f2cfb953f46"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "product_categories",
        sa.Column("expiry_horizon_days", sa.Integer(), nullable=True),
    )
    op.add_column(
        "inventory_settings",
        sa.Column("expiry_horizon_days", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("inventory_settings", "expiry_horizon_days")
    op.drop_column("product_categories", "expiry_horizon_days")
