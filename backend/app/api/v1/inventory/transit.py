"""Goods in transit — send, receive, and undo either (NAP-188 / S10).

An internal transfer used to complete in one action, so stock teleported. This
splits the journey in two, with the goods sitting in a real, owned, visible
place in between.

    Send      source shelf  ->  In transit
    Receive   In transit    ->  destination shelf

**Two moves per product, created up front.** A two-step transfer holds a `send`
move and a `receive` move for each line, each carrying the full demand. That is
not the demand counted twice — it is two separate facts: this much must leave A,
and this much must arrive at B. Each leg then validates independently through
the ordinary machinery, so the on-hand guard, the movement records and the
acting user all apply to both without a single new rule.

**Undo is additive, never destructive.** `undo_send` and `undo_receive` are
their own movements. Nothing is rewritten and nothing is deleted, so Product
Moves reads "sent, un-sent, sent again" rather than quietly pretending the first
attempt never happened. An undo that erases evidence is how stock records stop
being trustworthy.

**Which follows from that:** "has this been sent?" is a NET figure computed from
the moves — sent minus un-sent — and never a stored flag. There is no
`is_sent` column and there must not be one, for exactly the reason the rest of
this module derives state instead of storing it.

**Nothing here posts to the ledger.** Both legs keep both ends inside the
company, so total value never changes. That is the same rule a one-step internal
transfer already follows, and `_ours_count() == 2` is what enforces it.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import (
    LocationUsage,
    PickingState,
    PickingTypeCode,
    StockLocation,
    StockMove,
    StockMoveLine,
    StockPicking,
    TransitLeg,
)

_ZERO = Decimal("0")

# What each leg reverses.
_REVERSAL_OF = {
    TransitLeg.send: TransitLeg.undo_send,
    TransitLeg.receive: TransitLeg.undo_receive,
}


def _not_found(label: str = "Transfer"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── The transit location ──────────────────────────────────────────────────────


def transit_location(db: Session) -> StockLocation:
    """The shared place goods sit while they are on the van.

    Shared across tenants like Vendors and Customers, and seeded the same way.
    It is the one virtual location holding stock the company still owns, which
    is why valuation counts it and the reorder roll-up does not.
    """
    location = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.transit,
        )
        .first()
    )
    if location is None:
        _invalid(
            "No in-transit location exists yet. Restart the application to seed it."
        )
    return location


# ── Net figures, derived from the moves ───────────────────────────────────────


def _leg_total(picking: StockPicking, leg: TransitLeg) -> Decimal:
    """How much has actually moved on one leg, across every product."""
    return sum(
        (
            move.quantity_done
            for move in picking.moves
            if move.transit_leg == leg and move.state == PickingState.done
        ),
        _ZERO,
    )


def net_sent(picking: StockPicking) -> Decimal:
    return _leg_total(picking, TransitLeg.send) - _leg_total(
        picking, TransitLeg.undo_send
    )


def net_received(picking: StockPicking) -> Decimal:
    return _leg_total(picking, TransitLeg.receive) - _leg_total(
        picking, TransitLeg.undo_receive
    )


def is_two_step(picking: StockPicking) -> bool:
    """A transfer is two-step if its moves say so, not if its type does.

    Deliberately read off the moves rather than
    ``picking.picking_type.two_step``: flipping the flag on an operation type
    must not retroactively change how a transfer already in flight behaves.
    """
    return any(move.transit_leg is not None for move in picking.moves)


def derive_two_step_state(picking: StockPicking) -> PickingState:
    """draft -> in_transit -> done, from the net figures.

    Only ever called for a two-step transfer; everything else keeps the
    ordinary derivation in ``recompute_picking_state``.
    """
    live = [m for m in picking.moves if m.state != PickingState.cancel]
    if not live:
        return PickingState.cancel

    # Demand is per PRODUCT, not summed across receive legs. Undoing a receipt
    # leaves a fresh draft leg beside the original done one, and both carry the
    # same demand — summing them would double the target and the transfer could
    # never reach done again.
    per_product: dict = {}
    for move in live:
        if move.transit_leg != TransitLeg.receive:
            continue
        qty = move.product_uom_qty or _ZERO
        per_product[move.product_id] = max(per_product.get(move.product_id, _ZERO), qty)
    demand = sum(per_product.values(), _ZERO)
    received = net_received(picking)

    if demand > 0 and received >= demand:
        return PickingState.done
    if net_sent(picking) > 0:
        return PickingState.in_transit
    return PickingState.draft


# ── Building the two legs ─────────────────────────────────────────────────────


def split_into_legs(db: Session, picking: StockPicking) -> None:
    """Turn each ordinary move on a fresh two-step transfer into two legs.

    Called once, when the transfer is created. Each product ends with a `send`
    move (source -> transit) and a `receive` move (transit -> destination),
    both carrying the full demand and each with its own pre-filled line.

    The original single move is replaced rather than kept alongside, or its
    quantity would be counted a third time.
    """
    from .lots import is_serial

    transit = transit_location(db)

    for move in list(picking.moves):
        if move.transit_leg is not None:
            continue

        source_id = move.location_id
        dest_id = move.location_dest_id
        lot_ids = [line.lot_id for line in move.move_lines] or [None]
        prefill = Decimal("1") if is_serial(move.product) else move.product_uom_qty

        for leg, src, dst in (
            (TransitLeg.send, source_id, transit.id),
            (TransitLeg.receive, transit.id, dest_id),
        ):
            leg_move = StockMove(
                company_id=picking.company_id,
                picking_id=picking.id,
                product_id=move.product_id,
                product_uom_qty=move.product_uom_qty,
                unit_cost=move.unit_cost,
                transit_leg=leg,
                location_id=src,
                location_dest_id=dst,
                state=PickingState.draft,
            )
            db.add(leg_move)
            db.flush()
            for lot_id in lot_ids:
                db.add(
                    StockMoveLine(
                        company_id=picking.company_id,
                        move_id=leg_move.id,
                        picking_id=picking.id,
                        product_id=move.product_id,
                        qty_done=prefill,
                        lot_id=lot_id,
                        location_id=src,
                        location_dest_id=dst,
                    )
                )

        db.delete(move)

    db.flush()


# ── Moving a leg ──────────────────────────────────────────────────────────────


def _apply_leg(
    db: Session,
    picking: StockPicking,
    leg: TransitLeg,
    *,
    acting_user_id: UUID | None,
) -> Decimal:
    """Validate one leg: move its stock, mark it done, stamp who did it."""
    from .lots import assert_lines_valid
    from .services import update_available_quantity

    moves = [
        m
        for m in picking.moves
        if m.transit_leg == leg and m.state == PickingState.draft
    ]
    if not moves:
        _conflict("There is nothing left to move on this leg.")

    total = sum((m.quantity_done for m in moves), _ZERO)
    if total <= 0:
        _invalid("Enter the quantities that actually moved, then try again.")

    # The outbound leg takes stock off a real shelf, so it needs batches chosen
    # the same way a delivery does — and an internal transfer never reserves, so
    # nothing else would have done it (NAP-205).
    if leg == TransitLeg.send:
        from .reservations import assign_lots_for

        assign_lots_for(db, picking)
        moves = [
            m
            for m in picking.moves
            if m.transit_leg == leg and m.state == PickingState.draft
        ]

    assert_lines_valid(db, moves)
    _assert_enough_on_hand(db, moves)

    for move in moves:
        for line in move.move_lines:
            qty = line.qty_done or _ZERO
            if qty <= 0:
                continue
            source = db.query(StockLocation).filter_by(id=line.location_id).one()
            target = db.query(StockLocation).filter_by(id=line.location_dest_id).one()
            update_available_quantity(
                db, line.product, source, -qty, lot_id=line.lot_id
            )
            update_available_quantity(db, line.product, target, qty, lot_id=line.lot_id)
        move.state = PickingState.done
        move.user_id = acting_user_id

    if leg == TransitLeg.send:
        _mirror_sent_lots(db, picking, moves)

    db.flush()
    return total


def _mirror_sent_lots(db: Session, picking: StockPicking, sent) -> None:
    """Give the receive leg the batches the send leg has just moved.

    Two things were wrong without this. The receive leg's lines were built with
    no batch at all and nothing ever filled them, so receiving a tracked
    product failed the tracked-line check — "every line needs one" — with no
    field the operator could usefully type into, since the batch is not theirs
    to choose. And the obvious fix, picking by expiry out of transit the way
    the send leg picks out of stock, would be wrong: transit is ONE SHARED
    location, so a second transfer's goods sit on it at the same time and the
    earliest-expiry rule could hand this document the other one's batch.

    What went onto the van is what comes off it. Only empty lines are filled,
    so a batch someone typed is left alone, and a leg that already carries
    batches is not rebuilt underneath them.
    """
    from api.v1.products.services import is_inventory_tracked

    for move in sent:
        if not is_inventory_tracked(move.product.template):
            continue

        receiving = [
            m
            for m in picking.moves
            if m.transit_leg == TransitLeg.receive
            and m.state == PickingState.draft
            and m.product_id == move.product_id
        ]
        for target in receiving:
            if any(line.lot_id is not None for line in target.move_lines):
                continue

            # Where the goods were headed, kept: the destination is a per-line
            # put-away choice and re-deriving it from the header would quietly
            # undo it.
            first = target.move_lines[0] if target.move_lines else None
            src_id = first.location_id if first else target.location_id
            dest_id = first.location_dest_id if first else target.location_dest_id
            for line in list(target.move_lines):
                db.delete(line)
            db.expire(target, ["move_lines"])

            for line in move.move_lines:
                qty = line.qty_done or _ZERO
                if qty <= 0:
                    continue
                db.add(
                    StockMoveLine(
                        company_id=picking.company_id,
                        move_id=target.id,
                        picking_id=picking.id,
                        product_id=line.product_id,
                        qty_done=qty,
                        lot_id=line.lot_id,
                        location_id=src_id,
                        location_dest_id=dest_id,
                    )
                )
            db.flush()
            db.expire(target, ["move_lines"])


def _assert_enough_on_hand(db: Session, moves) -> None:
    """Nothing leaves a shelf that hasn't got it — including the transit shelf.

    A cut-down twin of ``pickings._assert_enough_on_hand``: both legs of a
    transit transfer have a real source, so the same protection applies to
    receiving out of transit as to sending out of stock.
    """
    from api.v1.products.services import is_inventory_tracked

    from .services import get_available_quantity

    wanted: dict[tuple, Decimal] = {}
    for move in moves:
        for line in move.move_lines:
            qty = line.qty_done or _ZERO
            if qty <= 0 or not is_inventory_tracked(line.product.template):
                continue
            key = (line.product_id, line.location_id, line.lot_id)
            wanted[key] = wanted.get(key, _ZERO) + qty

    for (product_id, location_id, lot_id), qty in wanted.items():
        line = next(
            line
            for move in moves
            for line in move.move_lines
            if line.product_id == product_id and line.location_id == location_id
        )
        available = get_available_quantity(
            db, line.product, line.location, lot_id=lot_id, for_update=True
        )
        if qty > available:
            _invalid(
                f"Only {available} on hand at {line.location.complete_name}, "
                f"but {qty} is being moved."
            )


def _record_reversal(
    db: Session,
    picking: StockPicking,
    leg: TransitLeg,
    *,
    acting_user_id: UUID | None,
) -> Decimal:
    """Undo a leg by moving the stock back and writing the movement down.

    A new move in the opposite direction, marked as the reversal it is. The
    original stays exactly as it was — the point is that the history shows both.
    """
    from .services import update_available_quantity

    done = [
        m
        for m in picking.moves
        if m.transit_leg == leg and m.state == PickingState.done
    ]
    if not done:
        _conflict("Nothing has been moved on that leg yet.")

    already_undone = _leg_total(picking, _REVERSAL_OF[leg])
    outstanding = sum((m.quantity_done for m in done), _ZERO) - already_undone
    if outstanding <= 0:
        _conflict("That has already been undone.")

    total = _ZERO
    remaining = outstanding

    # Newest first, and only up to what is still out.
    #
    # This used to reverse EVERY done move on the leg. Send once and that is
    # the same thing, which is why it survived: the bug only appears after a
    # round trip, when the leg holds two done moves and an undo tried to bring
    # back both of them. Four went out, eight came back — and the only thing
    # that stopped stock being invented was the on-hand guard failing with
    # "Only 0 on hand at In transit", which reads as a phantom problem with the
    # transit shelf rather than as this.
    for move in sorted(done, key=lambda m: m.created_at, reverse=True):
        if remaining <= 0:
            break

        # What this move can contribute, per line, without overshooting.
        takes: list[tuple] = []
        left = remaining
        for line in move.move_lines:
            qty = min(line.qty_done or _ZERO, left)
            if qty <= 0:
                continue
            takes.append((line, qty))
            left -= qty
        if not takes:
            continue
        moved_back = remaining - left
        remaining = left

        reversal = StockMove(
            company_id=picking.company_id,
            picking_id=picking.id,
            product_id=move.product_id,
            product_uom_qty=moved_back,
            unit_cost=move.unit_cost,
            transit_leg=_REVERSAL_OF[leg],
            # Backwards: what went source -> dest comes dest -> source.
            location_id=move.location_dest_id,
            location_dest_id=move.location_id,
            state=PickingState.done,
            user_id=acting_user_id,
        )
        db.add(reversal)
        db.flush()

        for line, qty in takes:
            db.add(
                StockMoveLine(
                    company_id=picking.company_id,
                    move_id=reversal.id,
                    picking_id=picking.id,
                    product_id=line.product_id,
                    qty_done=qty,
                    lot_id=line.lot_id,
                    location_id=line.location_dest_id,
                    location_dest_id=line.location_id,
                )
            )
            source = db.query(StockLocation).filter_by(id=line.location_dest_id).one()
            target = db.query(StockLocation).filter_by(id=line.location_id).one()
            update_available_quantity(
                db, line.product, source, -qty, lot_id=line.lot_id
            )
            update_available_quantity(db, line.product, target, qty, lot_id=line.lot_id)
            total += qty

        # `quantity_done` sums the move's line collection, and that collection
        # was loaded before these lines existed. Without the refresh the
        # reversal reads as zero and the net figure never moves.
        db.flush()
        db.refresh(reversal)

        # The original stays exactly as it was — done, with its user and its
        # lines. A FRESH draft leg is put in its place so the transfer can be
        # done again.
        #
        # Resetting the original instead would be the obvious shortcut and is
        # wrong twice over: the history would show a journey that happened as
        # though it never did, and the net figure would count the reversal
        # against a leg no longer marked done, driving it negative.
        clone = StockMove(
            company_id=picking.company_id,
            picking_id=picking.id,
            product_id=move.product_id,
            # The original demand when the whole move came back, and only what
            # came back when part of it did — the clone is the work left to do.
            product_uom_qty=(
                move.product_uom_qty
                if moved_back >= (move.quantity_done or _ZERO)
                else moved_back
            ),
            unit_cost=move.unit_cost,
            transit_leg=leg,
            location_id=move.location_id,
            location_dest_id=move.location_dest_id,
            state=PickingState.draft,
        )
        db.add(clone)
        db.flush()
        for line, qty in takes:
            db.add(
                StockMoveLine(
                    company_id=picking.company_id,
                    move_id=clone.id,
                    picking_id=picking.id,
                    product_id=line.product_id,
                    qty_done=qty,
                    lot_id=line.lot_id,
                    location_id=line.location_id,
                    location_dest_id=line.location_dest_id,
                )
            )

    db.flush()
    return total


# ── The four actions ──────────────────────────────────────────────────────────


def _get_two_step(db: Session, company_id: UUID, picking_id: UUID) -> StockPicking:
    picking = (
        db.query(StockPicking)
        .filter_by(
            id=picking_id,
            company_id=company_id,
            picking_type_code=PickingTypeCode.internal,
        )
        .with_for_update()
        .populate_existing()
        .first()
    )
    if picking is None:
        _not_found("Internal transfer")
    if picking.state == PickingState.cancel:
        _conflict("This transfer was cancelled.")
    if not is_two_step(picking):
        _conflict(
            "This transfer moves in one step. Use Validate rather than "
            "Send and Receive."
        )
    return picking


def _finish(db: Session, picking: StockPicking) -> StockPicking:
    # Same reason as the refresh in `_record_reversal`: the state is derived
    # from the moves, and this request has just added some.
    db.flush()
    db.refresh(picking)
    picking.state = derive_two_step_state(picking)
    picking.date_done = (
        datetime.now(UTC) if picking.state == PickingState.done else None
    )
    db.flush()
    safe_commit(db)
    db.refresh(picking)
    return picking


def send_transfer(
    db: Session, company_id: UUID, picking_id: UUID, *, acting_user_id=None
) -> StockPicking:
    """Leg one: the goods leave the shelf and go on the van."""
    picking = _get_two_step(db, company_id, picking_id)
    if net_sent(picking) > 0:
        _conflict("This transfer has already been sent.")

    _apply_leg(db, picking, TransitLeg.send, acting_user_id=acting_user_id)
    return _finish(db, picking)


def receive_transfer(
    db: Session, company_id: UUID, picking_id: UUID, *, acting_user_id=None
) -> StockPicking:
    """Leg two: the goods come off the van onto the destination shelf."""
    picking = _get_two_step(db, company_id, picking_id)
    if net_sent(picking) <= 0:
        _conflict("Nothing has been sent yet, so nothing can be received.")

    _apply_leg(db, picking, TransitLeg.receive, acting_user_id=acting_user_id)
    return _finish(db, picking)


def undo_send(
    db: Session, company_id: UUID, picking_id: UUID, *, acting_user_id=None
) -> StockPicking:
    """Put the goods back on the shelf they came from.

    Refused once anything has been received: at that point some of the stock is
    already at the far end, and pulling the rest back would leave the transfer
    describing a journey that did not happen. Receive the rest, or undo the
    receipt first.
    """
    picking = _get_two_step(db, company_id, picking_id)
    if net_received(picking) > 0:
        _conflict(
            "Some of this transfer has already been received, so the send "
            "cannot be undone. Undo the receipt first."
        )

    _record_reversal(db, picking, TransitLeg.send, acting_user_id=acting_user_id)
    return _finish(db, picking)


def undo_receive(
    db: Session, company_id: UUID, picking_id: UUID, *, acting_user_id=None
) -> StockPicking:
    """Put the goods back on the van.

    Works on a completed transfer, which is the point — "we booked it in and it
    was the wrong pallet" is the case this exists for, and it happens after the
    document has closed.

    Refused once a return has been raised against the transfer: the return says
    goods went back to a counterparty, and un-receiving underneath it would
    leave two documents describing the same stock in different places.
    """
    picking = _get_two_step(db, company_id, picking_id)
    if net_received(picking) <= 0:
        _conflict("Nothing has been received yet.")

    returns = (
        db.query(StockPicking)
        .filter(
            StockPicking.return_of_id == picking.id,
            StockPicking.state != PickingState.cancel,
        )
        .first()
    )
    if returns is not None:
        _conflict(
            f"Return {returns.name} was raised against this transfer, so the "
            "receipt cannot be undone. Cancel the return first."
        )

    _record_reversal(db, picking, TransitLeg.receive, acting_user_id=acting_user_id)
    return _finish(db, picking)
