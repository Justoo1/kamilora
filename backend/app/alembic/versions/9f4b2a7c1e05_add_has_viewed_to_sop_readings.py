"""add has_viewed and viewed_at to sop_readings

Revision ID: 9f4b2a7c1e05
Revises: 50ffae8c9aee
Create Date: 2026-08-24 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9f4b2a7c1e05'
down_revision: Union[str, Sequence[str], None] = '50ffae8c9aee'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'sop_readings',
        sa.Column('has_viewed', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        'sop_readings',
        sa.Column('viewed_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sop_readings', 'viewed_at')
    op.drop_column('sop_readings', 'has_viewed')
