"""returns link a transfer to the one it sends back

Revision ID: e3a91f7c2b58
Revises: b7d3e05c9142
Create Date: 2026-08-20 18:10:00.000000

NAP-184. Returning goods had no path: you hand-built a transfer in the opposite
direction, got every end right yourself, and nothing recorded what it reversed.

``stock_pickings.return_of_id`` is a nullable self-FK to the validated transfer
being sent back.

**A distinct column, not a reuse of ``backorder_id``.** They look alike and mean
opposite things: a backorder is what did *not* arrive yet, a return is what came
back after it did. The Overview counts outstanding work with
``backorder_id IS NOT NULL``, so folding returns into that column would make the
card report returns as unfinished receipts.

**SET NULL, not CASCADE.** Deleting the original must not delete the return —
the return moved real stock, and its movements have to stay explainable.

Adds one column and its FK, and nothing else — no autogenerate, because models
and migrations are known to have drifted in places and a generated revision here
would sweep that drift up with it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e3a91f7c2b58"
down_revision: str | Sequence[str] | None = "b7d3e05c9142"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK_NAME = "fk_stock_pickings_return_of_id"
INDEX_NAME = "ix_stock_pickings_return_of_id"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "stock_pickings",
        sa.Column("return_of_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(INDEX_NAME, "stock_pickings", ["return_of_id"])
    op.create_foreign_key(
        FK_NAME,
        "stock_pickings",
        "stock_pickings",
        ["return_of_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(FK_NAME, "stock_pickings", type_="foreignkey")
    op.drop_index(INDEX_NAME, table_name="stock_pickings")
    op.drop_column("stock_pickings", "return_of_id")
