"""merge develop + sop cleanup heads

Revision ID: 8cca667c3ac9
Revises: 71e6a89baab5, c2e5f1a9b3d7
Create Date: 2026-06-03 18:00:09.404706

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8cca667c3ac9'
down_revision: Union[str, Sequence[str], None] = ('71e6a89baab5', 'c2e5f1a9b3d7')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
