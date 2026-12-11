"""add_is_default_to_security_groups

Revision ID: c6af46b85d7e
Revises: 5444a786d9fa
Create Date: 2026-09-01 14:04:02.667544

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c6af46b85d7e'
down_revision: Union[str, Sequence[str], None] = '5444a786d9fa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'security_groups',
        sa.Column('is_default', sa.Boolean(), server_default='false', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('security_groups', 'is_default')
