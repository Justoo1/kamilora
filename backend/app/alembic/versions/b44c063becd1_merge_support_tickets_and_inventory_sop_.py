"""merge support tickets and inventory/sop bugfix heads

Revision ID: b44c063becd1
Revises: 64a37bee67e7, bd5a6e2862fd
Create Date: 2026-08-12 16:31:21.823571

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b44c063becd1'
down_revision: Union[str, Sequence[str], None] = ('64a37bee67e7', 'bd5a6e2862fd')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
