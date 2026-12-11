"""merge sequence and decimal accuracy heads

Revision ID: 354148d4a79f
Revises: a2ea410050c2, d22b81989574
Create Date: 2026-08-04 16:14:05.737546

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '354148d4a79f'
down_revision: Union[str, Sequence[str], None] = ('a2ea410050c2', 'd22b81989574')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
