"""add prior_state to sop_versions

Revision ID: 824cd0834cdd
Revises: 2f739f488a53
Create Date: 2026-05-25 17:08:04.464467

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '824cd0834cdd'
down_revision: Union[str, Sequence[str], None] = '2f739f488a53'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    sop_version_state = sa.Enum(
        "draft", "inqueue", "approved", "rejected", "edit",
        name="sop_version_state",
        create_type=False,
    )
    op.add_column(
        "sop_versions",
        sa.Column("prior_state", sop_version_state, nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("sop_versions", "prior_state")
