"""merge sop is_archived and develop heads

Revision ID: 272a40b465a9
Revises: 4bc2299e3f39, n4q6s8m0o2k3
Create Date: 2026-10-22 14:04:03.364141

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '272a40b465a9'
down_revision: Union[str, Sequence[str], None] = ('4bc2299e3f39', 'n4q6s8m0o2k3')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
