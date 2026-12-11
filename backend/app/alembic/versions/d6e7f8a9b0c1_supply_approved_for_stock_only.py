"""Supply Ordering: a request approved for what is in stock only

When the shelf is short, the approver now chooses: issue what is there and
order the rest, or issue only what is there (Nii, 2026-10-20). The second
choice is recorded on the request so it is never offered for an RFQ and
closes once that much is issued.

Revision ID: d6e7f8a9b0c1
Revises: c4d5e6f7a8b9
Create Date: 2026-10-20 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6e7f8a9b0c1"
down_revision: str | Sequence[str] | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "so_item_requests",
        sa.Column(
            "stock_only",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("so_item_requests", "stock_only")
