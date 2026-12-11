"""Synapse: remember which earlier copy a restored version came from

``synapse_attachment_versions.restored_from``: set on a version made by
restoring an earlier one (0 = the file as uploaded), so the versions screen
can say so. NULL for a version made by editing.

Revision ID: c9e1a3b5d7f2
Revises: b7d2f4a6c8e1
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e1a3b5d7f2"
down_revision: str | Sequence[str] | None = "b7d2f4a6c8e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "synapse_attachment_versions",
        sa.Column("restored_from", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("synapse_attachment_versions", "restored_from")
