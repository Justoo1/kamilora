"""AI assistant: per-user preferences (the morning digest email)

``ai_user_preferences`` — one row per user who changed an assistant setting:
``daily_digest`` (email the digest each morning, off by default) and
``digest_last_sent_on`` (the company-local day it last went, so the hourly
job sends at most one a day).

Revision ID: c2e6a8d4f0b3
Revises: a4c8e2f6b1d9
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c2e6a8d4f0b3"
down_revision: str | Sequence[str] | None = "a4c8e2f6b1d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_user_preferences",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("daily_digest", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("digest_last_sent_on", sa.Date(), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index(
        op.f("ix_ai_user_preferences_company_id"),
        "ai_user_preferences",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_user_preferences_id"), "ai_user_preferences", ["id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_user_preferences_id"), table_name="ai_user_preferences")
    op.drop_index(
        op.f("ix_ai_user_preferences_company_id"), table_name="ai_user_preferences"
    )
    op.drop_table("ai_user_preferences")
