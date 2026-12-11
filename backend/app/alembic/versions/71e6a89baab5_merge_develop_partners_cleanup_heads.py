"""merge develop + partners cleanup heads

Revision ID: 71e6a89baab5
Revises: 822512c16540, d3f6a2b8e1c4
Create Date: 2026-06-03 14:10:47.946238

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '71e6a89baab5'
down_revision: Union[str, Sequence[str], None] = ('822512c16540', 'd3f6a2b8e1c4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
