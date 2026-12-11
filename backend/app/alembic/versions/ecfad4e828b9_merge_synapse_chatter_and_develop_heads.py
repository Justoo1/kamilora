"""merge synapse-chatter and develop heads

Revision ID: ecfad4e828b9
Revises: b7e1c9a4f2d8, 71e6a89baab5
Create Date: 2026-06-03 19:48:25.086964

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ecfad4e828b9'
down_revision: Union[str, Sequence[str], None] = ('b7e1c9a4f2d8', '71e6a89baab5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
