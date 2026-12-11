"""merge hr job function and develop heads

Revision ID: 7dc37d95d94f
Revises: c5e8a2d7f4b1, efdff1092040
Create Date: 2026-11-02 11:50:53.261746

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7dc37d95d94f'
down_revision: Union[str, Sequence[str], None] = ('c5e8a2d7f4b1', 'efdff1092040')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
