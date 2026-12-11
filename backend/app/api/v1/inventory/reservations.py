"""Reserving stock against an open delivery (NAP-189 / S11).

Available always equalled on hand, so the same stock could be promised twice
and nothing noticed until the second delivery failed at validate — by which
point someone had been told they would get it.

The engine deliberately had no reservation step, and the reasoning was written
down (``pickings.py``, D-3): moves go straight to done and the on-hand guard
refuses to overdraw, *"which is the same protection without the held-quantity
bookkeeping"*. That was right for a receipts-only cut. It stops being right the
moment two people prepare deliveries at once: both drafts look fine, both pass
the guard when written, and whoever validates second is refused stock the first
had already spoken for.

**Held by a delivery, not by a sales order.** Sales → Inventory is deferred
(NAP-168). This is Odoo's model too and stands on its own: a confirmed delivery
stops a second one taking the same stock. When sales orders eventually create
deliveries they inherit it with no change.

**Confirm is what reserves.** ``PickingState.confirmed`` has existed since the
state machine was written and nothing could reach it — the same dead state
``cancel`` was before NAP-183. This is what sets it.

    draft  --confirm-->  confirmed  --validate-->  done
                             |
                             +---- cancel / delete ----> released

**Partial is a real answer.** If six of the ten are here, six are held and the
shortfall is reported. Refusing the whole delivery because one line is short
would be worse than the honest partial, and the operator can chase the rest.

**One writer.** Every change to ``reserved_quantity`` goes through
``services.update_reserved_quantity``, under the same row lock that protects
``quantity``. Nothing here touches a quant directly.
"""

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import (
    PickingState,
    PickingTypeCode,
    StockLocation,
    StockMove,
    StockMoveLine,
    StockPicking,
)

_ZERO = Decimal("0")


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


def reserves_stock(picking: StockPicking) -> bool:
    """Does this document hold stock while it is open?

    Deliveries only, in this cut. An internal transfer also draws on a real
    shelf, but the contention that matters is promising the same goods to two
    customers — and a two-step transfer already parks its stock somewhere
    visible while it travels (NAP-188), which is a different answer to the same
    worry.
    """
    return picking.picking_type_code == PickingTypeCode.outgoing


# ── Holding and letting go ────────────────────────────────────────────────────


def release_lines(db: Session, lines) -> Decimal:
    """Give back exactly what these lines are holding.

    Driven by each line's own stored ``reserved_qty``, never by recomputing what
    it "should" hold. That stored number is the only record of what was actually
    taken from the quant; anything recomputed would be a guess against a shelf
    that has since moved.

    This is why the figure lives on the line. Release it against ``qty_done``
    instead and editing a line from 10 to 4 gives back 4 and strands 6 on the
    quant, held by nobody, for good.
    """
    from .services import update_reserved_quantity

    freed = _ZERO
    for line in lines:
        held = line.reserved_qty or _ZERO
        if held <= 0:
            continue
        source = db.query(StockLocation).filter_by(id=line.location_id).one()
        update_reserved_quantity(db, line.product, source, -held, lot_id=line.lot_id)
        line.reserved_qty = _ZERO
        freed += held

    db.flush()
    return freed


def release_picking(db: Session, picking: StockPicking) -> Decimal:
    """Give back everything this document is holding."""
    return release_lines(
        db, [line for move in picking.moves for line in move.move_lines]
    )


def reserve_picking(db: Session, picking: StockPicking) -> list[dict]:
    """Hold what is available for every line, and report what is short.

    Released first, so re-running it is idempotent rather than cumulative —
    "check availability" on a delivery already holding six must end up holding
    ten, not sixteen.

    Returns one entry per line that could not be filled: the caller turns those
    into the shortfall the screen shows.
    """
    from api.v1.products.services import _variant_display_name, is_inventory_tracked

    from .services import update_reserved_quantity

    release_picking(db, picking)

    shortfalls: list[dict] = []
    for move in picking.moves:
        if move.state == PickingState.cancel:
            continue
        if not is_inventory_tracked(move.product.template):
            continue

        # What was asked for, captured BEFORE any batch assignment.
        #
        # Assignment can shrink a line to what a batch actually covers, and that
        # is the right behaviour — you ship what is there and backorder the
        # rest, the way a short receipt works. But it means the line's own
        # figure is no longer the question that was asked, so a shortage
        # measured against it comes out at zero every time and the delivery
        # quietly ships 50 of the 80 someone ordered (NAP-194).
        asked: dict[UUID, Decimal] = {}
        for line in move.move_lines:
            qty = line.qty_done or _ZERO
            if qty > 0:
                asked[line.location_id] = asked.get(line.location_id, _ZERO) + qty
        if not asked:
            continue

        # Batches next, so the loop below always has a lot to reserve against
        # where one is needed. Per move rather than per line, because filling
        # one line can split it into several.
        _assign_lots(db, move)

        held: dict[UUID, Decimal] = {}
        for line in list(move.move_lines):
            wanted = line.qty_done or _ZERO
            if wanted <= 0:
                continue
            source = db.query(StockLocation).filter_by(id=line.location_id).one()
            got = update_reserved_quantity(
                db, line.product, source, wanted, lot_id=line.lot_id
            )
            line.reserved_qty = got
            held[line.location_id] = held.get(line.location_id, _ZERO) + got

        # One entry per shelf, not per line: splitting across batches must not
        # turn a single shortage into a list of them — "short 20" and "short 15"
        # for the same product on the same shelf reads as two problems and adds
        # up to neither figure the operator cares about.
        for location_id, wanted in asked.items():
            got = held.get(location_id, _ZERO)
            if got >= wanted:
                continue
            source = db.query(StockLocation).filter_by(id=location_id).one()
            shortfalls.append(
                {
                    "product_id": move.product_id,
                    "product_name": _variant_display_name(
                        move.product.template, move.product
                    ),
                    "wanted": wanted,
                    "reserved": got,
                    "short_by": wanted - got,
                    "location_name": source.complete_name,
                }
            )

    db.flush()
    return shortfalls


def assign_lots_for(db: Session, picking: StockPicking) -> None:
    """Choose batches for every line on this document that has none.

    Reservation calls this on a delivery, but the question it answers is not
    about reserving — it is "which batch leaves the shelf", and an internal
    transfer takes stock off a real shelf too. Only deliveries reserve, so for a
    while only deliveries got batches picked: an internal transfer of a
    lot-tracked product reached the lot check with nothing assigned and could
    never be sent without setting each batch by hand.

    Idempotent and safe to call more than once — a line that already names a
    batch is left alone, so calling it before Send and again before Validate
    settles rather than reshuffling.
    """
    for move in picking.moves:
        if move.state == PickingState.cancel:
            continue
        _assign_lots(db, move)


def _assign_lots(db: Session, move) -> None:
    """Fill in the batches nobody named, and split the line where one will not do.

    A lot-tracked product keeps its stock under a batch, so a line asking for
    ``lot_id = NULL`` matches no quant and holds nothing — always, not
    sometimes. Before this it reported itself fully short while the goods sat on
    the shelf, and told the operator to wait for stock that was already there.

    Odoo answers this with a removal strategy applied at reservation, and so do
    we: ``removal.plan_lots`` picks by earliest expiry, and a line that needs two
    batches becomes two lines. Untouched when the operator named a batch
    themselves — an explicit choice outranks the strategy, which is the whole
    reason the field stays editable.
    """
    from .lots import is_serial, needs_lot
    from .removal import plan_lots

    variant = move.product
    if not needs_lot(variant) or is_serial(variant):
        return

    for line in list(move.move_lines):
        if line.lot_id is not None:
            continue
        wanted = line.qty_done or _ZERO
        if wanted <= 0:
            continue

        source = db.query(StockLocation).filter_by(id=line.location_id).one()
        plan = plan_lots(db, variant, source, wanted)
        if not plan:
            # Genuinely nothing free under any batch. Leave the line as it is
            # and let the reservation pass report it short, which is now true.
            continue

        # The first batch rides on the existing line, so a line that needs only
        # one batch keeps its identity — its id is what the screen is editing
        # and what any open form is holding.
        #
        # Any part the batches cannot cover stays on that first line rather than
        # being trimmed away. Shortening it here would throw away what the
        # customer asked for: the delivery would look satisfied at 30 of 60, and
        # "press Check availability once more stock arrives" could never top it
        # back up, because nothing would remember 60 was wanted. Validate is
        # where a line is cut down to what it holds, and only then.
        first_lot, first_qty = plan[0]
        planned = sum(qty for _lot, qty in plan)
        line.lot_id = first_lot
        line.qty_done = first_qty + (wanted - planned)

        for lot_id, qty in plan[1:]:
            db.add(
                StockMoveLine(
                    company_id=line.company_id,
                    move_id=move.id,
                    picking_id=line.picking_id,
                    product_id=line.product_id,
                    qty_done=qty,
                    lot_id=lot_id,
                    location_id=line.location_id,
                    location_dest_id=line.location_dest_id,
                )
            )

    db.flush()
    db.refresh(move)


def holders_of(db: Session, company_id: UUID, quant_id: UUID) -> list[dict]:
    """Which documents are holding this position, and how much each has.

    A quant's ``reserved_quantity`` is a total with no story attached: the shelf
    says 140 held and the operator has no way to ask by whom. That matters most
    exactly when it is confusing — deciding whether a promise can be broken,
    or reading a count that trimmed somebody's hold away.

    Driven by each line's stored ``reserved_qty``, the same figure the release
    path uses, so this reports what would actually be given back rather than
    what the document looks like it should be holding.

    Newest first, matching the order a recount trims them in: the last promise
    made is the first to give way, so the top of this list is what a shortfall
    would take from.
    """
    from api.v1.partners.models import Partner

    from .models import StockQuant

    quant = db.query(StockQuant).filter_by(id=quant_id, company_id=company_id).first()
    if quant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Quant not found."
        )

    rows = (
        db.query(StockMoveLine, StockPicking, Partner, StockMove)
        .join(StockPicking, StockPicking.id == StockMoveLine.picking_id)
        .outerjoin(Partner, Partner.id == StockPicking.partner_id)
        # The move carries what the stock is FOR (NAP-213). Outer, because a
        # line without a move is not a reason to drop the hold from this list.
        .outerjoin(StockMove, StockMove.id == StockMoveLine.move_id)
        .filter(
            StockMoveLine.company_id == company_id,
            StockMoveLine.product_id == quant.product_id,
            StockMoveLine.location_id == quant.location_id,
            StockMoveLine.reserved_qty > 0,
        )
        .filter(
            StockMoveLine.lot_id == quant.lot_id
            if quant.lot_id is not None
            else StockMoveLine.lot_id.is_(None)
        )
        .order_by(StockPicking.created_at.desc())
        .all()
    )

    # One entry per document, not per line: a delivery split across two batches
    # of the same lot is still one promise to one customer.
    merged: dict[UUID, dict] = {}
    for line, picking, partner, move in rows:
        entry = merged.setdefault(
            picking.id,
            {
                "picking_id": picking.id,
                "picking_name": picking.name,
                "picking_type_code": picking.picking_type_code,
                "state": picking.state,
                "partner_name": partner.name if partner else None,
                # What the hold is FOR, when it is not a customer (NAP-219).
                # A confirmed issue to a study IS a reservation for that study:
                # confirm is what reserves, validate is what consumes. Without
                # these, a shelf reading "140 held" named the document and not
                # the reason, which is the question people actually ask.
                "study_id": move.study_id if move is not None else None,
                "study_label": _study_label(move),
                "room_id": move.room_id if move is not None else None,
                "room_label": (
                    move.room.name if move is not None and move.room else None
                ),
                "quantity": _ZERO,
            },
        )
        entry["quantity"] += line.reserved_qty or _ZERO
    return list(merged.values())


def _study_label(move) -> str | None:
    """The number when a study has one, its title otherwise.

    A study has no number until it is won, and stock can be held for one
    before that — showing a blank where the reason belongs would make the row
    unreadable. Same rule as the transfer documents use.
    """
    study = getattr(move, "study", None) if move is not None else None
    if study is None:
        return None
    return study.study_number or study.title


def trim_reservations_to(db: Session, quant, ceiling: Decimal) -> Decimal:
    """Shrink the holds on one position until they fit under ``ceiling``.

    Called when a shelf is recounted below what has been promised off it: 40 on
    hand with 10 held, recounted to 5. The count is the truth — the goods are
    not there whether or not someone was promised them — so refusing the count
    would be wrong, and letting it through untouched would trip the database's
    ``reserved <= quantity`` check and hand the operator an opaque 500.

    **Newest promise gives way first.** Someone has to lose the stock; the last
    person to be told they could have it is the fair choice, and it is the only
    ordering that does not silently reshuffle older commitments.

    The lines are trimmed as well as the quant, because a line's own figure is
    the only record of what it took — leaving them out of step would strand the
    difference the next time one of them is released.
    """
    held = quant.reserved_quantity or _ZERO
    if held <= ceiling:
        return _ZERO

    excess = held - ceiling
    lines = (
        db.query(StockMoveLine)
        .join(StockPicking, StockPicking.id == StockMoveLine.picking_id)
        .filter(
            StockMoveLine.product_id == quant.product_id,
            StockMoveLine.location_id == quant.location_id,
            StockMoveLine.reserved_qty > 0,
            StockPicking.state == PickingState.confirmed,
        )
        .filter(
            StockMoveLine.lot_id == quant.lot_id
            if quant.lot_id is not None
            else StockMoveLine.lot_id.is_(None)
        )
        .order_by(StockMoveLine.created_at.desc())
        .all()
    )

    for line in lines:
        if excess <= 0:
            break
        give = min(excess, line.reserved_qty or _ZERO)
        line.reserved_qty = (line.reserved_qty or _ZERO) - give
        excess -= give

    quant.reserved_quantity = ceiling
    db.flush()
    return held - ceiling


# ── The actions ───────────────────────────────────────────────────────────────


def _get_open_delivery(db: Session, company_id: UUID, picking_id: UUID) -> StockPicking:
    from .pickings import _get_picking

    picking = _get_picking(
        db, company_id, picking_id, PickingTypeCode.outgoing, lock=True
    )
    if picking.state == PickingState.done:
        _conflict("This delivery has already been validated.")
    if picking.state == PickingState.cancel:
        _conflict("This delivery was cancelled.")
    return picking


def confirm_picking(
    db: Session, company_id: UUID, picking_id: UUID
) -> tuple[StockPicking, list[dict]]:
    """Hold the stock and mark the delivery confirmed.

    The state is still derived, not typed: the moves go to ``confirmed`` and
    ``recompute_picking_state`` reads them. That keeps the one rule the board
    depends on.
    """
    from .pickings import recompute_picking_state

    picking = _get_open_delivery(db, company_id, picking_id)
    if not picking.moves:
        _invalid("Add at least one product before confirming this delivery.")

    shortfalls = reserve_picking(db, picking)

    for move in picking.moves:
        if move.state == PickingState.draft:
            move.state = PickingState.confirmed

    recompute_picking_state(picking)
    safe_commit(db)
    db.refresh(picking)
    return picking, shortfalls


def check_availability(
    db: Session, company_id: UUID, picking_id: UUID
) -> tuple[StockPicking, list[dict]]:
    """Try again for whatever could not be held when it was confirmed.

    The same reservation pass, which is why it is safe to press repeatedly:
    it releases first, so it converges on "everything currently available"
    rather than accumulating.
    """
    picking = _get_open_delivery(db, company_id, picking_id)
    if picking.state == PickingState.draft:
        _conflict("Confirm the delivery first — nothing is being held yet.")

    shortfalls = reserve_picking(db, picking)
    safe_commit(db)
    db.refresh(picking)
    return picking, shortfalls


def unreserve_picking(db: Session, company_id: UUID, picking_id: UUID) -> StockPicking:
    """Let the stock go without cancelling the document.

    For when something more urgent needs the goods and this delivery can wait.
    The delivery drops back to draft, because a confirmed delivery holding
    nothing would claim a promise it is not keeping.
    """
    from .pickings import recompute_picking_state

    picking = _get_open_delivery(db, company_id, picking_id)
    if picking.state != PickingState.confirmed:
        _conflict("This delivery is not holding any stock.")

    release_picking(db, picking)
    for move in picking.moves:
        if move.state == PickingState.confirmed:
            move.state = PickingState.draft

    recompute_picking_state(picking)
    safe_commit(db)
    db.refresh(picking)
    return picking
