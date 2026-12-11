"""Merge inventory/sop into main migration chain

Revision ID: 14b5c6d7e8f9
Revises: 13a4b5c6d7e8, 64a37bee67e7
Create Date: 2026-08-25
"""

from collections.abc import Sequence

revision: str = "14b5c6d7e8f9"
down_revision: str | Sequence[str] | None = ("13a4b5c6d7e8", "64a37bee67e7")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
