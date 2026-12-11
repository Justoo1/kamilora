"""merge sop index snapshots and sop_tracker collapse heads

Revision ID: c7f1a4e9b2d3
Revises: b4d8f2a9c1e6, 9adbb98392be
Create Date: 2026-08-25 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7f1a4e9b2d3'
down_revision: Union[str, Sequence[str], None] = ('b4d8f2a9c1e6', '9adbb98392be')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
