"""merge facility and stock-pickings heads

Revision ID: 8567a0580910
Revises: 2f7b9c14ad83, a4d21f7c9b60
Create Date: 2026-09-08 10:21:25.175202

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8567a0580910'
down_revision: Union[str, Sequence[str], None] = ('2f7b9c14ad83', 'a4d21f7c9b60')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
