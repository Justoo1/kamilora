"""add qty/price check constraints to purchase_order_lines

Mirrors the pair already on ``invoice_lines``
(``ck_invoice_line_qty_positive`` / ``ck_invoice_line_price_non_negative``):

  * ``product_qty > 0``   — a zero or negative ordered quantity is meaningless
  * ``price_unit >= 0``   — zero is legitimate (a free sample or replacement, and
    ``_default_price_from_supplier`` yields zero when a vendor has no price on
    file), but negative is not

Existing rows were checked before writing this: 4 lines, none violating either
condition, so the ALTERs validate without a data fix.

Revision ID: 7f8a9b0c1d2e
Revises: 6e7f8a9b0c1d
Create Date: 2026-09-14

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "7f8a9b0c1d2e"
down_revision = "6e7f8a9b0c1d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_purchase_order_line_qty_positive",
        "purchase_order_lines",
        "product_qty > 0",
    )
    op.create_check_constraint(
        "ck_purchase_order_line_price_non_negative",
        "purchase_order_lines",
        "price_unit >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_purchase_order_line_price_non_negative",
        "purchase_order_lines",
        type_="check",
    )
    op.drop_constraint(
        "ck_purchase_order_line_qty_positive",
        "purchase_order_lines",
        type_="check",
    )
