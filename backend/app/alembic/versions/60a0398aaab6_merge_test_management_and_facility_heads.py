"""merge test management and facility heads

Revision ID: 60a0398aaab6
Revises: b2d4f6a8c0e1, f64952110f92
Create Date: 2026-09-17 14:36:53.758709

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '60a0398aaab6'
down_revision: Union[str, Sequence[str], None] = ('b2d4f6a8c0e1', 'f64952110f92')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
