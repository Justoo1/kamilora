"""add po_number and study_number to invoices

Revision ID: 0be45bd9b5ee
Revises: 70429cc59236
Create Date: 2026-10-15 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0be45bd9b5ee'
down_revision: Union[str, Sequence[str], None] = '70429cc59236'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('invoices', sa.Column('po_number', sa.String(length=100), nullable=True))
    op.add_column('invoices', sa.Column('study_number', sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column('invoices', 'study_number')
    op.drop_column('invoices', 'po_number')
