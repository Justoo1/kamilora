"""Which batch goes out, when nobody said (NAP-194).

A lot-tracked product's stock always sits under a batch: validate refuses a
receipt line without one, so every quant for such a product carries a lot. That
makes a reservation for ``lot_id = NULL`` unsatisfiable by construction — it
matches no quant, holds nothing, and the delivery reports itself fully short
while the goods sit on the shelf in plain view.

The screen made that worse by reading the result as a stock problem: *"held 0 of
60, short 60 at WH/Stock — press Check availability once more stock arrives."*
More stock arriving never helped, because the line was never going to match
anything.

So the fix is not a better message. It is to answer the question the operator
did not want to be asked. Odoo calls this a **removal strategy** and applies it
at reservation: the system picks the batches, and the operator only intervenes
when they want a particular one.

**FEFO — first expiry, first out.** Perishable stock is the reason batches exist
here, so the batch closest to expiring leaves first. Undated batches sort last:
a batch with no expiry is not urgent, and putting it first would strand the ones
that are. Ties break on the batch name so two identical shelves behave the same
way twice.

**Splitting is expected, not exceptional.** Sixty units across a batch of forty
and a batch of thirty is an ordinary Tuesday. One line becomes two, each naming
its own batch, which is the same shape the operator would have built by hand and
the shape validate already understands (NAP-186).

**Nothing here writes a quant.** It reads what is free and hands back a plan;
the caller reserves through ``services.update_reserved_quantity`` exactly as it
did before. Keeping the single-writer rule intact matters more than saving the
extra pass.

Serial-tracked products are deliberately excluded. A serial is one physical
item, so "pick some" is not a meaningful instruction — the operator scans the
units they are actually shipping.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import case
from sqlalchemy.orm import Session

from .models import StockLot, StockQuant

_ZERO = Decimal("0")


def _descendant_ids(db: Session, location) -> list[UUID]:
    """The location and everything beneath it.

    A delivery picks from a shelf, and stock parked in a bay under that shelf is
    just as pickable — the same roll-up a reorder rule uses, and reusing
    ``reorder._descendants`` keeps the two from drifting apart. It walks the real
    parent links rather than matching on the stored path, because location names
    are free text and ``_`` is a LIKE wildcard.
    """
    from .reorder import _descendants

    return sorted(_descendants(db, location.company_id).get(location.id, {location.id}))


def available_lots(db: Session, variant, location) -> list[tuple[UUID, Decimal]]:
    """``(lot_id, free_quantity)`` under this location, in FEFO order.

    Free means on hand less what is already promised, so a batch another
    delivery is holding is not offered twice. Positions with nothing free are
    dropped rather than returned as zero — a caller iterating this should never
    have to check.
    """
    rows = (
        db.query(
            StockQuant.lot_id,
            StockQuant.quantity,
            StockQuant.reserved_quantity,
            StockLot.expiration_date,
            StockLot.name,
        )
        .join(StockLot, StockLot.id == StockQuant.lot_id)
        .filter(
            StockQuant.product_id == variant.id,
            StockQuant.location_id.in_(_descendant_ids(db, location)),
            StockQuant.lot_id.isnot(None),
        )
        # Undated last: `case` rather than NULLS LAST so the ordering is the
        # same on any backend, and so the intent is visible in the query.
        .order_by(
            case((StockLot.expiration_date.is_(None), 1), else_=0),
            StockLot.expiration_date,
            StockLot.name,
        )
        .all()
    )

    out: list[tuple[UUID, Decimal]] = []
    for lot_id, quantity, reserved, _expiry, _name in rows:
        free = (quantity or _ZERO) - (reserved or _ZERO)
        if free > 0:
            out.append((lot_id, free))
    return out


def plan_lots(
    db: Session, variant, location, wanted: Decimal
) -> list[tuple[UUID, Decimal]]:
    """How to fill ``wanted`` from the batches on hand, FEFO first.

    Returns ``(lot_id, quantity)`` pairs that sum to ``wanted``, or to as much as
    is available when there is not enough. An empty list means no batch has
    anything free — which is the genuine out-of-stock case, and now the only one
    the caller has to report as short.
    """
    wanted = Decimal(str(wanted))
    if wanted <= 0:
        return []

    plan: list[tuple[UUID, Decimal]] = []
    left = wanted
    for lot_id, free in available_lots(db, variant, location):
        if left <= 0:
            break
        take = min(free, left)
        plan.append((lot_id, take))
        left -= take
    return plan
