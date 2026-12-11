"""merge hr and accounting heads

Revision ID: 822512c16540
Revises: a2b3c4d5e6f7, e84a162b7c93
Create Date: 2026-05-29 17:36:55.984069

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '822512c16540'
down_revision: Union[str, Sequence[str], None] = ('a2b3c4d5e6f7', 'e84a162b7c93')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
