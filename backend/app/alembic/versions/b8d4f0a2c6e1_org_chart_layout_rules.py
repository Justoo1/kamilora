"""org charts — rule-based layout mode

Revision ID: b8d4f0a2c6e1
Revises: a7c3e9f1b2d4
Create Date: 2026-11-19 10:00:00.000000

HR's and Consultant Management's org charts can be laid out from rules
(per manager: team in a row or a column, collapsed or not) instead of the
hand-dragged layout, so a new hire or a manager change never needs the chart
tidied by hand. `layout_mode` picks which; every existing chart stays
"manual", exactly as it draws today. See core/org_chart_layout.py.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f0a2c6e1"
down_revision: str | Sequence[str] | None = "a7c3e9f1b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("hr_org_chart_data", "consultant_org_chart_data")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column(
                "layout_mode",
                sa.String(16),
                nullable=False,
                server_default="manual",
            ),
        )
        op.add_column(table, sa.Column("layout_rules", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "layout_rules")
        op.drop_column(table, "layout_mode")
