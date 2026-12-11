"""stock_moves.valuation_amount — each movement's share of the valuation account

Revision ID: i9k1m3h5j7f8
Revises: h8j0l2g4i6e7
Create Date: 2026-09-27

A stock journal entry sums every product on a transfer into one line per
account, so the Stock Valuation balance could only ever be read for the whole
company. Recording, on the move, the signed amount it posted to that account
lets the valuation report filter its ledger side by category and still compare
like with like.

Backfilled from the ledger itself, and only where that is exact. When every
move on a past entry belongs to one category, that entry's Stock Valuation
line IS the category's share — it is spread over the moves by quantity, so the
category's total is exactly what the ledger holds (the per-move split is only
proportional, and nothing reads it per move). An entry whose moves span several
categories cannot be split without guessing the cost each was posted at —
deliveries post the cost current at the time, which is not stored — so those
moves stay null and the report counts them rather than inventing a figure.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "i9k1m3h5j7f8"
down_revision: str | Sequence[str] | None = "h8j0l2g4i6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_BACKFILL = """
WITH move_qty AS (
    SELECT m.id,
           m.account_move_id,
           t.categ_id,
           COALESCE(
               (SELECT SUM(l.qty_done) FROM stock_move_lines l WHERE l.move_id = m.id),
               0
           ) AS qty
    FROM stock_moves m
    JOIN product_variants v ON v.id = m.product_id
    JOIN product_templates t ON t.id = v.product_tmpl_id
    WHERE m.account_move_id IS NOT NULL
      AND m.valuation_amount IS NULL
),
entry AS (
    SELECT account_move_id,
           COUNT(DISTINCT categ_id) AS categories,
           MIN(categ_id::text) AS categ_id,
           SUM(qty) AS total_qty
    FROM move_qty
    GROUP BY account_move_id
),
share AS (
    SELECT e.account_move_id, SUM(al.debit - al.credit) AS amount
    FROM entry e
    JOIN product_categories c ON c.id::text = e.categ_id
    JOIN account_move_lines al
      ON al.move_id = e.account_move_id
     AND al.account_id = c.stock_valuation_account_id
    WHERE e.categories = 1
    GROUP BY e.account_move_id
)
UPDATE stock_moves m
SET valuation_amount = s.amount * mq.qty / e.total_qty
FROM move_qty mq
JOIN entry e ON e.account_move_id = mq.account_move_id
JOIN share s ON s.account_move_id = mq.account_move_id
WHERE m.id = mq.id
  AND e.categories = 1
  AND e.total_qty > 0
"""


def upgrade() -> None:
    op.add_column(
        "stock_moves",
        sa.Column("valuation_amount", sa.Numeric(18, 6), nullable=True),
    )
    op.execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column("stock_moves", "valuation_amount")
