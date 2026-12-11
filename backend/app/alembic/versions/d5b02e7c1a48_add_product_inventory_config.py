"""add product inventory config (is_storable, tracking)

Revision ID: d5b02e7c1a48
Revises: c4f81a3b9d02
Create Date: 2026-08-07 17:05:00.000000

NAP-131 / S2. Two columns on product_templates:

* is_storable — Odoo 18's "Track Inventory" checkbox; the gate that decides
  whether a product gets stock quants at all. Defaults FALSE so every existing
  product stays exactly as it behaves today (untracked) until someone opts in.
* tracking    — counting granularity for a storable product. Defaults 'none'
  ("By Quantity"); 'lot'/'serial' are stored but their flows are deferred.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd5b02e7c1a48'
down_revision: str | Sequence[str] | None = 'c4f81a3b9d02'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    product_tracking = sa.Enum('none', 'lot', 'serial', name='product_tracking_enum')
    product_tracking.create(op.get_bind(), checkfirst=True)

    op.add_column(
        'product_templates',
        sa.Column(
            'is_storable', sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        'product_templates',
        sa.Column(
            'tracking', product_tracking, nullable=False, server_default='none'
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('product_templates', 'tracking')
    op.drop_column('product_templates', 'is_storable')
    sa.Enum(name='product_tracking_enum').drop(op.get_bind(), checkfirst=True)
