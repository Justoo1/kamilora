"""link bills and invoices to stock moves (NAP-141)

Three things, all in service of draining Stock Input and Stock Output:

* ``invoice_lines.product_id`` — what a line is actually for. Points at the
  variant, because that is what stock moves and quants hang off.
* ``stock_settlements`` — how much of a stock move a document line covers.
  Many-to-many with a quantity, because one bill can cover several receipts and
  one receipt can be billed across several bills.
* ``product_categories.stock_price_difference_account_id`` — where the gap
  between a bill's price and the cost the receipt capitalised goes, instead of
  retroactively rewriting stock valuation.

Hand-written, like the other NAP-13x/14x migrations: autogenerate keeps
sweeping in pre-existing drift that belongs to no story.

Revision ID: 9d4a7e21c8b5
Revises: 8c2fd105e6b4
Create Date: 2026-08-08 14:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9d4a7e21c8b5"
down_revision: str | Sequence[str] | None = "8c2fd105e6b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "invoice_lines",
        sa.Column("product_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoice_lines_product_id",
        "invoice_lines",
        "product_variants",
        ["product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_invoice_lines_product", "invoice_lines", ["product_id"])

    op.add_column(
        "product_categories",
        sa.Column("stock_price_difference_account_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_product_categories_stock_price_difference_account_id",
        "product_categories",
        "accounts",
        ["stock_price_difference_account_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "stock_settlements",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("invoice_line_id", sa.UUID(), nullable=False),
        sa.Column("stock_move_id", sa.UUID(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False, server_default="0"),
        # Matches CoreModel's timestamps — nullable, as the base declares them.
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.ForeignKeyConstraint(
            ["invoice_line_id"], ["invoice_lines.id"], ondelete="CASCADE"
        ),
        # RESTRICT: a settled move is audit trail. Deleting it would silently
        # unbalance a posted entry.
        sa.ForeignKeyConstraint(
            ["stock_move_id"], ["stock_moves.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.CheckConstraint("quantity > 0", name="ck_stock_settlement_qty_positive"),
        sa.UniqueConstraint(
            "invoice_line_id", "stock_move_id", name="uq_stock_settlement_line_move"
        ),
    )
    op.create_index("ix_stock_settlements_company", "stock_settlements", ["company_id"])
    op.create_index(
        "ix_stock_settlements_invoice_line", "stock_settlements", ["invoice_line_id"]
    )
    # The question the reconciliation report asks: how much of this move has
    # been settled so far?
    op.create_index(
        "ix_stock_settlements_stock_move", "stock_settlements", ["stock_move_id"]
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_stock_settlements_stock_move", table_name="stock_settlements")
    op.drop_index("ix_stock_settlements_invoice_line", table_name="stock_settlements")
    op.drop_index("ix_stock_settlements_company", table_name="stock_settlements")
    op.drop_table("stock_settlements")

    op.drop_constraint(
        "fk_product_categories_stock_price_difference_account_id",
        "product_categories",
        type_="foreignkey",
    )
    op.drop_column("product_categories", "stock_price_difference_account_id")

    op.drop_index("ix_invoice_lines_product", table_name="invoice_lines")
    op.drop_constraint("fk_invoice_lines_product_id", "invoice_lines", type_="foreignkey")
    op.drop_column("invoice_lines", "product_id")
