"""add expiration_duration to companies

Revision ID: 9933eb6412de
Revises: b2172d8b4f2f
Create Date: 2026-10-14 19:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '9933eb6412de'
down_revision: Union[str, Sequence[str], None] = 'b2172d8b4f2f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'companies',
        sa.Column('expiration_duration', sa.Integer(), nullable=True, server_default='90'),
    )


def downgrade() -> None:
    op.drop_column('companies', 'expiration_duration')
