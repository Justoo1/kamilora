"""merge app-user-guides and sequence heads

Revision ID: 9b8468f59ffa
Revises: 8655baf524c3, f3abc2b7bcb1
Create Date: 2026-09-08 17:28:59.179891

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9b8468f59ffa'
down_revision: Union[str, Sequence[str], None] = ('8655baf524c3', 'f3abc2b7bcb1')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
