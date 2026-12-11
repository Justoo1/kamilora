"""add_cancelled_to_payment_state

Revision ID: 535518d9a2dc
Revises: e3f4a5b6c7d8
Create Date: 2026-05-14 18:10:15.755238

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '535518d9a2dc'
down_revision: Union[str, Sequence[str], None] = 'e3f4a5b6c7d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE payment_state_enum ADD VALUE IF NOT EXISTS 'cancelled'")


def downgrade() -> None:
    # PostgreSQL does not support removing enum values; leave as-is on downgrade.
    pass
