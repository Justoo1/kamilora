"""facility: reservations made by New Planning follow the plan

Revision ID: a7c3e9f1d248
Revises: f4a8c2e6b913
Create Date: 2026-12-01 15:00:00.000000

Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9f1d248"
down_revision: str | Sequence[str] | None = "f4a8c2e6b913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "facility_reservations",
        sa.Column(
            "dates_from_plan", sa.Boolean(), server_default="false", nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("facility_reservations", "dates_from_plan")
