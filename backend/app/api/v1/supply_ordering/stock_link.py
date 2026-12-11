"""Stock first — an item request is issued from Inventory, and only what the
shelves cannot cover is bought.

Nii, 2026-10-19: "when a study director raises an order, its supposed to be an
order to get items from inventory … unless the item is not available in
inventory, that is where we get a purchase order for it". Odoo's addon bought
everything, so a request for gloves already on the shelf raised a purchase
order anyway, and the goods it brought sat in stock for good.

**The issue.** Approving a request for a product Inventory tracks opens its
issue: an ordinary Inventory delivery, from the default warehouse's stock to
the Consumption location, named after the request (Source Document "IR00012"),
carrying the request's study, for the whole quantity. It is confirmed at once,
which holds whatever is free. What it holds is `qty_from_stock`; the purchase
line, when one is needed, is for the rest only.

**Bought goods are held for the request they were bought for.** When the
receipt for that line lands, Inventory calls back (inventory/hooks.py) and the
issue is held again, taking the goods that just arrived. Left as free stock,
they would be offered to the next request for the same product while the
person who asked for them waited — and the shelf would read full while empty.

**The states.** Everything held → Ready to Issue; the warehouse validates the
issue when it hands the goods over → Delivered / Closed. Anything still to buy
follows the purchase states as before (Approved, On Purchase Order, Ordered).
Putting a request on an RFQ measures the shelf again first, so stock that
arrived after the approval is taken rather than bought.

**Not for** products Inventory does not track (a service or an untracked
consumable has no stock to take), nor requests raised from an animal order:
live animals come from the vendor and are received into Test Management, not
onto a shelf.

**What the warehouse may do with an issue,** and what the request then reads:
validate it in part with a backorder (the backorder is still this request's
issue — the chain is followed by `backorder_id`); validate in part and write
the rest off (the request closes short); cancel it (`skip_stock`: the shelf did
not hold what the figures said, so the request is bought from then on rather
than held against the same stock again).

Inventory's private helpers are called the way purchase's receipt is built
(purchase/services.py, create_receipt_from_po): the picking, the hold and the
request's own fields then land in one commit, which the public services —
each committing on its own — cannot give.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import ItemRequest, ItemRequestState

ZERO = Decimal("0")


def _qty(value) -> str:
    """3.000000 → "3"."""
    return f"{Decimal(str(value)).normalize():f}"


# ── Which requests take from stock ────────────────────────────────────────────


def is_stocked(req: ItemRequest) -> bool:
    """Does Inventory keep stock of this request's product at all?"""
    template = req.product.template if req.product is not None else None
    if template is None:
        return False
    from api.v1.products.services import is_inventory_tracked

    return bool(is_inventory_tracked(template))


def _from_animal_order(db: Session, req: ItemRequest) -> bool:
    from .models import AnimalOrder

    return (
        db.query(AnimalOrder.id).filter(AnimalOrder.item_request_id == req.id).first()
        is not None
    )


def eligible(db: Session, req: ItemRequest) -> bool:
    return not req.skip_stock and is_stocked(req) and not _from_animal_order(db, req)


# ── Reading the issue ─────────────────────────────────────────────────────────


def _chain(db: Session, first_id: UUID | None) -> list:
    """The issue and every backorder split off it, oldest first."""
    if first_id is None:
        return []
    from api.v1.inventory.models import StockPicking

    first = db.get(StockPicking, first_id)
    if first is None:
        return []
    chain = [first]
    frontier = [first.id]
    while frontier:
        children = (
            db.query(StockPicking)
            .filter(StockPicking.backorder_id.in_(frontier))
            .order_by(StockPicking.created_at)
            .all()
        )
        chain.extend(children)
        frontier = [c.id for c in children]
    return chain


def _is_open(picking) -> bool:
    from api.v1.inventory.models import PickingState

    return picking.state not in (PickingState.done, PickingState.cancel)


def _held(picking) -> Decimal:
    from api.v1.inventory.models import PickingState

    return sum(
        (
            Decimal(str(line.reserved_qty or 0))
            for move in picking.moves
            if move.state != PickingState.cancel
            for line in move.move_lines
        ),
        ZERO,
    )


def _issued(picking) -> Decimal:
    from api.v1.inventory.models import PickingState

    if picking.state != PickingState.done:
        return ZERO
    return sum(
        (
            Decimal(str(move.quantity_done or 0))
            for move in picking.moves
            if move.state == PickingState.done
        ),
        ZERO,
    )


@dataclass(frozen=True)
class IssueInfo:
    """What a request's response says about its issue."""

    picking_id: UUID  # the open one in the chain, else the latest
    picking_name: str
    state: str
    held: Decimal
    issued: Decimal
    open: bool


def _info(chain: list) -> IssueInfo | None:
    if not chain:
        return None
    current = next((p for p in reversed(chain) if _is_open(p)), chain[-1])
    return IssueInfo(
        picking_id=current.id,
        picking_name=current.name,
        state=current.state.value,
        held=sum((_held(p) for p in chain if _is_open(p)), ZERO),
        issued=sum((_issued(p) for p in chain), ZERO),
        open=any(_is_open(p) for p in chain),
    )


def issue_info_for(db: Session, requests: list[ItemRequest]) -> dict[UUID, IssueInfo]:
    out: dict[UUID, IssueInfo] = {}
    for req in requests:
        if req.issue_picking_id is None:
            continue
        info = _info(_chain(db, req.issue_picking_id))
        if info is not None:
            out[req.id] = info
    return out


def free_in_stock(db: Session, company_id: UUID, req: ItemRequest) -> Decimal | None:
    """What an issue for this request could hold right now, or None when the
    product is not one Inventory stocks. Read at the shelf the issue takes
    from, the way the hold itself reads it."""
    if not is_stocked(req) or req.product is None:
        return None
    source = _source_location(db, company_id)
    if source is None:
        return None
    from api.v1.inventory.lots import needs_lot
    from api.v1.inventory.removal import available_lots
    from api.v1.inventory.services import get_available_quantity

    if needs_lot(req.product):
        return sum(
            (free for _lot, free in available_lots(db, req.product, source)), ZERO
        )
    return max(get_available_quantity(db, req.product, source), ZERO)


def _source_location(db: Session, company_id: UUID):
    from api.v1.inventory.models import PickingTypeCode, StockLocation
    from api.v1.inventory.pickings import _operation_type

    try:
        picking_type = _operation_type(db, company_id, PickingTypeCode.outgoing, None)
    except Exception:
        return None
    if picking_type.default_location_src_id is None:
        return None
    return db.get(StockLocation, picking_type.default_location_src_id)


# ── Holding stock ─────────────────────────────────────────────────────────────


def _open_issue(
    db: Session,
    req: ItemRequest,
    actor_id: UUID | None,
    *,
    quantity: Decimal | None = None,
    after=None,
):
    """Create the request's issue — for its whole quantity, or for `quantity`
    as the next part of the chain after `after`. Flushes only."""
    from api.v1.inventory.consumption import consumption_location
    from api.v1.inventory.models import PickingState, PickingTypeCode, StockPicking
    from api.v1.inventory.pickings import (
        _add_move,
        _operation_type,
        _picking_endpoints,
        next_picking_name,
    )
    from api.v1.inventory.schemas import StockMoveCreate, StockPickingCreate

    code = PickingTypeCode.outgoing
    picking_type = _operation_type(db, req.company_id, code, None)
    header = StockPickingCreate(origin=req.name)
    src, dest = _picking_endpoints(db, req.company_id, picking_type, header, code)
    # The goods are used up, not sold: no customer, no invoice to wait for.
    endpoint = consumption_location(db)
    picking = StockPicking(
        company_id=req.company_id,
        name=next_picking_name(db, picking_type),
        origin=req.name,
        picking_type_id=picking_type.id,
        picking_type_code=code,
        state=PickingState.draft,
        location_id=src.id,
        location_dest_id=endpoint.id if endpoint is not None else dest.id,
        user_id=actor_id if after is None else after.user_id,
        scheduled_date=datetime.combine(req.date_needed, time.min, tzinfo=UTC),
        backorder_id=after.id if after is not None else None,
    )
    db.add(picking)
    db.flush()
    _add_move(
        db,
        picking,
        StockMoveCreate(
            product_id=req.product_id,
            product_uom_qty=quantity
            if quantity is not None
            else Decimal(str(req.quantity)),
            study_id=req.study_id,
        ),
    )
    db.flush()
    db.refresh(picking)
    if after is None:
        req.issue_picking_id = picking.id
    return picking


def hold(
    db: Session,
    req: ItemRequest,
    actor_id: UUID | None = None,
    *,
    bought_in: Decimal = ZERO,
) -> Decimal:
    """Open the request's issue if it has none, then hold what is free on every
    open part of it. Returns what the issue covers: held now plus already
    issued. Flushes only; the caller commits.

    `bought_in` is what has been received against the request's purchase line.
    If the warehouse issued the stock part and wrote the rest off before those
    goods came, nothing of the issue is open to take them; a new part is opened
    for them, so goods bought for this request still reach it.

    Holding again is safe: Inventory's reservation releases before it holds,
    so it converges on what is there rather than adding up."""
    from api.v1.inventory.models import PickingState
    from api.v1.inventory.pickings import recompute_picking_state
    from api.v1.inventory.reservations import reserve_picking

    if req.issue_picking_id is None:
        _open_issue(db, req, actor_id)
    chain = _chain(db, req.issue_picking_id)
    if chain and not any(_is_open(p) for p in chain) and bought_in > 0:
        issued = sum((_issued(p) for p in chain), ZERO)
        # Issued beyond the stock part can only have been bought goods.
        from_stock = Decimal(str(req.qty_from_stock))
        due = bought_in - max(issued - from_stock, ZERO)
        if due > 0:
            chain.append(_open_issue(db, req, actor_id, quantity=due, after=chain[-1]))
    for picking in chain:
        if not _is_open(picking) or picking.state == PickingState.in_transit:
            continue
        reserve_picking(db, picking)
        for move in picking.moves:
            if move.state == PickingState.draft:
                move.state = PickingState.confirmed
        recompute_picking_state(picking)
    db.flush()
    info = _info(chain)
    return (info.held + info.issued) if info is not None else ZERO


def measure(db: Session, req: ItemRequest, actor_id: UUID | None) -> Decimal | None:
    """Take what the shelves hold for a request not yet on an order. Sets
    `qty_from_stock`, and Ready to Issue when that is all of it. Returns the
    quantity held, or None when the request does not take from stock.
    Flushes only."""
    if not eligible(db, req):
        return None
    covered = hold(db, req, actor_id)
    quantity = Decimal(str(req.quantity))
    req.qty_from_stock = min(covered, quantity)
    if covered >= quantity:
        req.state = ItemRequestState.to_issue
    return req.qty_from_stock


def describe_hold(req: ItemRequest, issue_name: str | None) -> str:
    """The sentence the thread gets after the shelf was measured."""
    quantity = Decimal(str(req.quantity))
    held = Decimal(str(req.qty_from_stock))
    rest = quantity - held
    where = f" on {issue_name}" if issue_name else ""
    if held >= quantity:
        return f"All {_qty(quantity)} held in stock{where}; ready to issue."
    if req.stock_only:
        return (
            f"{_qty(held)} held in stock{where}; the other {_qty(rest)} are "
            "not ordered."
        )
    if held > 0:
        return f"{_qty(held)} held in stock{where}; {_qty(rest)} to order."
    return f"None in stock; {_qty(quantity)} to order."


def keep_only_held(db: Session, req: ItemRequest) -> None:
    """For an approval of what is in stock only: the issue asks for what it
    holds and no more, so the warehouse hands over exactly that and is never
    asked about a backorder for goods nobody is buying. Flushes only."""
    from api.v1.inventory.models import PickingState

    for picking in _chain(db, req.issue_picking_id):
        if not _is_open(picking):
            continue
        for move in picking.moves:
            if move.state == PickingState.cancel:
                continue
            held = ZERO
            for line in list(move.move_lines):
                reserved = Decimal(str(line.reserved_qty or 0))
                if reserved <= 0:
                    db.delete(line)
                    continue
                line.qty_done = reserved
                held += reserved
            move.product_uom_qty = held
    db.flush()


def release(db: Session, req: ItemRequest) -> str | None:
    """Cancel what is still open of the request's issue and let its stock go,
    for a rejection or a deletion. Returns why it cannot, when part of it was
    already issued — goods handed over are not un-issued by a rejection.
    Flushes only."""
    from api.v1.inventory.models import PickingState
    from api.v1.inventory.pickings import recompute_picking_state
    from api.v1.inventory.reservations import release_picking

    chain = _chain(db, req.issue_picking_id)
    done = [p for p in chain if p.state == PickingState.done]
    if done:
        return (
            f"{req.name} has been issued in part ({done[0].name}); it can no "
            "longer be rejected or deleted."
        )
    for picking in chain:
        if not _is_open(picking):
            continue
        release_picking(db, picking)
        for move in picking.moves:
            move.state = PickingState.cancel
        recompute_picking_state(picking)
    req.issue_picking_id = None
    req.qty_from_stock = ZERO
    req.skip_stock = False
    req.stock_only = False
    db.flush()
    return None


# ── Following the issue ───────────────────────────────────────────────────────


def sync_issues(
    db: Session, company_id: UUID, *, request_ids: list[UUID] | None = None
) -> int:
    """Bring every request whose stock part is still in play in step with its
    issue. Returns how many changed.

    Ready to Issue → Delivered / Closed once nothing of the issue is open.
    Approved keeps waiting for its RFQ, with `qty_from_stock` reading what
    was actually issued once the issue is finished. An issue cancelled before
    anything left the shelf turns stock off for the request (`skip_stock`)."""
    from .services import _notify

    query = db.query(ItemRequest).filter(
        ItemRequest.company_id == company_id,
        ItemRequest.state.in_(
            [
                ItemRequestState.approved,
                ItemRequestState.on_po,
                ItemRequestState.ordered,
                ItemRequestState.to_issue,
            ]
        ),
        (ItemRequest.issue_picking_id.isnot(None))
        | (ItemRequest.state == ItemRequestState.to_issue),
    )
    if request_ids is not None:
        query = query.filter(ItemRequest.id.in_(request_ids))

    notes: list[tuple[ItemRequest, str]] = []
    for req in query.all():
        chain = _chain(db, req.issue_picking_id)
        info = _info(chain)
        if info is not None and info.open:
            continue
        quantity = Decimal(str(req.quantity))
        issued = info.issued if info is not None else ZERO
        name = info.picking_name if info is not None else "Its issue"

        if issued <= 0:
            # Cancelled (or deleted) before anything left the shelf. An
            # approval for stock only meant nothing without that stock.
            req.issue_picking_id = None
            req.skip_stock = True
            req.stock_only = False
            req.qty_from_stock = ZERO
            if req.state == ItemRequestState.to_issue:
                if req.purchase_order_line_id is None:
                    req.state = ItemRequestState.approved
                    notes.append(
                        (req, f"{name} was cancelled; {req.name} is to be ordered.")
                    )
                else:
                    req.state = ItemRequestState.delivered
                    notes.append(
                        (
                            req,
                            f"{name} was cancelled; {req.name} closed with nothing issued.",
                        )
                    )
            else:
                notes.append(
                    (
                        req,
                        f"{name} was cancelled; {req.name} no longer takes from stock.",
                    )
                )
            continue

        if req.state == ItemRequestState.to_issue:
            req.state = ItemRequestState.delivered
            if req.stock_only:
                # Approved for what was on the shelf: closing at that is the
                # plan, not a shortfall.
                approved = Decimal(str(req.qty_from_stock))
                req.qty_from_stock = min(issued, quantity)
                if issued < approved:
                    notes.append(
                        (
                            req,
                            f"{req.name} closed short: {_qty(issued)} of the "
                            f"{_qty(approved)} approved issued on {name}.",
                        )
                    )
                else:
                    notes.append(
                        (
                            req,
                            f"{req.name} issued on {name}: {_qty(issued)} of "
                            f"{_qty(quantity)}, as approved.",
                        )
                    )
                continue
            if req.purchase_order_line_id is None:
                req.qty_from_stock = min(issued, quantity)
            if issued < quantity:
                notes.append(
                    (
                        req,
                        f"{req.name} closed short: {_qty(issued)} of "
                        f"{_qty(quantity)} issued on {name}.",
                    )
                )
            else:
                notes.append((req, f"{req.name} issued on {name}."))
        elif req.state == ItemRequestState.approved and Decimal(
            str(req.qty_from_stock)
        ) != min(issued, quantity):
            # The warehouse issued what it held and wrote the rest off before
            # the request went on an RFQ: the RFQ is for what is left.
            req.qty_from_stock = min(issued, quantity)
            notes.append(
                (
                    req,
                    f"{_qty(issued)} issued on {name}; "
                    f"{_qty(quantity - req.qty_from_stock)} to order.",
                )
            )

    if not notes:
        return 0
    safe_commit(db)
    for req, body in notes:
        _notify(db, req, actor_id=None, body=body, mention=True)
    return len(notes)


def earmarked_purchase_lines(db: Session, company_id: UUID):
    """The purchase lines whose goods are held for a request when they land
    (inventory/hooks.py): Inventory's Replenish must not count them as stock
    coming to the shelf."""
    from sqlalchemy import select

    return select(ItemRequest.purchase_order_line_id).where(
        ItemRequest.company_id == company_id,
        ItemRequest.purchase_order_line_id.is_not(None),
        ItemRequest.issue_picking_id.is_not(None),
        ItemRequest.skip_stock.is_(False),
    )


def _on_picking_finished(db: Session, company_id: UUID, picking) -> None:
    """Inventory's call after a transfer is validated or cancelled: a receipt
    may have brought goods a request's issue is waiting for, and an issue may
    have been handed over. The same sync every Supply Ordering screen runs."""
    from api.v1.inventory.models import PickingTypeCode

    if picking.picking_type_code == PickingTypeCode.internal:
        return
    from .purchase_link import sync_from_purchase

    sync_from_purchase(db, company_id)
