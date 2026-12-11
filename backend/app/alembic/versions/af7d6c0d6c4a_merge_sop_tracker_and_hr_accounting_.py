"""merge sop_tracker and hr_accounting heads

Revision ID: af7d6c0d6c4a
Revises: 822512c16540, c68e8a16cb6e
Create Date: 2026-06-02 10:13:49.844349

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'af7d6c0d6c4a'
down_revision: Union[str, Sequence[str], None] = ('822512c16540', 'c68e8a16cb6e')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
