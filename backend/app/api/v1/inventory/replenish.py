"""Turning a reordering rule into an RFQ (NAP-192 / S12; RFQs since 2026-10-20).

NAP-158 shipped rules as **flag-only**, and said why: Odoo's orderpoint triggers
a procurement that becomes a purchase order, and there is no purchasing module
here for a rule to raise one into. A document with nowhere to go would have been
worse than a list someone reads.

That reasoning was right and is now only half right, because the hard half of
"raise an order" was already built somewhere else. ``product_suppliers`` is a
full vendor pricelist — partner, price, ``min_qty``, currency, date windows,
sequence — and ``products.services.select_seller`` already implements Odoo's
picking order over it. *Who do we buy this from, and at what price* is a solved
question in this codebase. The rule only has to ask it.

**An RFQ is the document** (Nii, 2026-10-20: "items received all mostly from a
purchase"). This first raised draft receipts, written before the purchasing
module existed; a receipt with no order behind it cannot be billed against an
order and never carries a PO number. Now Replenish raises a draft RFQ in
Purchase, as Odoo's reordering rules did; the receipt comes from the order
once it is confirmed (Receive), with its PO. Raising the draft needs no
Purchase rights — it commits nothing; sending, confirming, receiving and
billing it stay in Purchase.

**Nothing is sent and no stock moves.** A buyer opens the RFQ, checks it and
sends it, exactly like one they typed.

**One RFQ per vendor, not per rule.** Three products from the same supplier
is one order in the real world.

## The rule that stops it duplicating

A rule must not order again while the last order is still coming. Before
planning anything, everything already on order — open RFQs and orders, and open
receipts — is pooled and **consumed** by the rules that need it.

Consumed, not merely subtracted, and the difference matters. Two rules for the
same product needing 45 and 20, with 30 already inbound to the first one's
shelf: those 30 units arrive once. They cover 30 of the first rule's 45, leaving
15 to order, and the second rule has nothing to draw on and orders its full 20.
A flat subtraction would take the same 30 off both and under-order by 30.

**The pool is keyed by destination, and rolls up the location tree** — the same
way on-hand does in ``reorder.py``, for the same reason. A receipt heading for
``WH/Stock/Bay 3`` satisfies a rule watching Bay 3 and a rule watching WH/Stock,
and does nothing at all for a rule watching some other bay. Pooling per product
alone lets a rule count stock that is on its way somewhere else, and then the
shelf it watches stays empty after the receipt lands.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from core.db import safe_commit

from .hooks import earmarked_purchase_lines
from .models import (
    PickingState,
    PickingTypeCode,
    StockMove,
    StockPicking,
    StockReorderRule,
)
from .schemas import (
    ReplenishmentOrder,
    ReplenishmentResult,
    ReplenishmentSkip,
)

_ZERO = Decimal("0")


def _not_found(label: str = "Reordering rule"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


# ── What is already coming ────────────────────────────────────────────────────


def inbound_by_product_location(
    db: Session, company_id: UUID, product_ids: set[UUID]
) -> dict[tuple[UUID, UUID], Decimal]:
    """Outstanding demand on every open receipt, per (product, destination).

    **Demand, not ``qty_done``.** A draft receipt has its done quantities
    pre-filled with the full demand (``_add_move``), so summing those would count
    the same goods twice on any line an operator has already touched downward.
    Demand is what was ordered and never changes.

    **Keyed by destination as well as product**, and that is load bearing for the
    same reason on-hand is keyed by both in ``reorder.py``: goods on their way to
    one bay do nothing for a rule watching another, and a rule that counted them
    would order nothing and then still be empty when the receipt landed.

    Open means draft or confirmed. A validated receipt has already landed and is
    in the on-hand figure; a cancelled one is not coming. A partially validated
    one splits, and its remainder lives on the backorder — which is itself an
    open receipt, so it is counted there and only there.

    **Purchase order lines count too** (2026-10-20), on RFQs and confirmed
    orders, while no receipt has been raised for them: ordered, not yet on its
    way into a receipt. Once Receive raises one, the goods are counted on that
    receipt instead; and a line whose receipt was validated short with the rest
    cancelled is not coming any more. A line with no shelf of its own lands on
    the receipt's default shelf.
    """
    if not product_ids:
        return {}

    earmarked = earmarked_purchase_lines(db, company_id)
    rows = (
        db.query(
            StockMove.product_id,
            StockMove.location_dest_id,
            func.coalesce(func.sum(StockMove.product_uom_qty), 0),
        )
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .filter(
            StockMove.company_id == company_id,
            StockMove.product_id.in_(product_ids),
            StockMove.state != PickingState.cancel,
            StockPicking.picking_type_code == PickingTypeCode.incoming,
            StockPicking.state.in_([PickingState.draft, PickingState.confirmed]),
            # Bought for an item request: held for it when it lands.
            *(
                or_(
                    StockMove.purchase_order_line_id.is_(None),
                    StockMove.purchase_order_line_id.not_in(lines),
                )
                for lines in earmarked
            ),
        )
        .group_by(StockMove.product_id, StockMove.location_dest_id)
        .all()
    )
    pool = {
        (product_id, dest_id): Decimal(str(total or 0))
        for product_id, dest_id, total in rows
    }
    for key, qty in _on_order(db, company_id, product_ids, earmarked).items():
        pool[key] = pool.get(key, _ZERO) + qty
    return pool


def _on_order(
    db: Session, company_id: UUID, product_ids: set[UUID], earmarked: list
) -> dict[tuple[UUID, UUID], Decimal]:
    """Quantities on RFQs and confirmed orders with no receipt raised yet, per
    (product, the shelf they will land on)."""
    # Imported locally: purchase is a peer module and this avoids an import cycle.
    from api.v1.purchase.models import (
        PurchaseOrder,
        PurchaseOrderLine,
        PurchaseOrderState,
    )

    receipt_raised = (
        db.query(StockMove.id)
        .filter(
            StockMove.purchase_order_line_id == PurchaseOrderLine.id,
            StockMove.state != PickingState.cancel,
        )
        .exists()
    )
    rows = (
        db.query(
            PurchaseOrderLine.product_id,
            PurchaseOrderLine.location_dest_id,
            func.coalesce(func.sum(PurchaseOrderLine.product_qty), 0),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
        .filter(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.state.in_(
                [
                    PurchaseOrderState.draft,
                    PurchaseOrderState.sent,
                    PurchaseOrderState.purchase,
                ]
            ),
            PurchaseOrderLine.product_id.in_(product_ids),
            ~receipt_raised,
            *(PurchaseOrderLine.id.not_in(lines) for lines in earmarked),
        )
        .group_by(PurchaseOrderLine.product_id, PurchaseOrderLine.location_dest_id)
        .all()
    )
    if not rows:
        return {}
    default_shelf = _default_receipt_shelf(db, company_id)
    out: dict[tuple[UUID, UUID], Decimal] = {}
    for product_id, dest_id, total in rows:
        shelf = dest_id or default_shelf
        if shelf is None:
            continue
        key = (product_id, shelf)
        out[key] = out.get(key, _ZERO) + Decimal(str(total or 0))
    return out


def _default_receipt_shelf(db: Session, company_id: UUID) -> UUID | None:
    """Where a receipt raised from an order lands when its line names no shelf."""
    from .pickings import _operation_type

    try:
        picking_type = _operation_type(db, company_id, PickingTypeCode.incoming, None)
    except HTTPException:
        return None
    return picking_type.default_location_dest_id


# ── Planning ──────────────────────────────────────────────────────────────────


def _plan(
    db: Session, company_id: UUID, rules: list[StockReorderRule]
) -> tuple[dict[UUID, list[dict]], list[ReplenishmentSkip]]:
    """Work out what to order from whom, ordering nothing.

    Returns lines grouped by vendor, plus every rule that was passed over and
    why. A skip is reported rather than dropped: "nothing happened" with no
    reason is the failure mode of every automatic ordering screen anyone has
    used.
    """
    from api.v1.products.services import select_seller

    # The SAME calculation the screen shows as Order. Recomputing it here would
    # let the button and the row it sits on disagree, which is the one thing a
    # replenishment screen must never do.
    from .reorder import _descendants, _responses

    rows = {row.id: row for row in _responses(db, company_id, rules)}

    subtree = _descendants(db, company_id)
    pool = inbound_by_product_location(
        db, company_id, {rule.product_id for rule in rules}
    )

    by_vendor: dict[UUID, list[dict]] = {}
    skipped: list[ReplenishmentSkip] = []

    # Deepest rule first. Where two rules overlap — one on WH/Stock and one on
    # the bay beneath it — the goods are physically arriving at the bay, so the
    # bay's rule has the better claim on them. Ordering the other way would let
    # the parent swallow stock its child is still short of.
    def depth(rule) -> int:
        return len(subtree.get(rule.location_id, ()))

    for rule in sorted(
        rules, key=lambda r: (depth(r), str(r.product_id), str(r.location_id))
    ):
        row = rows[rule.id]
        if not row.below_minimum or row.suggested_order_qty <= 0:
            continue

        needed = row.suggested_order_qty
        # Consume, don't subtract — see the module docstring. Only from
        # destinations this rule actually watches, and decremented as it goes so
        # an overlapping rule cannot spend the same units again.
        covered = _ZERO
        for loc_id in subtree.get(rule.location_id, {rule.location_id}):
            if covered >= needed:
                break
            key = (rule.product_id, loc_id)
            take = min(pool.get(key, _ZERO), needed - covered)
            if take <= 0:
                continue
            pool[key] = pool[key] - take
            covered += take
        to_order = needed - covered

        if to_order <= 0:
            skipped.append(
                ReplenishmentSkip(
                    rule_id=rule.id,
                    product_id=rule.product_id,
                    product_name=row.product_name,
                    location_name=row.location_name,
                    needed=needed,
                    already_inbound=covered,
                    reason="Already on order.",
                )
            )
            continue

        seller = select_seller(
            db,
            company_id,
            rule.product.product_tmpl_id,
            variant_id=rule.product_id,
            quantity=to_order,
        )
        if seller is None:
            # `select_seller` also filters on the vendor being active and on the
            # price's date window, so "no vendor" covers an expired price too.
            # Saying so beats raising a receipt at a price of zero.
            skipped.append(
                ReplenishmentSkip(
                    rule_id=rule.id,
                    product_id=rule.product_id,
                    product_name=row.product_name,
                    location_name=row.location_name,
                    needed=to_order,
                    already_inbound=covered,
                    reason=(
                        "No vendor for this product, or the vendor's price is "
                        "out of date. Add one on the product's Purchase tab."
                    ),
                )
            )
            continue

        refusal = _cannot_order(seller)
        if refusal:
            skipped.append(
                ReplenishmentSkip(
                    rule_id=rule.id,
                    product_id=rule.product_id,
                    product_name=row.product_name,
                    location_name=row.location_name,
                    needed=to_order,
                    already_inbound=covered,
                    reason=refusal,
                )
            )
            continue

        by_vendor.setdefault(seller.partner_id, []).append(
            {
                "product_id": rule.product_id,
                "product_name": row.product_name,
                "location_name": row.location_name,
                "qty": to_order,
                "price": Decimal(str(seller.price or 0)),
                "delay": seller.delay or 0,
                # Land the goods where the rule watches, not on the operation
                # type's default shelf — a rule for Bay 3 that refills WH/Stock
                # would stay below minimum after the receipt is validated.
                "location_dest_id": rule.location_id,
            }
        )

    return by_vendor, skipped


def _cannot_order(seller) -> str | None:
    """Why an RFQ cannot be raised at this vendor price, or None. Purchase
    refuses both, and one refusal would undo every other vendor's RFQ."""
    partner = seller.partner
    if partner is not None and not partner.is_vendor:
        return (
            f"{partner.name} is not marked as a vendor in Contacts. Tick Vendor "
            "on the contact, or pick another vendor on the product's Purchase tab."
        )
    if Decimal(str(seller.price or 0)) <= 0:
        return (
            "The vendor's price for this product is 0. Set the price on the "
            "product's Purchase tab."
        )
    return None


# ── Doing it ──────────────────────────────────────────────────────────────────


def replenish(
    db: Session,
    company_id: UUID,
    *,
    rule_ids: list[UUID] | None = None,
    created_by: UUID | None = None,
) -> ReplenishmentResult:
    """Raise one draft RFQ per vendor for everything below minimum.

    **One transaction for the whole action.** A failure on the third vendor
    must not leave the first two RFQs behind as orphans nobody asked for, so
    the orders are built and flushed, and committed once at the end. The note
    on each order, saying where it came from, follows the commit.
    """
    from api.v1.purchase import services as purchase_services
    from api.v1.purchase.schemas import PurchaseOrderCreate, PurchaseOrderLineCreate
    from core.validators import company_today

    query = db.query(StockReorderRule).filter_by(company_id=company_id)
    if rule_ids is not None:
        query = query.filter(StockReorderRule.id.in_(rule_ids))
    rules = query.all()

    if rule_ids is not None and len(rules) != len(set(rule_ids)):
        _not_found()

    by_vendor, skipped = _plan(db, company_id, rules)

    today = company_today(db, company_id)
    raised = []
    for vendor_id, lines in by_vendor.items():
        # Expected when the slowest line's vendor lead time says, as Odoo did.
        delay = max((line["delay"] for line in lines), default=0)
        order = purchase_services.insert_purchase_order(
            db,
            company_id,
            PurchaseOrderCreate(
                vendor_id=vendor_id,
                date_order=today.isoformat(),
                date_planned=(
                    (today + timedelta(days=delay)).isoformat() if delay > 0 else None
                ),
                lines=[
                    PurchaseOrderLineCreate(
                        product_id=line["product_id"],
                        # The order form will not save a line without one.
                        description=line["product_name"],
                        product_qty=line["qty"],
                        price_unit=line["price"],
                        # Land the goods where the rule watches, not on the
                        # receipt's default shelf — a rule for Bay 3 that
                        # refilled WH/Stock would stay below minimum after the
                        # receipt is validated.
                        location_dest_id=line["location_dest_id"],
                    )
                    for line in lines
                ],
            ),
            buyer_id=created_by,
        )
        raised.append((order, lines))

    orders = [
        ReplenishmentOrder(
            id=order.id,
            name=order.name,
            vendor_id=order.vendor_id,
            vendor_name=order.vendor.name if order.vendor else None,
            line_count=len(lines),
            total_qty=sum((line["qty"] for line in lines), _ZERO),
        )
        for order, lines in raised
    ]
    safe_commit(db)
    for result, (_, lines) in zip(orders, raised, strict=True):
        _note_origin(db, company_id, result.id, lines, created_by)
    return ReplenishmentResult(orders=orders, skipped=skipped)


def _note_origin(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    lines: list[dict],
    author_id: UUID | None,
) -> None:
    """Say on the order's Audit Trail that Replenish raised it, and for what:
    an order has no source-document field, and a buyer should not have to
    guess why an RFQ appeared."""
    from api.v1.chatter import services as chatter_services
    from api.v1.chatter.models import MessageType
    from api.v1.chatter.schemas import MessageCreate

    def qty(value: Decimal) -> str:
        return f"{value.normalize():f}"

    what = "; ".join(
        f"{qty(line['qty'])} × {line['product_name']}"
        + (f" for {line['location_name']}" if line["location_name"] else "")
        for line in lines
    )
    chatter_services.post_message(
        db,
        res_model="purchase.order",
        res_id=order_id,
        company_id=company_id,
        author_id=author_id,
        data=MessageCreate(
            body=f"Raised by Replenish (Inventory → Reordering Rules): {what}.",
            is_internal=True,
            message_type=MessageType.note,
        ),
        auto_follow=False,
    )
