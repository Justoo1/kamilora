"""add consultant currency

Revision ID: 5444a786d9fa
Revises: 2400b3f859fe
Create Date: 2026-08-28 15:01:30.099248

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5444a786d9fa'
down_revision: Union[str, Sequence[str], None] = '2400b3f859fe'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # server_default backfills existing consultant rows to 'USD'; matches the
    # column's ORM-level default for rows created going forward.
    op.add_column(
        'consultants',
        sa.Column('currency', sa.String(length=3), server_default='USD', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('consultants', 'currency')
