"""merge sop and accounting heads

Revision ID: b2e8f3c4d5a6
Revises: 76c118aa7970, 0a6d6811897e
Create Date: 2026-05-20 00:00:00.000000

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'b2e8f3c4d5a6'
down_revision: Union[str, Sequence[str], None] = ('76c118aa7970', '0a6d6811897e')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
