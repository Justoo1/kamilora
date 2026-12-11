"""add facility_child_tasks allow_overtime

Revision ID: 2f2cfb953f46
Revises: d5ba6e78d860
Create Date: 2026-09-10 19:06:01.833025

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '2f2cfb953f46'
down_revision: Union[str, Sequence[str], None] = 'd5ba6e78d860'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'facility_child_tasks',
        sa.Column('allow_overtime', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column('facility_child_tasks', 'allow_overtime', server_default=None)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('facility_child_tasks', 'allow_overtime')
