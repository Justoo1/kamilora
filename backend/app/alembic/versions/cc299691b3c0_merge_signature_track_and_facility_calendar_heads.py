"""merge signature-track and facility/calendar report heads

Revision ID: cc299691b3c0
Revises: 0d69536c3ca9, e1a2b3c4d5f6
Create Date: 2026-09-24

"""
from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "cc299691b3c0"
down_revision: str | Sequence[str] | None = ("0d69536c3ca9", "e1a2b3c4d5f6")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
