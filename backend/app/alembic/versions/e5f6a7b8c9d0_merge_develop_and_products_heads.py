"""merge develop and products heads

Revision ID: e5f6a7b8c9d0
Revises: b3c4d5e6f7a8, c3d4e5f6a7b8
Create Date: 2026-07-28 10:56:21.970530

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = ('b3c4d5e6f7a8', 'c3d4e5f6a7b8')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
