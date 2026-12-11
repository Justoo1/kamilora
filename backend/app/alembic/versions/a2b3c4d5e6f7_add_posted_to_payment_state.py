"""add_posted_to_payment_state

Revision ID: a2b3c4d5e6f7
Revises: f1e2d3c4b5a6
Create Date: 2026-05-28 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, Sequence[str], None] = "f1e2d3c4b5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE payment_state_enum ADD VALUE IF NOT EXISTS 'posted'"
    )


def downgrade() -> None:
    # PostgreSQL does not support removing enum values; leave as-is on downgrade.
    pass
