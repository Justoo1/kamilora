"""ai_conversations.active_apps — two-stage tool routing state

AI Assistant v2 §A2 (docs/AI_ASSISTANT_V2_PLAN.md): the agent loop exposes
only a core set of tools plus the tools of the conversation's ACTIVE apps once
a user's permitted toolset outgrows the staging threshold. The active set is
per conversation, so it is persisted here — a JSONB list of app-name strings,
oldest first, capped in code (tools/registry.MAX_ACTIVE_APPS).

Nullable with no default: rows that predate v2 read as "no active apps",
which is also what a brand-new conversation starts with.

Hand-written — autogenerate picks up unrelated in-flight drift from other
modules on this branch (house gotcha; see the Phase 0 ai_assistant migration).

Revision ID: a9c4e7d12f58
Revises: f98e5d64e425
Create Date: 2026-10-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a9c4e7d12f58"
down_revision: str | Sequence[str] | None = "f98e5d64e425"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_conversations",
        sa.Column("active_apps", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_conversations", "active_apps")
