"""add last_reminder_sent_at to sop_readings

Revision ID: c68e8a16cb6e
Revises: 83abcb5a61c2
Create Date: 2026-05-29 15:17:32.299519

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c68e8a16cb6e'
down_revision: Union[str, Sequence[str], None] = '83abcb5a61c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'sop_readings',
        sa.Column('last_reminder_sent_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sop_readings', 'last_reminder_sent_at')
