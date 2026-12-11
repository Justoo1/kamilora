"""merge localization and varchar constraint heads

Revision ID: d1e2f3a4b5c6
Revises: c1d2e3f4a5b6, c9a8b7c6d5e4
Create Date: 2026-04-16 00:00:00.000000

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, Sequence[str], None] = ('c1d2e3f4a5b6', 'c9a8b7c6d5e4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
