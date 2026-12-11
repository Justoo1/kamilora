"""AI assistant: the page a message was sent from, and Chatter's "via" marker

- ``ai_messages.page_context`` (JSONB, null): the browser path a user message
  was sent from, so the assistant knows what "this record" means.
- ``chatter_messages.via`` (varchar 32, null): "ai_assistant" on entries
  written by a change made through the assistant; null for the ordinary UI.
  Existing rows stay null — nothing before this marked them.

Revision ID: a4c8e2f6b1d9
Revises: d3f8a1b6c5e2
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a4c8e2f6b1d9"
down_revision: str | Sequence[str] | None = "d3f8a1b6c5e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_messages",
        sa.Column(
            "page_context", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column(
        "chatter_messages",
        sa.Column("via", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chatter_messages", "via")
    op.drop_column("ai_messages", "page_context")
