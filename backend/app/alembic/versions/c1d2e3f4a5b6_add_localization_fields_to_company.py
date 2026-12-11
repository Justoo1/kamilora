"""add localization fields to company

Revision ID: c1d2e3f4a5b6
Revises: b98835d09f94
Create Date: 2026-04-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = 'b98835d09f94'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('companies', sa.Column('timezone',      sa.String(), nullable=True, server_default='America/Chicago'))
    op.add_column('companies', sa.Column('language',      sa.String(), nullable=True, server_default='en_US'))
    op.add_column('companies', sa.Column('date_format',   sa.String(), nullable=True, server_default='MM/DD/YYYY'))
    op.add_column('companies', sa.Column('number_format', sa.String(), nullable=True, server_default='1,000.00'))


def downgrade() -> None:
    op.drop_column('companies', 'number_format')
    op.drop_column('companies', 'date_format')
    op.drop_column('companies', 'language')
    op.drop_column('companies', 'timezone')
