"""add validation_pin to users

Revision ID: ec5abb944953
Revises: a7c1d3e9f2b4
Create Date: 2026-05-15 13:43:44.908850

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ec5abb944953'
down_revision: Union[str, Sequence[str], None] = 'a7c1d3e9f2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('validation_pin', sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'validation_pin')
