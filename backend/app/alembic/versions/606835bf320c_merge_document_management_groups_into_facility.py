"""merge document_management groups into facility

Joins develop's Document Management roles migration (0f6c2d9e4b71) with the
facility branch's merge head (b8e41c7d92a5) — both branched off a1693ea725b8 —
so the history has a single head again. No schema change.

Revision ID: 606835bf320c
Revises: 0f6c2d9e4b71, b8e41c7d92a5
Create Date: 2026-10-12 12:48:13.229553

"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "606835bf320c"
down_revision: Union[str, Sequence[str], None] = ("0f6c2d9e4b71", "b8e41c7d92a5")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
