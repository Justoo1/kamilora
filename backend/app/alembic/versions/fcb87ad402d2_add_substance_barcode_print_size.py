"""add substance barcode_print_size

Revision ID: fcb87ad402d2
Revises: 3210e6a6879a
Create Date: 2026-10-06 18:46:47.130998

Autogenerate bundled in a large amount of pre-existing drift unrelated to this
change (index renames and an unrelated table drop left over from other work
not yet migrated). Hand-trimmed to just this column and its bound check — the
same practice as every other migration in this history that touches a table
autogenerate also wants to "fix".
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'fcb87ad402d2'
down_revision: Union[str, Sequence[str], None] = '3210e6a6879a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'st_substance',
        sa.Column(
            'barcode_print_size', sa.Integer(), server_default='100', nullable=False
        ),
    )
    op.create_check_constraint(
        'ck_st_substance_print_size_range',
        'st_substance',
        'barcode_print_size BETWEEN 1 AND 100',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'ck_st_substance_print_size_range', 'st_substance', type_='check'
    )
    op.drop_column('st_substance', 'barcode_print_size')
