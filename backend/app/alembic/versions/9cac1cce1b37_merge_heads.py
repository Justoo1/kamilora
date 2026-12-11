"""merge heads

Revision ID: 9cac1cce1b37
Revises: 56e10cf7092f, e1f3a5c7b9d2
Create Date: 2026-11-20 13:17:05.809676

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9cac1cce1b37'
down_revision: Union[str, Sequence[str], None] = ('56e10cf7092f', 'e1f3a5c7b9d2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
