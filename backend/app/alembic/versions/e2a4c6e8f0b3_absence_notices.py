"""Absence notices to guardians: when one was sent for a register line.

``att_lines.guardian_notified_at`` is set when the student's guardians are
emailed about an absence, so a register saved again doesn't email them twice.

Revision ID: e2a4c6e8f0b3
Revises: c7e1f3a5b9d2
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "e2a4c6e8f0b3"
down_revision = "c7e1f3a5b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "att_lines",
        sa.Column("guardian_notified_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("att_lines", "guardian_notified_at")
