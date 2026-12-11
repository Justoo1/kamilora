"""AI assistant: notes users ask it to remember, and the switch for them

- ``ai_user_memories``: short notes a user adds on the chat page; read as
  preferences on every turn.
- ``ai_user_preferences.use_memory`` (default true): off stops the notes
  reaching any answer without deleting them.

Revision ID: e5a9c3d7b2f4
Revises: d8f2b4a6c0e1
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e5a9c3d7b2f4"
down_revision: str | Sequence[str] | None = "d8f2b4a6c0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_user_memories",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("text", sa.String(length=300), nullable=False),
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
    )
    op.create_index(
        op.f("ix_ai_user_memories_user_id"),
        "ai_user_memories",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_user_memories_company_id"),
        "ai_user_memories",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_user_memories_id"), "ai_user_memories", ["id"], unique=False
    )
    op.add_column(
        "ai_user_preferences",
        sa.Column("use_memory", sa.Boolean(), server_default="true", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("ai_user_preferences", "use_memory")
    op.drop_index(op.f("ix_ai_user_memories_id"), table_name="ai_user_memories")
    op.drop_index(op.f("ix_ai_user_memories_company_id"), table_name="ai_user_memories")
    op.drop_index(op.f("ix_ai_user_memories_user_id"), table_name="ai_user_memories")
    op.drop_table("ai_user_memories")
