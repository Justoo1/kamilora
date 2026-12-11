"""add_is_active_to_accounts

Revision ID: 18d5d07f6dc6
Revises: 535518d9a2dc
Create Date: 2026-05-14 18:11:59.479458

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '18d5d07f6dc6'
down_revision: Union[str, Sequence[str], None] = '535518d9a2dc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('accounts', sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'))


def downgrade() -> None:
    op.drop_column('accounts', 'is_active')
