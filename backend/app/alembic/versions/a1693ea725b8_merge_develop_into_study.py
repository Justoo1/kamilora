"""merge develop into study

Revision ID: a1693ea725b8
Revises: c7d2a914f6b3, 1783370da1cb
Create Date: 2026-10-11 15:04:07.068490

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1693ea725b8'
down_revision: Union[str, Sequence[str], None] = ('c7d2a914f6b3', '1783370da1cb')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
