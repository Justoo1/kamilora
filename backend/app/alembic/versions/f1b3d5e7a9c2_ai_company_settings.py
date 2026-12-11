"""AI assistant: the company's model choice, set by an administrator

``ai_company_settings`` (one row per company): ``provider`` — the model every
conversation uses; null = the deployment's AI_PROVIDER and fallbacks. Users
no longer pick a model per conversation (``ai_conversations.provider`` stays,
unused, for history).

Revision ID: f1b3d5e7a9c2
Revises: e5a9c3d7b2f4
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f1b3d5e7a9c2"
down_revision: str | Sequence[str] | None = "e5a9c3d7b2f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_company_settings",
        sa.Column("provider", sa.String(length=32), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_ai_company_settings_company"),
    )
    op.create_index(
        op.f("ix_ai_company_settings_company_id"),
        "ai_company_settings",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_company_settings_id"), "ai_company_settings", ["id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_company_settings_id"), table_name="ai_company_settings")
    op.drop_index(
        op.f("ix_ai_company_settings_company_id"), table_name="ai_company_settings"
    )
    op.drop_table("ai_company_settings")
