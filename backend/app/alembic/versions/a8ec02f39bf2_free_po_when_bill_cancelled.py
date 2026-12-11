"""free po when bill cancelled

Revision ID: a8ec02f39bf2
Revises: 0f3989b60dda
Create Date: 2026-10-28 12:45:46.379294

Second half of 0f3989b60dda, split out because Postgres refuses to reference
a brand-new enum value inside the transaction that added it. Recreates
`uq_invoices_one_live_per_po` to also free a purchase order when its bill is
`cancelled`, not only `reversed` -- a cancelled bill is just as void, and
``purchase/services.py``'s own ``_live_bill``/``_qty_billed_map`` already
treat the two the same way.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8ec02f39bf2"
down_revision: str | Sequence[str] | None = "0f3989b60dda"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("uq_invoices_one_live_per_po", table_name="invoices")
    op.create_index(
        "uq_invoices_one_live_per_po",
        "invoices",
        ["purchase_order_id"],
        unique=True,
        postgresql_where=sa.text(
            "purchase_order_id IS NOT NULL AND status NOT IN ('reversed', 'cancelled')"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_invoices_one_live_per_po", table_name="invoices")
    op.create_index(
        "uq_invoices_one_live_per_po",
        "invoices",
        ["purchase_order_id"],
        unique=True,
        postgresql_where=sa.text("purchase_order_id IS NOT NULL AND status <> 'reversed'"),
    )
