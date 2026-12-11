"""Stock first for item requests, and receipts that keep their purchase order

Two alignments asked for together (Nii, 2026-10-19).

Supply Ordering: an item request is issued from Inventory when the stock is
there and bought only for what is not (supply_ordering/stock_link.py). The
request gains its issue (a link to the Inventory delivery that holds its
stock), how much of it comes off the shelf, a flag for when the warehouse
cancelled that issue, and the Ready to Issue state.

Inventory: a part delivery's backorder now carries the purchase order and its
lines (pickings._create_backorder), so the order counts what the backorder
brings and lists it. The partial unique index allowed one non-cancelled
picking per order, which a done receipt and its open backorder break; it now
allows one *open* picking per order. Backorders made before this are linked
here where it is unambiguous: the picking by following `backorder_id` back to
a receipt raised from an order, each move by the one line-carrying move of the
same product on its parent.

Revision ID: c4d5e6f7a8b9
Revises: m3p5r7l9n1j2
Create Date: 2026-10-19 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4d5e6f7a8b9"
down_revision: str | Sequence[str] | None = "m3p5r7l9n1j2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── Supply Ordering: stock first ──────────────────────────────────────────
    # Added, never used in this transaction (PostgreSQL refuses that).
    op.execute(
        "ALTER TYPE so_item_request_state_enum ADD VALUE IF NOT EXISTS "
        "'to_issue' AFTER 'ordered'"
    )
    op.add_column(
        "so_item_requests",
        sa.Column("issue_picking_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_so_item_requests_issue_picking",
        "so_item_requests",
        "stock_pickings",
        ["issue_picking_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "uq_so_item_requests_issue_picking",
        "so_item_requests",
        ["issue_picking_id"],
        unique=True,
    )
    op.add_column(
        "so_item_requests",
        sa.Column(
            "qty_from_stock",
            sa.Numeric(20, 6),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "so_item_requests",
        sa.Column(
            "skip_stock",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_check_constraint(
        "ck_so_item_requests_qty_from_stock",
        "so_item_requests",
        "qty_from_stock >= 0 AND qty_from_stock <= quantity",
    )

    # ── Inventory: backorders keep the purchase order ─────────────────────────
    op.drop_index("uq_stock_pickings_one_live_per_po", table_name="stock_pickings")

    # Every backorder descended from a receipt raised from an order. An open
    # one is linked only when no other open picking already carries the order,
    # so the index below cannot be broken by the backfill.
    op.execute(
        """
        WITH RECURSIVE chain AS (
            SELECT id, purchase_order_id AS po
              FROM stock_pickings
             WHERE purchase_order_id IS NOT NULL
            UNION ALL
            SELECT p.id, c.po
              FROM stock_pickings p
              JOIN chain c ON p.backorder_id = c.id
             WHERE p.purchase_order_id IS NULL
        )
        UPDATE stock_pickings sp
           SET purchase_order_id = chain.po
          FROM chain
         WHERE sp.id = chain.id
           AND sp.purchase_order_id IS NULL
           AND (
                sp.state::text IN ('done', 'cancel')
                OR NOT EXISTS (
                    SELECT 1 FROM stock_pickings o
                     WHERE o.purchase_order_id = chain.po
                       AND o.state::text NOT IN ('done', 'cancel')
                       AND o.id <> sp.id
                )
           )
        """
    )

    # Each backorder move takes its parent's PO line when the parent picking
    # has exactly one line-carrying move of that product and the backorder one
    # move of it. Repeated so a backorder of a backorder is reached too.
    bind = op.get_bind()
    for _ in range(20):
        result = bind.execute(
            sa.text(
                """
                UPDATE stock_moves m
                   SET purchase_order_line_id = pm.purchase_order_line_id
                  FROM stock_pickings bp, stock_moves pm
                 WHERE m.picking_id = bp.id
                   AND bp.backorder_id IS NOT NULL
                   AND bp.purchase_order_id IS NOT NULL
                   AND m.purchase_order_line_id IS NULL
                   AND pm.picking_id = bp.backorder_id
                   AND pm.product_id = m.product_id
                   AND pm.purchase_order_line_id IS NOT NULL
                   AND (
                        SELECT count(*) FROM stock_moves x
                         WHERE x.picking_id = bp.backorder_id
                           AND x.product_id = m.product_id
                           AND x.purchase_order_line_id IS NOT NULL
                   ) = 1
                   AND (
                        SELECT count(*) FROM stock_moves y
                         WHERE y.picking_id = m.picking_id
                           AND y.product_id = m.product_id
                   ) = 1
                """
            )
        )
        if not result.rowcount:
            break

    op.create_index(
        "uq_stock_pickings_one_open_per_po",
        "stock_pickings",
        ["purchase_order_id"],
        unique=True,
        postgresql_where=sa.text(
            "purchase_order_id IS NOT NULL AND state NOT IN ('done', 'cancel')"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_stock_pickings_one_open_per_po", table_name="stock_pickings")
    # The old index allows one non-cancelled picking per order: backorders let
    # go of it again, as they had before.
    op.execute(
        "UPDATE stock_pickings SET purchase_order_id = NULL "
        "WHERE backorder_id IS NOT NULL"
    )
    op.create_index(
        "uq_stock_pickings_one_live_per_po",
        "stock_pickings",
        ["purchase_order_id"],
        unique=True,
        postgresql_where=sa.text("purchase_order_id IS NOT NULL AND state <> 'cancel'"),
    )

    op.drop_constraint(
        "ck_so_item_requests_qty_from_stock", "so_item_requests", type_="check"
    )
    op.drop_column("so_item_requests", "skip_stock")
    op.drop_column("so_item_requests", "qty_from_stock")
    op.drop_index("uq_so_item_requests_issue_picking", table_name="so_item_requests")
    op.drop_constraint(
        "fk_so_item_requests_issue_picking", "so_item_requests", type_="foreignkey"
    )
    op.drop_column("so_item_requests", "issue_picking_id")
    # PostgreSQL cannot drop an enum value; a request left Ready to Issue reads
    # as approved, which is where it stood before stock first.
    op.execute(
        "UPDATE so_item_requests SET state = 'approved' WHERE state::text = 'to_issue'"
    )
