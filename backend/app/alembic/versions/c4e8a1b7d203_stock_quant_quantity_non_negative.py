"""on-hand stock is never negative

Revision ID: c4e8a1b7d203
Revises: b2d4f6a8c1e3
Create Date: 2026-08-20 11:20:00.000000

NAP-178. Three call sites already refuse to take more off a shelf than is on it:
`_assert_enough_on_hand` for a transfer, `relocate_quant` for an ad-hoc move, and
now `update_available_quantity` itself, which checks while it holds the row under
lock. Those are where the useful errors come from — they name the shelf and the
shortfall.

This is the layer underneath. A CHECK makes "on-hand is never negative" a
property of the database rather than a convention that three call sites happen to
observe, so a future caller which forgets to guard cannot leave a negative row
behind.

`>= 0` and not `> 0`: a quant that reaches exactly zero is deleted rather than
kept, but it passes through zero on the way, and `update_available_quantity`
creates the row at zero before applying its delta.

Nothing legitimate trips it. Quants only ever exist at internal locations, and
every path that decrements one is guarded.

**Existing data.** Postgres validates a CHECK against every existing row as it is
added, so this fails outright if a negative quant is already present. That is
deliberate: a negative row means stock was overdrawn at some point, and deciding
what the real figure should be is a stocktake, not something a migration can
guess. The upgrade names the offending rows so they can be adjusted first, rather
than letting Postgres report a bare constraint violation.

This adds one constraint and nothing else — no autogenerate, because models and
migrations are known to have drifted in places and a generated revision here
would sweep that drift up with it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e8a1b7d203"
down_revision: str | Sequence[str] | None = "b2d4f6a8c1e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT_NAME = "ck_stock_quant_quantity_non_negative"


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    offenders = bind.execute(
        sa.text(
            "SELECT id, company_id, product_id, location_id, quantity "
            "FROM stock_quants WHERE quantity < 0 ORDER BY quantity"
        )
    ).fetchall()

    if offenders:
        listed = "\n".join(
            f"  quant {row.id} — product {row.product_id} at location "
            f"{row.location_id}: {row.quantity}"
            for row in offenders
        )
        raise RuntimeError(
            f"{len(offenders)} stock quant(s) hold a negative quantity, so the "
            "non-negative constraint cannot be added yet:\n"
            f"{listed}\n"
            "Correct each one with a stock adjustment (Inventory → Physical "
            "Inventory) so the counted figure matches what is actually on the "
            "shelf, then run this migration again. Do not zero them out here — "
            "the correction belongs in the movement history."
        )

    op.create_check_constraint(CONSTRAINT_NAME, "stock_quants", "quantity >= 0")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(CONSTRAINT_NAME, "stock_quants", type_="check")
