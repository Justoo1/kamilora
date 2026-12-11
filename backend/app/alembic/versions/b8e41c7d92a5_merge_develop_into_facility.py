"""merge develop into facility

Joins the QADM reference-prefix migration (d5f2a9c4b81e) with develop's
a1693ea725b8 merge head so the history has a single head again. No schema change.

Revision ID: b8e41c7d92a5
Revises: d5f2a9c4b81e, a1693ea725b8
Create Date: 2026-10-12 10:00:00.000000

"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "b8e41c7d92a5"
down_revision: Union[str, Sequence[str], None] = ("d5f2a9c4b81e", "a1693ea725b8")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
