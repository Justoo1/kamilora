"""purchase_order_lines.vendor_code: the vendor's code for the product

Revision ID: a1c3e5g7i9k2
Revises: f3b5d7e9a1c2
Create Date: 2026-11-05 10:00:00.000000

What the vendor calls the product (product_suppliers.product_code for the
order's vendor), printed in its own column on the RFQ/PO. Set by the app when a
line is made, when its product or a draft/sent order's vendor changes, and on
Send and Confirm (a draft shows the product's current code until then).

Backfill: open RFQs only (draft, sent), so the next print of an RFQ not yet
confirmed carries the codes. Confirmed and cancelled orders are left as they
were sent. The vendor line is chosen as the app chooses it
(products/services.py _seller_alias): a variant's own line before the
product's, the vendor or its parent company, then sequence, min_qty desc,
price, created_at, id.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c3e5g7i9k2"
down_revision: Union[str, Sequence[str], None] = "f3b5d7e9a1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "purchase_order_lines",
        sa.Column("vendor_code", sa.String(length=64), nullable=True),
    )
    op.execute(
        """
        UPDATE purchase_order_lines l
        SET vendor_code = pick.code
        FROM (
            SELECT DISTINCT ON (l2.id)
                l2.id AS line_id,
                NULLIF(btrim(s.product_code), '') AS code
            FROM purchase_order_lines l2
            JOIN purchase_orders o ON o.id = l2.order_id
            JOIN product_variants v ON v.id = l2.product_id
            JOIN partners p ON p.id = o.vendor_id
            JOIN product_suppliers s
              ON s.company_id = o.company_id
             AND s.product_tmpl_id = v.product_tmpl_id
             AND s.partner_id IN (p.id, p.parent_id)
             AND (s.product_id = l2.product_id OR s.product_id IS NULL)
            WHERE o.state::text IN ('draft', 'sent')
            ORDER BY l2.id, (s.product_id IS NULL), s.sequence,
                     s.min_qty DESC, s.price, s.created_at, s.id
        ) pick
        WHERE l.id = pick.line_id AND pick.code IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_column("purchase_order_lines", "vendor_code")
