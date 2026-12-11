"""merge develop synapse/chatter + sop heads

Revision ID: 51c1cdf2a8d2
Revises: 8cca667c3ac9, ecfad4e828b9
Create Date: 2026-06-05 12:05:55.261404

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '51c1cdf2a8d2'
down_revision: Union[str, Sequence[str], None] = ('8cca667c3ac9', 'ecfad4e828b9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
