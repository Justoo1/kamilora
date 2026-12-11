"""Merge pricelist and purchase heads

Revision ID: 13a4b5c6d7e8
Revises: 12c3d4e5f6a7, d0e1f2a3b4c5
Create Date: 2026-08-25
"""

from collections.abc import Sequence

revision: str = "13a4b5c6d7e8"
down_revision: str | Sequence[str] | None = ("12c3d4e5f6a7", "d0e1f2a3b4c5")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
