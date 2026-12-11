"""merge qadm phase 4 and inventory valuation rename heads

Revision ID: c482d4b6b768
Revises: 80618b8013e5, k1m3o5j7l9h0
Create Date: 2026-10-02 17:12:59.283160

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c482d4b6b768'
down_revision: Union[str, Sequence[str], None] = ('80618b8013e5', 'k1m3o5j7l9h0')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
