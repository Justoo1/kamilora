"""merge migration heads

Revision ID: f3abc2b7bcb1
Revises: 5a49eb5a6129, a4d21f7c9b60
Create Date: 2026-09-08 14:11:31.684121

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3abc2b7bcb1'
down_revision: Union[str, Sequence[str], None] = ('5a49eb5a6129', 'a4d21f7c9b60')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
