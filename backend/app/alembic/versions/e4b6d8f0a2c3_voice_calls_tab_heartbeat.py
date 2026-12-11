"""synapse calls: which tab holds each person's place on a call, and when it last said so

Another tab or another computer of the same person can no longer end a call
they are on elsewhere, and a person whose browser crashed is taken off the
call once their tab stops checking in (instead of after eight hours).

Revision ID: e4b6d8f0a2c3
Revises: d2a4c6e8f0b1
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4b6d8f0a2c3"
down_revision: str | Sequence[str] | None = "d2a4c6e8f0b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vc_participants", sa.Column("tab_id", sa.String(64), nullable=True))
    op.add_column(
        "vc_participants",
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("vc_participants", "seen_at")
    op.drop_column("vc_participants", "tab_id")
