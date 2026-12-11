"""attachments: add res_name (captured display title of the target record)

Revision ID: b7d2e6a1f453
Revises: a1c3f9d8e204
Create Date: 2026-11-12

A snapshot, not a live lookup: Chatter's registry already names the title
attribute for every registered model (`title_field`), so the attachment
service reads it once at upload time and stores it here -- it does not track
later renames, and it is never backfilled onto a row that points at a
record since deleted. Nullable: optional, same as the column itself declares.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2e6a1f453"
down_revision: str | Sequence[str] | None = "a1c3f9d8e204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "attachments", sa.Column("res_name", sa.String(length=255), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("attachments", "res_name")
