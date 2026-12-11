"""allow pickingless moves and stamp their origin

Revision ID: a83d05e6c714
Revises: f71a4b8c2e05
Create Date: 2026-08-07 21:35:00.000000

NAP-134 / S5. Adjustments and relocations are real, auditable movements with no
transfer document behind them, so picking_id becomes nullable on moves and move
lines, and origin_kind records why a document-less move exists.

No data migration needed: every existing move belongs to a receipt, so they all
keep their picking_id and a null origin_kind.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a83d05e6c714'
down_revision: str | Sequence[str] | None = 'f71a4b8c2e05'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ORIGIN_KIND = postgresql.ENUM(
    'adjustment', 'relocation',
    name='stock_move_origin_kind',
    create_type=False,
)


def upgrade() -> None:
    """Upgrade schema."""
    sa.Enum('adjustment', 'relocation', name='stock_move_origin_kind').create(
        op.get_bind(), checkfirst=True
    )

    op.alter_column('stock_moves', 'picking_id', existing_type=sa.UUID(), nullable=True)
    op.alter_column(
        'stock_move_lines', 'picking_id', existing_type=sa.UUID(), nullable=True
    )
    op.add_column('stock_moves', sa.Column('origin_kind', ORIGIN_KIND, nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # Document-less moves cannot exist under the old NOT NULL rule, so drop them
    # before tightening the column back up.
    op.execute('DELETE FROM stock_move_lines WHERE picking_id IS NULL')
    op.execute('DELETE FROM stock_moves WHERE picking_id IS NULL')

    op.drop_column('stock_moves', 'origin_kind')
    op.alter_column(
        'stock_move_lines', 'picking_id', existing_type=sa.UUID(), nullable=False
    )
    op.alter_column('stock_moves', 'picking_id', existing_type=sa.UUID(), nullable=False)

    sa.Enum(name='stock_move_origin_kind').drop(op.get_bind(), checkfirst=True)
