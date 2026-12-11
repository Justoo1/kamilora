"""merge study radar config head with test management vaccines head

Revision ID: 0d69536c3ca9
Revises: 5e0feb905b5b, c3e5g7b9d1f2
Create Date: 2026-09-23 17:40:56.665882

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0d69536c3ca9'
down_revision: Union[str, Sequence[str], None] = ('5e0feb905b5b', 'c3e5g7b9d1f2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
