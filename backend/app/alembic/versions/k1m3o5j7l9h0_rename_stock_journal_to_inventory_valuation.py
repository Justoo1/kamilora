"""rename the Stock journal to Inventory Valuation

Revision ID: k1m3o5j7l9h0
Revises: 3210e6a6879a
Create Date: 2026-10-01

The journal stock valuation posts into (code STJ) was seeded as "Stock". Odoo
calls it Inventory Valuation, and so does anyone in finance reading the
journal list, so new companies are seeded with that name and existing ones
are renamed here.

Only where it is still called "Stock": a journal somebody has already renamed
on purpose keeps the name they chose. Its entries are untouched — this changes
a label, not the ledger.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k1m3o5j7l9h0"
down_revision: str | Sequence[str] | None = "3210e6a6879a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE journals SET name = 'Inventory Valuation' "
            "WHERE code = 'STJ' AND name = 'Stock'"
        )
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE journals SET name = 'Stock' "
            "WHERE code = 'STJ' AND name = 'Inventory Valuation'"
        )
    )
