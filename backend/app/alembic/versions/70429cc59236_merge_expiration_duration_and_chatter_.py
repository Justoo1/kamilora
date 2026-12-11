"""merge expiration_duration and chatter activities heads

9933eb6412de (company.expiration_duration, this branch) and d9f1a3c5e7b2
(chatter scheduled activities, brought in from develop) both descend from
b2172d8b4f2f / c8e3f5a7b2d4 and were written independently on separate
branches, leaving two heads once merged. This joins them. No schema change.

Revision ID: 70429cc59236
Revises: 9933eb6412de, d9f1a3c5e7b2
Create Date: 2026-10-15 06:43:37.135506

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '70429cc59236'
down_revision: Union[str, Sequence[str], None] = ('9933eb6412de', 'd9f1a3c5e7b2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
