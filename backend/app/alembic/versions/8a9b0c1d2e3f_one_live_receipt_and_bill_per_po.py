"""at most one live receipt and one live bill per purchase order

Partial unique indexes, so the rule holds even against a race that slips past
the service-layer guards in ``create_receipt_from_po`` / ``create_bill_from_po``.

"Live" excludes documents that have been undone, because a receipt raised by
mistake and cancelled — or a bill that has been reversed — must not block the
order forever:

  * stock_pickings: unique on purchase_order_id WHERE state <> 'cancel'
  * invoices:       unique on purchase_order_id WHERE status <> 'reversed'

Both predicates also skip NULL purchase_order_id, so pickings and invoices not
raised from a PO are unaffected (a unique index ignores NULLs anyway, but the
predicate keeps the index small).

Existing data was checked before writing this: no PO had more than one live
receipt or bill. Note PO00007 carries a cancelled receipt *and* a done one —
which is why the predicate is needed; a plain unique index on
purchase_order_id would have failed to build on that row.

Revision ID: 8a9b0c1d2e3f
Revises: 7f8a9b0c1d2e
Create Date: 2026-09-14

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "8a9b0c1d2e3f"
down_revision = "7f8a9b0c1d2e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_stock_pickings_one_live_per_po",
        "stock_pickings",
        ["purchase_order_id"],
        unique=True,
        postgresql_where=sa.text(
            "purchase_order_id IS NOT NULL AND state <> 'cancel'"
        ),
    )
    op.create_index(
        "uq_invoices_one_live_per_po",
        "invoices",
        ["purchase_order_id"],
        unique=True,
        postgresql_where=sa.text(
            "purchase_order_id IS NOT NULL AND status <> 'reversed'"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_invoices_one_live_per_po", table_name="invoices")
    op.drop_index("uq_stock_pickings_one_live_per_po", table_name="stock_pickings")
