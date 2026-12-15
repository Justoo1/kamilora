"""Company settings for working with no connection

Revision ID: f7b9d1e3a5c6
Revises: e6a8c0d2f4b5
Create Date: 2026-12-15
"""

import sqlalchemy as sa
from alembic import op

revision = "f7b9d1e3a5c6"
down_revision = "e6a8c0d2f4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column(
            "offline_allowed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "companies",
        sa.Column(
            "offline_max_days",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("14"),
        ),
    )


def downgrade() -> None:
    op.drop_column("companies", "offline_max_days")
    op.drop_column("companies", "offline_allowed")
