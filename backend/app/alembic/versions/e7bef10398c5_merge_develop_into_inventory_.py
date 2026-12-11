"""merge develop into inventory improvements

Revision ID: e7bef10398c5
Revises: c6af46b85d7e, c8520d1dd1c5
Create Date: 2026-09-04 16:21:09.006318

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7bef10398c5'
down_revision: Union[str, Sequence[str], None] = ('c6af46b85d7e', 'c8520d1dd1c5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
