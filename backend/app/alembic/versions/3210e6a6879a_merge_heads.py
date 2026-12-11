"""merge heads

Revision ID: 3210e6a6879a
Revises: 7b1f3a9c2e4d, j0l2n4i6k8g9
Create Date: 2026-09-29 19:20:33.211072

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3210e6a6879a'
down_revision: Union[str, Sequence[str], None] = ('7b1f3a9c2e4d', 'j0l2n4i6k8g9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
