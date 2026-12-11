"""merge develop and study heads

Revision ID: 4bc2299e3f39
Revises: 0be45bd9b5ee, eaf6f2627fbf
Create Date: 2026-10-21 21:55:57.987217

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4bc2299e3f39'
down_revision: Union[str, Sequence[str], None] = ('0be45bd9b5ee', 'eaf6f2627fbf')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
