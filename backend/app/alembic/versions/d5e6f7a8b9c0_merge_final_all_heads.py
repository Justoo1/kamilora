"""Merge all diverged heads into single head

Final merge combining:
- 14b5c6d7e8f9 (purchase + pricelist + inventory merge)
- c7f1a4e9b2d3 (sop index snapshots + sop_tracker collapse merge)

Revision ID: d5e6f7a8b9c0
Revises: 14b5c6d7e8f9, c7f1a4e9b2d3
Create Date: 2026-08-25
"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'd5e6f7a8b9c0'
down_revision: Union[str, Sequence[str], None] = ('14b5c6d7e8f9', 'c7f1a4e9b2d3')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
