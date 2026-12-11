"""substance retested_date

Revision ID: 56e10cf7092f
Revises: 67c2aa7d30a7
Create Date: 2026-11-20 12:04:52.548751

Adds `st_substance.retested_date` -- when the substance was last
re-tested (e.g. a stability/potency re-check for material held past its
original test date). Nullable, no backfill: existing rows simply have none.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "56e10cf7092f"
down_revision: Union[str, Sequence[str], None] = "67c2aa7d30a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("st_substance", sa.Column("retested_date", sa.Date(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("st_substance", "retested_date")
