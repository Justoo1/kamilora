"""add varchar length constraints to localization fields in companies

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-04-20 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, Sequence[str], None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add VARCHAR(N) constraints to localization columns added in c1d2e3f4a5b6."""
    op.alter_column("companies", "timezone", type_=sa.String(64), existing_nullable=True)
    op.alter_column("companies", "language", type_=sa.String(16), existing_nullable=True)
    op.alter_column("companies", "date_format", type_=sa.String(16), existing_nullable=True)
    op.alter_column("companies", "number_format", type_=sa.String(16), existing_nullable=True)


def downgrade() -> None:
    """Revert localization columns to unbounded VARCHAR."""
    op.alter_column("companies", "number_format", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "date_format", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "language", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "timezone", type_=sa.String(), existing_nullable=True)
