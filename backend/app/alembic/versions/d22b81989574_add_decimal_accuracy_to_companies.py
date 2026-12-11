"""add_decimal_accuracy_to_companies

Revision ID: d22b81989574
Revises: d3c6b8522f00
Create Date: 2026-07-31 16:56:34.888893

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd22b81989574'
down_revision: Union[str, Sequence[str], None] = 'd3c6b8522f00'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'companies',
        sa.Column('decimal_accuracy', sa.Integer(), nullable=True, server_default='2'),
    )


def downgrade() -> None:
    op.drop_column('companies', 'decimal_accuracy')
