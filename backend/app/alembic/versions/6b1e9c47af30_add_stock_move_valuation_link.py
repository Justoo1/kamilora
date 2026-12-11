"""add stock move unit cost and journal entry link (NAP-140)

``unit_cost`` is what a unit was worth on this particular movement — prefilled
from the product's cost and editable on a receipt, which is the one place a
genuinely new price enters before NAP-141 brings bills.

``account_move_id`` is the journal entry the movement was posted in. Several
moves on one transfer share a single entry, so this is many-to-one: the "one
entry with several lines, not one entry per line" rule.

Hand-written for the same reason as 313a8f80a243 — autogenerate also picks up
pre-existing drift between the models and this database that has nothing to do
with this story.

Revision ID: 6b1e9c47af30
Revises: 313a8f80a243
Create Date: 2026-08-08 12:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6b1e9c47af30"
down_revision: str | Sequence[str] | None = "313a8f80a243"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Nullable on purpose: every move that already exists predates valuation,
    # and backfilling a cost onto historical movements would be inventing data.
    op.add_column(
        "stock_moves",
        sa.Column("unit_cost", sa.Numeric(18, 6), nullable=True),
    )
    op.add_column(
        "stock_moves",
        sa.Column("account_move_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_stock_moves_account_move_id",
        "stock_moves",
        "account_moves",
        ["account_move_id"],
        ["id"],
        # Deleting an entry must not delete the stock history explaining it.
        ondelete="SET NULL",
    )
    # Answers "which movements produced this entry?" — the audit direction the
    # story asks for, and a plain FK alone would make it a sequential scan.
    op.create_index(
        "ix_stock_moves_account_move_id",
        "stock_moves",
        ["account_move_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_stock_moves_account_move_id", table_name="stock_moves")
    op.drop_constraint(
        "fk_stock_moves_account_move_id", "stock_moves", type_="foreignkey"
    )
    op.drop_column("stock_moves", "account_move_id")
    op.drop_column("stock_moves", "unit_cost")
