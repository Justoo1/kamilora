"""merge test_management QA round into facility

Joins the Test Management QA round's migrations (#316, ending 8b4e1d7c3a95)
with the facility merge head (#317, 606835bf320c) — both branched off
0f6c2d9e4b71, and each PR's CI passed on its own — so the history has a
single head again and `alembic upgrade head` can run. No schema change.

Revision ID: d7a3f9c2e815
Revises: 606835bf320c, 8b4e1d7c3a95
Create Date: 2026-10-12 14:10:00.000000

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "d7a3f9c2e815"
down_revision: str | Sequence[str] | None = ("606835bf320c", "8b4e1d7c3a95")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
