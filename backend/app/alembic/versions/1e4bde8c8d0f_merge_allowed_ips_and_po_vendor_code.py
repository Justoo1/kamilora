"""merge users.allowed_ips and purchase_order_lines.vendor_code heads

Revision ID: 1e4bde8c8d0f
Revises: 8556acb5b90d, a1c3e5g7i9k2
Create Date: 2026-11-05 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1e4bde8c8d0f'
down_revision: Union[str, Sequence[str], None] = ('8556acb5b90d', 'a1c3e5g7i9k2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
