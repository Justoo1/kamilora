"""backfill sop_versions.locked from state

Revision ID: e5f2a3b4c6d7
Revises: d4e1f2a3b5c6
Create Date: 2026-08-10 09:41:55.204881

sop_versions.locked defaulted to True and was never written by anything, so
every row reads "locked" — including drafts actively being edited. Now that
approval sets the flag and edit mode honours it, align the existing rows with
what they actually are: approved revisions are locked, everything still in
flight is not.

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f2a3b4c6d7"
down_revision: str | Sequence[str] | None = "d4e1f2a3b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        """
        UPDATE sop_versions
        SET locked = (state = 'approved'),
            can_edit = (state <> 'approved')
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Restore the pre-fix state: every row locked and editable, which is what the
    # unwritten column defaults produced. Neither flag was read before, so this
    # is lossless.
    op.execute("UPDATE sop_versions SET locked = true, can_edit = true")
