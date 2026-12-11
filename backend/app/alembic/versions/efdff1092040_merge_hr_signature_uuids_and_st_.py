"""merge hr signature uuids and st reference value description heads

Revision ID: efdff1092040
Revises: a7c4e2f91b30, 5c01522a7f30
Create Date: 2026-11-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'efdff1092040'
down_revision: Union[str, Sequence[str], None] = ('a7c4e2f91b30', '5c01522a7f30')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
