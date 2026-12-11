"""merge inventory improvements with develop

Revision ID: c8520d1dd1c5
Revises: 5444a786d9fa, d5c93f27ab41
Create Date: 2026-09-01 10:38:47.158980

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8520d1dd1c5'
down_revision: Union[str, Sequence[str], None] = ('5444a786d9fa', 'd5c93f27ab41')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
