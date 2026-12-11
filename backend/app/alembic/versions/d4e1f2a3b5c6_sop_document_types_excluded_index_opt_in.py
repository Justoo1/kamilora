"""sop_document_types excluded_index becomes opt-in

Revision ID: d4e1f2a3b5c6
Revises: 9a97e8146973
Create Date: 2026-08-10 09:12:04.118370

The SOP index report never read excluded_index, and the column defaulted to
True, so every row in every tenant carries "exclude me" without anyone having
chosen it. Now that the report honours the flag, those stale True values would
empty the index outright. Clear them once so the index keeps showing what it
shows today; admins opt in to excluding a type from here on.

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e1f2a3b5c6"
down_revision: str | Sequence[str] | None = "9a97e8146973"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("UPDATE sop_document_types SET excluded_index = false")


def downgrade() -> None:
    """Downgrade schema."""
    # Deliberately a no-op. The pre-backfill values were never read by anything
    # and are not recoverable; restoring a blanket True would hide every type
    # from the index, which is the bug this migration exists to undo.
