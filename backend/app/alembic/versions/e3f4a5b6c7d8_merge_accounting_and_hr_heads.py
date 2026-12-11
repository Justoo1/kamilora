"""merge accounting and hr heads

Revision ID: e3f4a5b6c7d8
Revises: a1b2c3d4e5f7, 3e8968048b6d
Create Date: 2026-05-14 00:00:00.000000

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'e3f4a5b6c7d8'
down_revision: Union[str, Sequence[str], None] = ('a1b2c3d4e5f7', 'f0f5aa3a78b8')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
