"""chatter: is_system on messages (system audit entries can't be deleted)

Revision ID: f2b6c8d0e1a3
Revises: e1a5b7c9d0f4
Create Date: 2026-11-17 13:00:00.000000

A module's own audit-trail notes ("Version 2 uploaded", "State: Draft → QA
Review") were Chatter notes authored by the acting user, so that user (or an
admin) could delete them — against QA rule CB-26. They are now flagged
is_system and the API refuses to delete them. Existing rows default to
false: a past system note can't be told apart from a person's own note.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2b6c8d0e1a3"
down_revision: str | Sequence[str] | None = "e1a5b7c9d0f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "chatter_messages",
        sa.Column("is_system", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("chatter_messages", "is_system")
