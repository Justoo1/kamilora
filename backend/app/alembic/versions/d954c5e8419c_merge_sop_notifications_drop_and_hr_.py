"""merge sop notifications-drop and hr curriculum heads

Revision ID: d954c5e8419c
Revises: a3b9c7d5e2f1, dc3021dccfcd
Create Date: 2026-06-11 12:28:16.526944

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd954c5e8419c'
down_revision: Union[str, Sequence[str], None] = ('a3b9c7d5e2f1', 'dc3021dccfcd')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
