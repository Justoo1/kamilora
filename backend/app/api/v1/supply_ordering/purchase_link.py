"""The purchase link — an approved request becomes a line on an RFQ, and its
state then follows that line.

Odoo put `item_request_id` on `purchase.order.line` and recomputed the
request's state from the one2many; the compute missed PO confirmation, needed
a manual `is_updated` flag, crashed on a second line, and dropped a request on
a cancelled PO back to "on PO". Three things are different here:

1. **The link lives on the request** (`so_item_requests.purchase_order_line_id`,
   unique), not on the purchase line. The purchase module keeps no knowledge
   of supply ordering — the dependency runs one way, this module reading
   purchase and inventory models and calling purchase's own services to
   create lines. A PO line may still be typed by hand (decision 2).
2. **The state is reconciled from the purchase order on read**, not pushed by
   hooks inside purchase. `sync_from_purchase` looks at every request that is
   on an open or confirmed order, derives what it should be from the order's
   state and the goods received against the line, and persists any change,
   posting a note when it does. Reading the list, the board or a request runs
   it first, so the screen never shows a state the warehouse has moved past.
   A cancelled order, or a line the buyer deleted, puts the request back to
   approved with no link, so it can be ordered again — Odoo's bug is the one
   place the behaviour was changed on purpose.
3. **One line per request.** The column is unique; Odoo's crash on two lines
   cannot happen.

Creating RFQs reuses the grouping `inventory/replenish.py` settled on (one
document per vendor — three products from one supplier is one delivery), as
decision 9 asked; retiring that screen is an inventory change and is not made
here.
"""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.purchase import services as purchase_services
from api.v1.purchase.models import PurchaseOrder, PurchaseOrderLine, PurchaseOrderState
from api.v1.purchase.schemas import PurchaseOrderCreate, PurchaseOrderLineCreate
from core.db import safe_commit

from .models import STATE_LABELS, ItemRequest, ItemRequestState
from .schemas import BulkSkipped, OpenOrder, RfqFromStock, RfqOrder, RfqResult

# An RFQ the buyer is still shaping. Lines may be added to or removed from it.
OPEN_STATES = frozenset({PurchaseOrderState.draft, PurchaseOrderState.sent})
# Confirmed with the vendor. `done` is never set by purchase today but is
# treated as confirmed everywhere purchase asks the question (services.py).
CONFIRMED_STATES = frozenset({PurchaseOrderState.purchase, PurchaseOrderState.done})


@dataclass(frozen=True)
class PurchaseInfo:
    """What a request's response says about its purchase order."""

    line_id: UUID
    order_id: UUID
    order_name: str | None
    order_state: PurchaseOrderState
    qty_received: Decimal


# ── Reading the purchase side ─────────────────────────────────────────────────


@dataclass(frozen=True)
class Receiving:
    """Where the goods for one PO line stand."""

    received: Decimal  # done moves' qty_done
    expected: bool  # a receipt or backorder for the line is still open


def _qty(value: Decimal) -> str:
    """3.000000 → "3": a quantity as people write it."""
    return f"{Decimal(str(value)).normalize():f}"


def _done_qty(db: Session, move_ids: list[UUID]) -> dict[UUID, Decimal]:
    from api.v1.inventory.models import StockMoveLine

    if not move_ids:
        return {}
    rows = (
        db.query(StockMoveLine.move_id, func.sum(StockMoveLine.qty_done))
        .filter(StockMoveLine.move_id.in_(move_ids))
        .group_by(StockMoveLine.move_id)
        .all()
    )
    return {move_id: Decimal(str(total or 0)) for move_id, total in rows}


def _receiving_by_line(db: Session, line_ids: list[UUID]) -> dict[UUID, Receiving]:
    """Goods received against each PO line, and whether more is on its way.

    A move counts for a line when it carries the line's id — or when it is the
    backorder Inventory split off such a move. Until 2026-10-19 Inventory's
    `_create_backorder` did not copy `purchase_order_line_id` onto the new move
    (found 2026-10-10), so without following the chain the rest of a part
    delivery would never count: the request would stay Ordered after every box
    arrived. Backorders made since carry the line; older ones were linked by
    the migration where it could tell, and the chain-following below stays for
    any it could not. A backorder move is matched to its parent by picking
    (`backorder_id`), product and quantity (the parent's shortfall, which is
    exactly what `_create_backorder` writes), and only when it has no line of
    its own — so nothing is counted twice.

    Read here rather than through purchase's private helper so this module
    depends only on models."""
    if not line_ids:
        return {}
    # Imported locally: inventory is a peer module and this avoids a cycle.
    from api.v1.inventory.models import PickingState, StockMove, StockPicking

    def load(query):
        return query.with_entities(
            StockMove.id,
            StockMove.picking_id,
            StockMove.product_id,
            StockMove.state,
            StockMove.product_uom_qty,
            StockMove.purchase_order_line_id,
        ).all()

    owner: dict[UUID, UUID] = {}  # move id → PO line id
    states: dict[UUID, PickingState] = {}
    frontier = load(
        db.query(StockMove).filter(StockMove.purchase_order_line_id.in_(line_ids))
    )
    for move in frontier:
        owner[move.id] = move.purchase_order_line_id
        states[move.id] = move.state
    done: dict[UUID, Decimal] = {}

    while frontier:
        done.update(
            _done_qty(db, [m.id for m in frontier if m.state == PickingState.done])
        )
        short = [
            m
            for m in frontier
            if m.state == PickingState.done
            and m.picking_id is not None
            and Decimal(str(m.product_uom_qty or 0)) > done.get(m.id, Decimal(0))
        ]
        if not short:
            break
        children = {
            picking_id: parent_id
            for picking_id, parent_id in db.query(
                StockPicking.id, StockPicking.backorder_id
            )
            .filter(StockPicking.backorder_id.in_({m.picking_id for m in short}))
            .all()
        }
        if not children:
            break
        candidates = load(
            db.query(StockMove).filter(
                StockMove.picking_id.in_(children),
                StockMove.purchase_order_line_id.is_(None),
            )
        )
        next_frontier = []
        for parent in short:
            shortfall = Decimal(str(parent.product_uom_qty)) - done.get(
                parent.id, Decimal(0)
            )
            for move in candidates:
                if (
                    move.id not in owner
                    and children.get(move.picking_id) == parent.picking_id
                    and move.product_id == parent.product_id
                    and Decimal(str(move.product_uom_qty or 0)) == shortfall
                ):
                    owner[move.id] = owner[parent.id]
                    states[move.id] = move.state
                    next_frontier.append(move)
                    break
        frontier = next_frontier

    # A return to the vendor carries the line it reverses (2026-10-20): what
    # went back is no longer received, and a return being packed is not more
    # goods on their way in.
    from api.v1.inventory.models import PickingTypeCode

    returning = {
        move_id
        for (move_id,) in db.query(StockMove.id)
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .filter(
            StockMove.id.in_(list(owner)),
            StockPicking.picking_type_code == PickingTypeCode.outgoing,
        )
        .all()
    }
    received: dict[UUID, Decimal] = {}
    expected: dict[UUID, bool] = {}
    finished = {PickingState.done, PickingState.cancel}
    for move_id, line_id in owner.items():
        if states[move_id] == PickingState.done:
            qty = done.get(move_id, Decimal(0))
            if move_id in returning:
                qty = -qty
            received[line_id] = received.get(line_id, Decimal(0)) + qty
        elif states[move_id] not in finished and move_id not in returning:
            expected[line_id] = True
    return {
        line_id: Receiving(
            received=received.get(line_id, Decimal(0)),
            expected=expected.get(line_id, False),
        )
        for line_id in line_ids
    }


def purchase_info_for(
    db: Session, requests: list[ItemRequest]
) -> dict[UUID, PurchaseInfo]:
    """One batch of queries for a page of requests, keyed by request id."""
    line_ids = [r.purchase_order_line_id for r in requests if r.purchase_order_line_id]
    if not line_ids:
        return {}
    lines = {
        line.id: line
        for line in db.query(PurchaseOrderLine)
        .filter(PurchaseOrderLine.id.in_(line_ids))
        .all()
    }
    orders = {
        order.id: order
        for order in db.query(PurchaseOrder)
        .filter(PurchaseOrder.id.in_({line.order_id for line in lines.values()}))
        .all()
    }
    receiving = _receiving_by_line(db, list(lines))
    info: dict[UUID, PurchaseInfo] = {}
    for req in requests:
        line = lines.get(req.purchase_order_line_id)
        if line is None:
            continue
        order = orders.get(line.order_id)
        if order is None:
            continue
        info[req.id] = PurchaseInfo(
            line_id=line.id,
            order_id=order.id,
            order_name=order.name,
            order_state=order.state,
            qty_received=receiving[line.id].received,
        )
    return info


def _derived_state(
    req: ItemRequest,
    line: PurchaseOrderLine,
    order: PurchaseOrder,
    receiving: Receiving,
) -> ItemRequestState | None:
    """What the request's state should be given its line. None means the
    link no longer stands (the order was cancelled).

    Delivered when the full quantity is in — or when part came and nothing
    more is expected: the receiver answered "Receive 3, cancel 3", so the rest
    was written off. Odoo left those Ordered for good (its test was only
    `qty_received >= product_qty`); a request nobody can ever close is noise on
    the board. Nothing received and nothing open (no receipt yet, or a receipt
    cancelled) stays Ordered: the goods are still owed."""
    if order.state == PurchaseOrderState.cancel:
        return None
    if order.state in CONFIRMED_STATES:
        if receiving.received >= Decimal(str(line.product_qty)):
            return ItemRequestState.delivered
        if receiving.received > 0 and not receiving.expected:
            return ItemRequestState.delivered
        return ItemRequestState.ordered
    return ItemRequestState.on_po


def sync_from_purchase(
    db: Session, company_id: UUID, *, request_ids: list[UUID] | None = None
) -> int:
    """Bring every request still in play in step with its purchase order and
    its issue in Inventory (stock_link.py). Returns how many changed. Every
    Supply Ordering read runs it first, and Inventory calls it after each
    receipt or issue is validated or cancelled."""
    from .stock_link import sync_issues

    changed = _sync_purchase(db, company_id, request_ids=request_ids)
    return changed + sync_issues(db, company_id, request_ids=request_ids)


def _sync_purchase(
    db: Session, company_id: UUID, *, request_ids: list[UUID] | None = None
) -> int:
    """Bring every linked, not-yet-delivered request in step with its purchase
    order. Returns how many changed. Cheap: the live tenant has a few hundred
    requests on open orders at any time, and only those are read.

    A request with an issue (stock first) is not finished when its goods are
    received: they are held on the issue for it, and it reads Ready to Issue
    until the warehouse hands them over."""
    # Imported here: services imports this module for the response builder.
    from .services import _describe, _notify
    from .stock_link import _chain, _info, hold

    # Every request that believes it is on an order — including one whose link
    # the database has already nulled because the buyer deleted the line. Not
    # filtered on the link for exactly that reason.
    query = db.query(ItemRequest).filter(
        ItemRequest.company_id == company_id,
        ItemRequest.state.in_([ItemRequestState.on_po, ItemRequestState.ordered]),
    )
    if request_ids is not None:
        query = query.filter(ItemRequest.id.in_(request_ids))
    requests = query.all()
    if not requests:
        return 0

    line_ids = [r.purchase_order_line_id for r in requests if r.purchase_order_line_id]
    lines = {
        line.id: line
        for line in db.query(PurchaseOrderLine)
        .filter(PurchaseOrderLine.id.in_(line_ids))
        .all()
    }
    orders = {
        order.id: order
        for order in db.query(PurchaseOrder)
        .filter(PurchaseOrder.id.in_({line.order_id for line in lines.values()}))
        .all()
    }
    receiving = _receiving_by_line(db, list(lines))

    notes: list[tuple[ItemRequest, str]] = []
    held_any = False
    for req in requests:
        line = lines.get(req.purchase_order_line_id)
        order = orders.get(line.order_id) if line is not None else None
        if line is None or order is None:
            # The buyer removed the line (or the order) in purchase. The FK
            # already nulled the column at the database; the object may not
            # know yet.
            req.purchase_order_line_id = None
            req.state = ItemRequestState.approved
            notes.append(
                (
                    req,
                    f"{req.name}: its purchase order line was removed; back to "
                    "approved and can be ordered again.",
                )
            )
            continue
        got = receiving[line.id]
        new_state = _derived_state(req, line, order, got)
        if (
            new_state is not None
            and req.issue_picking_id is not None
            and got.received > 0
        ):
            # Bought goods have landed: hold them on the request's issue now,
            # before anything else can take them as free stock.
            hold(db, req, bought_in=got.received)
            held_any = True
            if new_state == ItemRequestState.delivered:
                info = _info(_chain(db, req.issue_picking_id))
                if info is not None and info.open:
                    if req.state != ItemRequestState.to_issue:
                        req.state = ItemRequestState.to_issue
                        notes.append(
                            (
                                req,
                                f"{req.name}: {_qty(got.received)} received against "
                                f"{order.name}; ready to issue on {info.picking_name}.",
                            )
                        )
                    continue
        if new_state is None:
            req.purchase_order_line_id = None
            req.state = ItemRequestState.approved
            notes.append(
                (
                    req,
                    f"{req.name}: {order.name} was cancelled; back to approved "
                    "and can be ordered again.",
                )
            )
        elif new_state != req.state:
            req.state = new_state
            if new_state == ItemRequestState.ordered:
                notes.append(
                    (req, f"{req.name} ordered on {order.name}: {_describe(req)}.")
                )
            elif new_state == ItemRequestState.delivered:
                ordered = Decimal(str(line.product_qty))
                if got.received < ordered:
                    notes.append(
                        (
                            req,
                            f"{req.name} closed short against {order.name}: "
                            f"{_qty(got.received)} of {_qty(ordered)} received, "
                            "and the rest will not be delivered.",
                        )
                    )
                else:
                    notes.append((req, f"{req.name} delivered against {order.name}."))

    if not notes:
        # A hold taken above changes stock without changing a state.
        if held_any:
            safe_commit(db)
        return 0
    safe_commit(db)
    for req, body in notes:
        _notify(db, req, actor_id=None, body=body, mention=True)
    return len(notes)


# ── Putting a request on an order ─────────────────────────────────────────────


def _orderable_reason(req: ItemRequest) -> str | None:
    """Why this request cannot go on an RFQ right now, or None if it can."""
    if not req.is_active:
        return f"{req.name} is archived."
    if req.purchase_order_line_id is not None:
        return f"{req.name} is already on a purchase order."
    if req.state != ItemRequestState.approved:
        return (
            f"{req.name} is {STATE_LABELS[req.state].lower()}; only an approved "
            "request goes on an RFQ."
        )
    if Decimal(str(req.unit_price)) <= 0:
        return (
            f"{req.name} has no unit price; a purchase line cannot be priced at "
            "zero. Set a price first."
        )
    if req.vendor is None or not req.vendor.is_vendor:
        name = req.vendor.name if req.vendor else "its vendor"
        return f"{name} is not marked as a vendor in Partners."
    if to_order(req) <= 0:
        return f"{req.name} is held in full in stock; there is nothing to order."
    return None


def to_order(req: ItemRequest) -> Decimal:
    """What the shelves did not cover — the purchase line's quantity. Nothing
    for a request approved for what is in stock only."""
    if req.stock_only:
        return Decimal("0")
    return Decimal(str(req.quantity)) - Decimal(str(req.qty_from_stock or 0))


def _line_for(req: ItemRequest) -> PurchaseOrderLineCreate:
    from .services import _product_name

    template = req.product.template if req.product else None
    # The request's code goes on the RFQ as the vendor's code when it is one:
    # prefilled from the vendor's line, or typed by the requester for a product
    # with none saved. A code equal to our own internal reference is not the
    # vendor's; then the line takes the vendor's saved code, if any.
    code = (req.product_code or "").strip() or None
    internal = req.product.default_code if req.product else None
    return PurchaseOrderLineCreate(
        product_id=req.product_id,
        # The buyer sees which request a line came from on the PO itself.
        description=f"{_product_name(req.product)} — {req.name}",
        vendor_code=code if code and code != internal else None,
        # Only the shortfall: what the issue holds is not bought again.
        product_qty=to_order(req),
        price_unit=Decimal(str(req.unit_price)),
        product_uom_id=template.uom_po_id if template is not None else None,
    )


def _measure_before_ordering(
    db: Session, reqs: list[ItemRequest], actor_id: UUID | None
) -> list[ItemRequest]:
    """Measure the shelf again for approved requests about to go on an RFQ:
    stock that arrived since the approval is taken rather than bought, and a
    request approved before stock first existed gets its issue now. Commits,
    so a vendor's order that purchase then refuses cannot roll the holds back.
    Returns the requests the shelf now covers in full."""
    from .stock_link import measure

    covered: list[ItemRequest] = []
    for req in reqs:
        if (
            not req.is_active
            or req.state != ItemRequestState.approved
            or req.purchase_order_line_id is not None
        ):
            continue
        try:
            measure(db, req, actor_id)
            safe_commit(db)
        except HTTPException:
            # Inventory could not open an issue (no warehouse set up, say):
            # the request is simply bought, as it was before stock first.
            db.rollback()
            continue
        if req.state == ItemRequestState.to_issue:
            covered.append(req)
    return covered


def _announce_covered(db: Session, covered: list[ItemRequest], actor_id) -> None:
    from .services import _notify
    from .stock_link import _chain, _info, describe_hold

    for req in covered:
        info = _info(_chain(db, req.issue_picking_id))
        _notify(
            db,
            req,
            actor_id=actor_id,
            body=describe_hold(req, info.picking_name if info else None),
            mention=True,
        )


def create_rfqs(
    db: Session, *, company_id: UUID, actor_id: UUID | None, ids: list[UUID]
) -> RfqResult:
    """One draft RFQ per vendor from the approved requests given, in the order
    given. Requests that cannot go are reported by name; a vendor whose order
    purchase refuses (no vendor price, bad dates) is reported the same way and
    the other vendors' orders still go through."""
    from .services import _notify

    found = {
        r.id: r
        for r in db.query(ItemRequest)
        .filter(ItemRequest.id.in_(ids), ItemRequest.company_id == company_id)
        .all()
    }
    # Stock first: whatever the shelves now cover is issued, not bought.
    covered = _measure_before_ordering(
        db, [found[i] for i in dict.fromkeys(ids) if i in found], actor_id
    )
    covered_ids = {r.id for r in covered}
    _announce_covered(db, covered, actor_id)

    skipped: list[BulkSkipped] = []
    groups: OrderedDict[UUID, list[ItemRequest]] = OrderedDict()
    seen: set[UUID] = set(covered_ids)
    for request_id in ids:
        if request_id in seen:
            continue
        seen.add(request_id)
        req = found.get(request_id)
        if req is None:
            skipped.append(
                BulkSkipped(id=request_id, name="?", reason="Item request not found")
            )
            continue
        reason = _orderable_reason(req)
        if reason:
            skipped.append(BulkSkipped(id=req.id, name=req.name, reason=reason))
            continue
        groups.setdefault(req.vendor_id, []).append(req)

    today = date.today()
    orders: list[RfqOrder] = []
    for vendor_id, group in groups.items():
        planned = min(r.date_needed for r in group)
        payload = PurchaseOrderCreate(
            vendor_id=vendor_id,
            date_order=today.isoformat(),
            # Purchase refuses a planned date before the order date; an old
            # request's date has simply passed, and the buyer sets a new one.
            date_planned=planned.isoformat() if planned >= today else None,
            lines=[_line_for(r) for r in group],
        )
        try:
            created = purchase_services.create_purchase_order(
                db, company_id, payload, buyer_id=actor_id
            )
        except HTTPException as exc:
            db.rollback()
            for r in group:
                skipped.append(
                    BulkSkipped(id=r.id, name=r.name, reason=str(exc.detail))
                )
            continue

        lines = sorted(created.lines, key=lambda line: line.sequence)
        for req, line in zip(group, lines, strict=True):
            req.purchase_order_line_id = line.id
            req.state = ItemRequestState.on_po
        safe_commit(db)
        orders.append(
            RfqOrder(
                id=created.id,
                name=created.name,
                vendor_name=created.vendor_name,
                request_names=[r.name for r in group],
            )
        )
        for req in group:
            _notify(
                db,
                req,
                actor_id=actor_id,
                body=f"{req.name} is on RFQ {created.name}{_part(req)}.",
                mention=True,
            )
    return RfqResult(
        orders=orders,
        skipped=skipped,
        from_stock=[RfqFromStock(id=r.id, name=r.name) for r in covered],
    )


def _part(req: ItemRequest) -> str:
    """ " for 6 (4 from stock)" when only part of a request is bought."""
    from_stock = Decimal(str(req.qty_from_stock or 0))
    if from_stock <= 0:
        return ""
    return f" for {_qty(to_order(req))} ({_qty(from_stock)} from stock)"


def open_orders_for(
    db: Session, *, company_id: UUID, request_id: UUID
) -> list[OpenOrder]:
    """Draft or sent orders to the request's vendor — the ones a buyer may add
    this request to. Newest first."""
    from .services import get_item_request

    req = get_item_request(db, company_id, request_id)
    orders = (
        db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.vendor_id == req.vendor_id,
            PurchaseOrder.state.in_(list(OPEN_STATES)),
        )
        .order_by(PurchaseOrder.date_order.desc(), PurchaseOrder.created_at.desc())
        .all()
    )
    # Counted separately: PurchaseOrder eager-joins its vendor and buyer, which
    # a GROUP BY on the same query would have to list column by column.
    counts = (
        dict(
            db.query(PurchaseOrderLine.order_id, func.count(PurchaseOrderLine.id))
            .filter(PurchaseOrderLine.order_id.in_([o.id for o in orders]))
            .group_by(PurchaseOrderLine.order_id)
            .all()
        )
        if orders
        else {}
    )
    return [
        OpenOrder(
            id=order.id,
            name=order.name,
            state=order.state.value,
            date_order=order.date_order,
            line_count=counts.get(order.id, 0),
            amount_total=Decimal(str(order.amount_total)),
        )
        for order in orders
    ]


def add_to_order(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    request_id: UUID,
    order_id: UUID,
) -> ItemRequest:
    """Put one approved request on an existing open RFQ to the same vendor."""
    from .services import _notify, get_item_request

    req = get_item_request(db, company_id, request_id)
    covered = _measure_before_ordering(db, [req], actor_id)
    if covered:
        _announce_covered(db, covered, actor_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{req.name} is now held in full in stock; there is nothing to order.",
        )
    reason = _orderable_reason(req)
    if reason:
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    order = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == order_id, PurchaseOrder.company_id == company_id)
        .first()
    )
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Purchase order not found")
    if order.state not in OPEN_STATES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{order.name} is already confirmed; create a new RFQ instead.",
        )
    if order.vendor_id != req.vendor_id:
        vendor = req.vendor.name if req.vendor else "another vendor"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{order.name} is to {order.vendor.name if order.vendor else 'a different vendor'}; "
            f"{req.name} names {vendor}. Pick an RFQ to the same vendor.",
        )
    line = purchase_services.add_purchase_order_line(
        db, company_id, order.id, _line_for(req)
    )
    req.purchase_order_line_id = line.id
    req.state = ItemRequestState.on_po
    safe_commit(db)
    db.refresh(req)
    _notify(
        db,
        req,
        actor_id=actor_id,
        body=f"{req.name} added to {order.name}{_part(req)}.",
        mention=True,
    )
    return req


def detach_from_order(
    db: Session, *, company_id: UUID, actor_id: UUID | None, request_id: UUID
) -> ItemRequest:
    """Take a request off an RFQ that has not been confirmed: its line is
    deleted through purchase and the request is approved again."""
    from .services import _notify, get_item_request

    req = get_item_request(db, company_id, request_id)
    if req.purchase_order_line_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{req.name} is not on a purchase order."
        )
    line = db.get(PurchaseOrderLine, req.purchase_order_line_id)
    order = db.get(PurchaseOrder, line.order_id) if line is not None else None
    if line is not None and order is not None and order.state not in OPEN_STATES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{order.name} is already confirmed; {req.name} can only come off an "
            "RFQ. Cancel or amend the order in Purchase instead.",
        )
    order_name = order.name if order is not None else "its purchase order"
    if line is not None and order is not None:
        purchase_services.delete_purchase_order_line(db, company_id, order.id, line.id)
    req.purchase_order_line_id = None
    req.state = ItemRequestState.approved
    safe_commit(db)
    db.refresh(req)
    _notify(
        db,
        req,
        actor_id=actor_id,
        body=f"{req.name} taken off {order_name}; back to approved.",
        mention=False,
    )
    return req
