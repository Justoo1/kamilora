"""allow several operation types per direction (NAP-142)

A warehouse was limited to one operation type per direction, so "Receipts" and
"Returns" could not both exist. Odoo allows several; this matches it.

The constraint moves rather than disappearing. What genuinely has to be unique
is the **sequence code**, because each type keeps its own counter: two incoming
types both coded ``IN`` in one warehouse would each independently issue
``WH/IN/00001``, and the second would fail against
``uq_stock_picking_name_per_company`` halfway through creating a transfer.

Revision ID: b7e3d09c5142
Revises: 9d4a7e21c8b5
Create Date: 2026-08-09 00:05:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e3d09c5142"
down_revision: str | Sequence[str] | None = "9d4a7e21c8b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(
        "uq_stock_picking_type_per_wh", "stock_picking_types", type_="unique"
    )
    op.create_unique_constraint(
        "uq_stock_picking_type_sequence_per_wh",
        "stock_picking_types",
        ["company_id", "warehouse_id", "sequence_code"],
    )


def downgrade() -> None:
    """Downgrade schema.

    Going back can fail, and honestly so: if a warehouse has since gained a
    second type in the same direction, the old constraint cannot be recreated
    without deleting one. Better to stop with a constraint violation than to
    guess which operation type someone no longer needs.
    """
    op.drop_constraint(
        "uq_stock_picking_type_sequence_per_wh",
        "stock_picking_types",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_stock_picking_type_per_wh",
        "stock_picking_types",
        ["company_id", "warehouse_id", "code"],
    )
