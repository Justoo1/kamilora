"""add default_terms_and_conditions to companies

Revision ID: b2172d8b4f2f
Revises: b9f1a4c7d820
Create Date: 2026-10-14 18:32:42.747638

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b2172d8b4f2f'
down_revision: Union[str, Sequence[str], None] = 'b9f1a4c7d820'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('companies', sa.Column('default_terms_and_conditions', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('companies', 'default_terms_and_conditions')
