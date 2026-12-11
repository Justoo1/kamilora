"""merge deviation_tracker and chem_inventory/test_management heads

Revision ID: 5f44f5357035
Revises: 68a4a0b65034, 7de921191f80
Create Date: 2026-10-07 09:11:10.735536

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5f44f5357035'
down_revision: Union[str, Sequence[str], None] = ('68a4a0b65034', '7de921191f80')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
