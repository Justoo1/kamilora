"""merge chem_inventory and test management odoo-import heads

Revision ID: 68a4a0b65034
Revises: b8c0d4e5f6a7, f3384603bfa3
Create Date: 2026-10-07 07:28:56.631480

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '68a4a0b65034'
down_revision: Union[str, Sequence[str], None] = ('b8c0d4e5f6a7', 'f3384603bfa3')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
