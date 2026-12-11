"""add sequence to sop_documents

Revision ID: a2ea410050c2
Revises: d3c6b8522f00
Create Date: 2026-08-04 12:14:46.022194

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a2ea410050c2'
down_revision: Union[str, Sequence[str], None] = 'd3c6b8522f00'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('sop_documents', sa.Column('sequence', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sop_documents', 'sequence')
