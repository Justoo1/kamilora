"""add study state_before_terminal

Revision ID: 56ba45cc69af
Revises: a8ec02f39bf2
Create Date: 2026-10-30 14:55:20.241348

Lets "Uncancel"/"Unarchive" restore a study to the exact state it left,
rather than guessing a default. Reuses the enum type `state` already uses --
`create_type=False`, since `sr_study_state_enum` exists from
4c195fca3e25_add_study_radar_study_aggregate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "56ba45cc69af"
down_revision: str | Sequence[str] | None = "a8ec02f39bf2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sr_study",
        sa.Column(
            "state_before_terminal",
            postgresql.ENUM(name="sr_study_state_enum", create_type=False),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("sr_study", "state_before_terminal")
