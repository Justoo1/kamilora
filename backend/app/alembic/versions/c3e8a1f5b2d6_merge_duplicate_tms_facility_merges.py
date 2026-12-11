"""merge duplicate tms/facility merge heads

7284a6de7483 (develop) and d7a3f9c2e815 (PR #318) were written independently
to fix the same split — both revise 606835bf320c + 8b4e1d7c3a95 — and both
landed on develop, leaving two heads again. Both are already shipped, so
neither can be deleted without stranding a database that recorded it; this
joins them instead. No schema change.

Revision ID: c3e8a1f5b2d6
Revises: 7284a6de7483, d7a3f9c2e815
Create Date: 2026-10-12

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "c3e8a1f5b2d6"
down_revision: str | Sequence[str] | None = ("7284a6de7483", "d7a3f9c2e815")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
