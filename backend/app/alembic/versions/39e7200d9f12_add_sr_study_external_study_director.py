"""add sr_study external_study_director

Revision ID: 39e7200d9f12
Revises: 0d69536c3ca9
Create Date: 2026-09-24 15:27:21.278794

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '39e7200d9f12'
down_revision: Union[str, Sequence[str], None] = '0d69536c3ca9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "sr_study",
        sa.Column("external_study_director", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("sr_study", "external_study_director")
