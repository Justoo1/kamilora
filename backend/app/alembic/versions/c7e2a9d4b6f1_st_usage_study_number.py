"""substance tracker: free-text study number on a custody record

Adds st_substance_usage.study_number (VARCHAR(32), nullable). Filled from the
linked study when one is chosen; typed by the user when the draw belongs to a
study that is not in Study Radar.

Revision ID: c7e2a9d4b6f1
Revises: ae101850b772
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7e2a9d4b6f1"
down_revision: str | Sequence[str] | None = "ae101850b772"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "st_substance_usage",
        sa.Column("study_number", sa.String(32), nullable=True),
    )
    # Existing rows that point at a study keep showing its number.
    op.execute(
        "UPDATE st_substance_usage u SET study_number = s.study_number "
        "FROM sr_study s WHERE u.study_id = s.id AND s.study_number IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("st_substance_usage", "study_number")
