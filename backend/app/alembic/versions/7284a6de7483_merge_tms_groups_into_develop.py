"""merge tms groups into develop

Joins the facility branch's merge head (606835bf320c, PR #317) with the
Test Management Odoo-groups migration (8b4e1d7c3a95, PR #316) — the two PRs
merged into develop independently — so the history has a single head again.
No schema change.

Revision ID: 7284a6de7483
Revises: 606835bf320c, 8b4e1d7c3a95
Create Date: 2026-10-12

"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "7284a6de7483"
down_revision: Union[str, Sequence[str], None] = ("606835bf320c", "8b4e1d7c3a95")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
