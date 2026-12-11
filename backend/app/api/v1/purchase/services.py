"""Purchase module business logic — RFQ/PO workflow."""

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Tax, TaxType
from api.v1.partners.models import Partner
from api.v1.products.models import ProductSupplier
from api.v1.sequences import services as sequences_services
from core.crud import bulk_delete
from core.db import safe_commit
from core.tax_utils import compute_line_taxes

from . import audit
from .models import (
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderState,
)
from .schemas import (
    PurchaseBillCreate,
    PurchaseBillResponse,
    PurchaseOrderCreate,
    PurchaseOrderLineCreate,
    PurchaseOrderLineResponse,
    PurchaseOrderResponse,
    PurchaseOrderUpdate,
    PurchaseReceiptCreate,
    PurchaseReceiptResponse,
    RelatedBill,
    RelatedReceipt,
    TaxSummary,
)


def _recompute_amounts(order: PurchaseOrder) -> None:
    """Recompute total/tax amounts from lines."""
    order.amount_untaxed = sum(
        (Decimal(str(line.price_subtotal)) for line in order.lines),
        Decimal("0"),
    )
    order.amount_tax = sum(
        (Decimal(str(line.price_tax)) for line in order.lines),
        Decimal("0"),
    )
    order.amount_total = order.amount_untaxed + order.amount_tax


def _resolve_taxes(db: Session, company_id: UUID, tax_ids: list[UUID]) -> list[Tax]:
    """Load taxes by id, rejecting unknown ones or those not usable on purchases."""
    if not tax_ids:
        return []
    taxes = (
        db.query(Tax)
        .filter(Tax.company_id == company_id, Tax.id.in_(set(tax_ids)))
        .all()
    )
    found = {tax.id for tax in taxes}
    missing = set(tax_ids) - found
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown tax: {', '.join(str(m) for m in sorted(missing, key=str))}",
        )
    wrong_scope = [t.name for t in taxes if t.type_tax_use == TaxType.sale]
    if wrong_scope:
        raise HTTPException(
            status_code=422,
            detail=f"Not a purchase tax: {', '.join(sorted(wrong_scope))}",
        )
    return taxes


def _apply_line_amounts(line: PurchaseOrderLine) -> None:
    """Recompute a line's subtotal/tax/total from its quantity, price and taxes."""
    subtotal, tax, total = compute_line_taxes(
        line.taxes,
        Decimal(str(line.product_qty)),
        Decimal(str(line.price_unit)),
    )
    line.price_subtotal = subtotal
    line.price_tax = tax
    line.price_total = total


def _qty_received_map(db: Session, order_id: UUID) -> dict[UUID, Decimal]:
    """Received qty per PO line — SUM(StockMoveLine.qty_done) over *done* moves,
    less what went back to the vendor.

    A vendor return carries the PO line it reverses (pickings.create_return,
    2026-10-19), so goods sent back stop counting as received: the order reads
    what is actually here, Receive offers the replacement, and a bill can no
    longer be raised for goods the vendor has back."""
    # Imported locally: inventory is a peer module and this avoids an import cycle.
    from api.v1.inventory.models import (
        PickingState,
        PickingTypeCode,
        StockMove,
        StockMoveLine,
        StockPicking,
    )

    signed = case(
        (
            StockPicking.picking_type_code == PickingTypeCode.outgoing,
            -StockMoveLine.qty_done,
        ),
        else_=StockMoveLine.qty_done,
    )
    rows = (
        db.query(StockMove.purchase_order_line_id, func.sum(signed))
        .join(StockMoveLine, StockMoveLine.move_id == StockMove.id)
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .join(
            PurchaseOrderLine,
            PurchaseOrderLine.id == StockMove.purchase_order_line_id,
        )
        .filter(
            PurchaseOrderLine.order_id == order_id,
            StockMove.state == PickingState.done,
        )
        .group_by(StockMove.purchase_order_line_id)
        .all()
    )
    return {line_id: Decimal(str(total or 0)) for line_id, total in rows}


def _qty_on_open_receipts_map(db: Session, order_id: UUID) -> dict[UUID, Decimal]:
    """Qty per PO line already committed to a receipt that hasn't landed yet.

    Counted as demand (``product_uom_qty``) on moves that are neither done nor
    cancelled. Without this, raising a receipt and then pressing Receive again
    would create a second picking for the same quantity, because
    ``_qty_received_map`` only counts moves in state ``done``. Incoming only:
    a return still being packed is not goods on their way in.
    """
    from api.v1.inventory.models import (
        PickingState,
        PickingTypeCode,
        StockMove,
        StockPicking,
    )

    rows = (
        db.query(
            StockMove.purchase_order_line_id,
            func.sum(StockMove.product_uom_qty),
        )
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .join(
            PurchaseOrderLine,
            PurchaseOrderLine.id == StockMove.purchase_order_line_id,
        )
        .filter(
            PurchaseOrderLine.order_id == order_id,
            StockPicking.picking_type_code == PickingTypeCode.incoming,
            StockMove.state.notin_([PickingState.done, PickingState.cancel]),
        )
        .group_by(StockMove.purchase_order_line_id)
        .all()
    )
    return {line_id: Decimal(str(total or 0)) for line_id, total in rows}


def _qty_billed_map(db: Session, order_id: UUID) -> dict[UUID, Decimal]:
    """Billed qty per PO line — SUM(InvoiceLine.quantity) over live bills.

    A fully-reversed bill is ``reversed``; a voided one (Reset to Draft then
    Cancel, or Cancel directly) is ``cancelled``. Neither counts as billed.
    """
    from api.v1.accounting.models import Invoice, InvoiceLine, InvoiceStatus

    rows = (
        db.query(
            InvoiceLine.purchase_order_line_id,
            func.sum(InvoiceLine.quantity),
        )
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .join(
            PurchaseOrderLine,
            PurchaseOrderLine.id == InvoiceLine.purchase_order_line_id,
        )
        .filter(
            PurchaseOrderLine.order_id == order_id,
            Invoice.status.notin_([InvoiceStatus.reversed, InvoiceStatus.cancelled]),
        )
        .group_by(InvoiceLine.purchase_order_line_id)
        .all()
    )
    return {line_id: Decimal(str(total or 0)) for line_id, total in rows}


def _default_price_from_supplier(
    db: Session,
    company_id: UUID,
    vendor_id: UUID,
    product_id: UUID | None,
) -> Decimal | None:
    """Look up vendor's price for a product from ProductSupplier."""
    if not product_id:
        return None
    supplier = (
        db.query(ProductSupplier)
        .filter(
            ProductSupplier.company_id == company_id,
            ProductSupplier.partner_id == vendor_id,
            ProductSupplier.product_id == product_id,
        )
        .order_by(ProductSupplier.sequence, ProductSupplier.min_qty.desc())
        .first()
    )
    return Decimal(str(supplier.price)) if supplier else None


def _resolve_price_unit(
    db: Session,
    company_id: UUID,
    vendor_id: UUID,
    line_data,
) -> Decimal:
    """The line's unit price: what was supplied, else the vendor's price.

    Never returns zero. When no price was given and the vendor has no price on
    file for the product, that is refused rather than saved at zero — a
    zero-price purchase line is almost always a data-entry slip, and it silently
    understates the order total.
    """
    if line_data.price_unit is not None:
        return Decimal(str(line_data.price_unit))

    from_supplier = _default_price_from_supplier(
        db, company_id, vendor_id, line_data.product_id
    )
    if from_supplier is not None and from_supplier > 0:
        return from_supplier

    label = line_data.description or "this line"
    raise HTTPException(
        status_code=422,
        detail=(
            f"Unit price is required for {label!r}: no vendor price is on file "
            "for this product, and a purchase line cannot be priced at zero."
        ),
    )


def _product_display_name(line: PurchaseOrderLine) -> str | None:
    """Variant name as the products module renders it — template plus attributes.

    Reuses products' own helper rather than re-deriving it here, so a variant
    reads the same on a PO as it does everywhere else. Imported locally: products
    is a peer module and this avoids an import cycle.
    """
    if not line.product:
        return None
    from api.v1.products.services import _variant_display_name

    return _variant_display_name(line.product.template, line.product)


def _vendor_code_for(
    db: Session, company_id: UUID, vendor_id: UUID | None, product_id: UUID | None
) -> str | None:
    """What the vendor calls the product: the code on the product's vendor line
    for this vendor (a variant's own line first, then the product's; a contact
    matches through its company), or None when they have none for it.
    Imported locally: products is a peer module and this avoids an import
    cycle."""
    if vendor_id is None or product_id is None:
        return None
    from api.v1.products.models import ProductVariant
    from api.v1.products.services import _seller_alias

    variant = (
        db.query(ProductVariant).filter_by(id=product_id, company_id=company_id).first()
    )
    if variant is None:
        return None
    alias = _seller_alias(
        db, company_id, variant.product_tmpl_id, variant.id, vendor_id
    )
    return (alias.product_code or None) if alias is not None else None


def _shown_vendor_code(
    db: Session, order: PurchaseOrder, line: PurchaseOrderLine
) -> str | None:
    """The vendor's code for a line, as the RFQ shows and prints it.

    While the RFQ is a draft it follows the product, so a code added to (or
    changed on) the product's vendor line after the line was made still
    reaches the RFQ. From Send or Confirm the stored code is what the vendor
    got, and it stays. A draft line keeps its stored code when the product has
    none for this vendor (one typed on a Supply request)."""
    if order.state != PurchaseOrderState.draft:
        return line.vendor_code
    return (
        _vendor_code_for(db, order.company_id, order.vendor_id, line.product_id)
        or line.vendor_code
    )


def _freeze_vendor_codes(db: Session, order: PurchaseOrder) -> None:
    """Store what the draft shows: called on Send and Confirm, the moments the
    vendor gets the RFQ/PO."""
    for line in order.lines:
        line.vendor_code = _shown_vendor_code(db, order, line)


def _build_line_response(
    line: PurchaseOrderLine, qty_maps: dict, vendor_code: str | None
) -> PurchaseOrderLineResponse:
    """Build a PurchaseOrderLineResponse, injecting computed qty_received/qty_billed."""
    return PurchaseOrderLineResponse(
        id=line.id,
        sequence=line.sequence,
        product_id=line.product_id,
        product_name=_product_display_name(line),
        description=line.description,
        vendor_code=vendor_code,
        product_qty=line.product_qty,
        price_unit=line.price_unit,
        price_subtotal=line.price_subtotal,
        price_tax=line.price_tax,
        price_total=line.price_total,
        taxes=[
            TaxSummary(id=tax.id, name=tax.name, amount=tax.amount)
            for tax in line.taxes
        ],
        qty_received=qty_maps["received"].get(line.id, Decimal("0")),
        qty_billed=qty_maps["billed"].get(line.id, Decimal("0")),
        location_dest_id=line.location_dest_id,
    )


def _new_line(
    db: Session,
    company_id: UUID,
    vendor_id: UUID,
    line_data: PurchaseOrderLineCreate,
    sequence: int,
) -> PurchaseOrderLine:
    """A line as the order form, Supply and Replenish all build it."""
    if line_data.location_dest_id is not None:
        # Imported locally: inventory is a peer module and this avoids an import cycle.
        from api.v1.inventory.pickings import _resolve_internal_location

        _resolve_internal_location(db, company_id, line_data.location_dest_id)
    line = PurchaseOrderLine(
        company_id=company_id,
        sequence=sequence,
        product_id=line_data.product_id,
        description=line_data.description,
        vendor_code=(line_data.vendor_code or "").strip()
        or _vendor_code_for(db, company_id, vendor_id, line_data.product_id),
        product_qty=line_data.product_qty,
        price_unit=_resolve_price_unit(db, company_id, vendor_id, line_data),
        product_uom_id=line_data.product_uom_id,
        location_dest_id=line_data.location_dest_id,
    )
    line.taxes = _resolve_taxes(db, company_id, line_data.tax_ids)
    _apply_line_amounts(line)
    return line


def _buyer_display_name(order: PurchaseOrder) -> str | None:
    """Human-readable name for the purchase representative."""
    if not order.buyer:
        return None
    profile = order.buyer.profile
    return (profile.full_name if profile else None) or order.buyer.email


def _open_receipt(db: Session, order_id: UUID):
    """The order's receipt still waiting to be validated, if any.

    Receive is refused only while one is open (2026-10-20). Once everything
    raised is done, Receive raises the next receipt for whatever is still owed
    — what was ordered, less what is in net of returns, less what an open
    receipt already expects (`_receivable_lines`) — so goods sent back to the
    vendor can be received again when the replacement arrives. Before that a
    receipt was terminal; with hand-made receipts now refused a PO number
    (inventory pickings), a return would have left no way to receive the
    replacement against the order at all.
    """
    from api.v1.inventory.models import PickingState, StockPicking

    return (
        db.query(StockPicking)
        .filter(
            StockPicking.purchase_order_id == order_id,
            StockPicking.state.notin_([PickingState.done, PickingState.cancel]),
        )
        .first()
    )


def _live_receipt(db: Session, order_id: UUID):
    """The order's non-cancelled receipt, if it has one — the open one first.

    A PO is received through one receipt and, when that falls short, its
    backorders, which carry the order too. Cancelled pickings don't count — a
    receipt raised by mistake and cancelled must not block the order forever.
    Used to keep reset and cancel from stranding received goods; whether a new
    receipt may be raised is `_open_receipt`'s question.
    """
    from api.v1.inventory.models import PickingState, StockPicking

    return (
        db.query(StockPicking)
        .filter(
            StockPicking.purchase_order_id == order_id,
            StockPicking.state != PickingState.cancel,
        )
        .order_by(
            (StockPicking.state == PickingState.done).asc(),
            StockPicking.created_at.desc(),
        )
        .first()
    )


def _live_bill(db: Session, order_id: UUID):
    """The order's one non-reversed, non-cancelled bill, if it has one.

    A PO carries at most one live bill (``uq_invoices_one_live_per_po``,
    which excludes the same two statuses) — reversed and cancelled bills
    don't count, freeing the order to be billed again.
    """
    from api.v1.accounting.models import Invoice, InvoiceStatus

    return (
        db.query(Invoice)
        .filter(
            Invoice.purchase_order_id == order_id,
            Invoice.status.notin_([InvoiceStatus.reversed, InvoiceStatus.cancelled]),
        )
        .first()
    )


def _assert_no_live_documents(db: Session, order: PurchaseOrder, action: str) -> None:
    """Refuse a state change that would strand a receipt or a bill.

    Draft state unlocks line editing, and ``update_purchase_order`` replaces the
    line set wholesale. Because ``StockMove.purchase_order_line_id`` and
    ``InvoiceLine.purchase_order_line_id`` are both ON DELETE SET NULL, that
    silently detaches every receipt and bill line from the order: the documents
    still point at the header, so the order looks intact, while qty_received and
    qty_billed both fall back to zero. Received stock then appears un-received
    and could be received again.

    Cancelled pickings and reversed bills are ignored — they commit nothing, and
    they are the escape hatch for the one-document-per-order rule.
    """
    receipt = _live_receipt(db, order.id)
    if receipt is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot {action}: this order has a receipt ({receipt.name}). "
                "Cancel the receipt first."
            ),
        )
    bill = _live_bill(db, order.id)
    if bill is not None:
        ref = bill.number if bill.number != "/" else "draft"
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot {action}: this order has a bill ({ref}). "
                "Reverse or delete the bill first."
            ),
        )


def _related_receipts(db: Session, order_id: UUID) -> list[RelatedReceipt]:
    """Incoming pickings raised from this order and the returns of them to the
    vendor, newest first. A return carries no `purchase_order_id` (only its
    lines carry the order's lines), so it is found through `return_of_id`."""
    from sqlalchemy import or_, select

    from api.v1.inventory.models import StockPicking

    receipt_ids = select(StockPicking.id).where(
        StockPicking.purchase_order_id == order_id
    )
    rows = (
        db.query(StockPicking)
        .filter(
            or_(
                StockPicking.purchase_order_id == order_id,
                StockPicking.return_of_id.in_(receipt_ids),
            )
        )
        .order_by(StockPicking.created_at.desc())
        .all()
    )
    return [
        RelatedReceipt(
            id=p.id,
            name=p.name,
            state=p.state.value,
            scheduled_date=p.scheduled_date.isoformat() if p.scheduled_date else None,
            is_return=p.purchase_order_id is None,
        )
        for p in rows
    ]


def _related_bills(db: Session, order_id: UUID) -> list[RelatedBill]:
    """Vendor bills raised from this order, newest first."""
    from api.v1.accounting.models import Invoice

    rows = (
        db.query(Invoice)
        .filter(Invoice.purchase_order_id == order_id)
        .order_by(Invoice.created_at.desc())
        .all()
    )
    return [
        RelatedBill(
            id=b.id,
            number=b.number,
            status=b.status.value,
            date=b.date.isoformat() if b.date else None,
            amount_total=b.amount_total,
        )
        for b in rows
    ]


def _build_order_response(order: PurchaseOrder, db: Session) -> PurchaseOrderResponse:
    """Build a PurchaseOrderResponse with computed rollups."""
    qty_maps = {
        "received": _qty_received_map(db, order.id),
        "billed": _qty_billed_map(db, order.id),
    }
    confirmed = order.state in (PurchaseOrderState.purchase, PurchaseOrderState.done)
    # One lookup each, reused by the four can_* flags below.
    has_receipt = _live_receipt(db, order.id) is not None
    receipt_open = _open_receipt(db, order.id) is not None
    has_bill = _live_bill(db, order.id) is not None
    stranding = has_receipt or has_bill
    return PurchaseOrderResponse(
        id=order.id,
        name=order.name,
        state=order.state,
        vendor_id=order.vendor_id,
        vendor_name=order.vendor.name if order.vendor else None,
        buyer_id=order.buyer_id,
        buyer_name=_buyer_display_name(order),
        date_order=order.date_order.isoformat(),
        date_planned=order.date_planned.isoformat() if order.date_planned else None,
        currency=order.currency,
        amount_untaxed=order.amount_untaxed,
        amount_tax=order.amount_tax,
        amount_total=order.amount_total,
        note=order.note,
        lines=[
            _build_line_response(line, qty_maps, _shown_vendor_code(db, order, line))
            for line in order.lines
        ],
        receipts=_related_receipts(db, order.id),
        bills=_related_bills(db, order.id),
        # Mirrors the guards in create_receipt_from_po / create_bill_from_po:
        # confirmed, no live document already, and something left to do. For a
        # receipt, "live" is one still open: once all are done, the rest of the
        # order (a return's replacement, say) is received on a new one.
        can_receive=confirmed
        and not receipt_open
        and bool(
            _receivable_lines(
                order,
                qty_maps["received"],
                None,
                _qty_on_open_receipts_map(db, order.id),
            )
        ),
        can_bill=confirmed
        and not has_bill
        and bool(_billable_lines(order, qty_maps["billed"], None)),
        # Mirrors _assert_no_live_documents plus each action's own state rule.
        can_reset=order.state != PurchaseOrderState.draft and not stranding,
        can_cancel=order.state != PurchaseOrderState.cancel and not stranding,
    )


# ── CRUD ──────────────────────────────────────────────────────────────────────────


#: Sortable columns for `list_purchase_orders`, keyed by the frontend's field
#: name. A `sort` value of `"-name"` means descending; an unrecognized key
#: falls back to the default (`created_at`), matching `chem_inventory`'s own
#: convention (`chem_inventory/services.py::CHEMICAL_SORT_COLUMNS`). Plain
#: columns only — no vendor-name sort without always joining `Partner`.
PURCHASE_ORDER_SORT_COLUMNS = {
    "name": PurchaseOrder.name,
    "state": PurchaseOrder.state,
    "date_order": PurchaseOrder.date_order,
    "date_planned": PurchaseOrder.date_planned,
    "amount_total": PurchaseOrder.amount_total,
    "created_at": PurchaseOrder.created_at,
}


def list_purchase_orders(
    db: Session,
    company_id: UUID,
    state: list[PurchaseOrderState] | None = None,
    vendor_id: UUID | None = None,
    search: str | None = None,
    sort: str | None = None,
) -> list[PurchaseOrder]:
    """List purchase orders with optional filters."""
    query = db.query(PurchaseOrder).filter_by(company_id=company_id)
    if state:
        query = query.filter(PurchaseOrder.state.in_(state))
    if vendor_id:
        query = query.filter_by(vendor_id=vendor_id)
    if search:
        query = query.filter(
            (PurchaseOrder.name.ilike(f"%{search}%"))
            | (Partner.name.ilike(f"%{search}%"))
        ).join(Partner, PurchaseOrder.vendor_id == Partner.id)

    if sort:
        key = sort.lstrip("-")
        column = PURCHASE_ORDER_SORT_COLUMNS.get(key, PurchaseOrder.created_at)
        direction = column.desc() if sort.startswith("-") else column.asc()
        # `PurchaseOrder.id` is the deterministic tie-breaker: without one,
        # two rows sharing a sort value can swap positions across a page
        # boundary, duplicating or hiding a row.
        query = query.order_by(direction.nulls_last(), PurchaseOrder.id)
    else:
        query = query.order_by(PurchaseOrder.created_at.desc())

    return query.all()


def _guard_order_dates(
    date_order: date_type | None, date_planned: date_type | None
) -> None:
    """The order can't be raised after the delivery it's planning for.

    Lives here rather than on the schema because a PATCH may carry either
    date alone, so the rule has to see the values the order will actually end
    up with. Clearing the planned date entirely is allowed — only an order
    that has one is constrained.
    """
    if date_order is None or date_planned is None:
        return
    if date_planned < date_order:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Planned delivery ({date_planned}) cannot be earlier than the "
                f"order date ({date_order})."
            ),
        )


def insert_purchase_order(
    db: Session,
    company_id: UUID,
    data: PurchaseOrderCreate,
    buyer_id: UUID | None = None,
) -> PurchaseOrder:
    """Everything creating an RFQ does, short of committing — so a caller that
    raises several (Replenish, one per vendor) can make them one transaction."""
    # Validate vendor is marked as a vendor
    vendor = (
        db.query(Partner).filter_by(id=data.vendor_id, company_id=company_id).first()
    )
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    if not vendor.is_vendor:
        raise HTTPException(status_code=422, detail="Partner is not marked as a vendor")

    parsed_date_order = date_type.fromisoformat(data.date_order)
    parsed_date_planned = (
        date_type.fromisoformat(data.date_planned) if data.date_planned else None
    )
    _guard_order_dates(parsed_date_order, parsed_date_planned)

    # Numbered on save, not on confirm, so a saved RFQ has a real reference to
    # quote to the vendor. Drawn after validation above: the sequence is no_gap,
    # so a rollback here returns the number rather than burning it.
    draw = sequences_services.next_by_code(
        db, company_id, "po", draw_date=parsed_date_order
    )
    if draw is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "No sequence configured for purchase orders. "
                "Please configure PO numbering in settings."
            ),
        )

    order = PurchaseOrder(
        company_id=company_id,
        name=draw.formatted,
        state=PurchaseOrderState.draft,
        vendor_id=data.vendor_id,
        buyer_id=buyer_id,
        date_order=parsed_date_order,
        date_planned=parsed_date_planned,
        currency=data.currency or "USD",
        note=data.note,
    )
    db.add(order)
    db.flush()

    for i, line_data in enumerate(data.lines):
        order.lines.append(_new_line(db, company_id, data.vendor_id, line_data, i))

    _recompute_amounts(order)
    db.flush()
    audit.order_created(db, order)
    return order


def create_purchase_order(
    db: Session,
    company_id: UUID,
    data: PurchaseOrderCreate,
    buyer_id: UUID | None = None,
) -> PurchaseOrderResponse:
    """Create a new purchase order in draft state."""
    order = insert_purchase_order(db, company_id, data, buyer_id)
    safe_commit(db)
    # Refresh and reload vendor relationship
    db.expire(order)
    order = db.query(PurchaseOrder).filter_by(id=order.id).first()
    return _build_order_response(order, db)


def get_purchase_order(
    db: Session,
    company_id: UUID,
    order_id: UUID,
) -> PurchaseOrderResponse:
    """Fetch a single purchase order."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return _build_order_response(order, db)


def update_purchase_order(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    data: PurchaseOrderUpdate,
) -> PurchaseOrderResponse:
    """Update a purchase order (draft/sent only)."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.draft, PurchaseOrderState.sent):
        raise HTTPException(
            status_code=409, detail="Only draft/sent orders can be updated"
        )

    # Validate before mutating, so a bad vendor never lands on the order.
    if data.vendor_id:
        vendor = (
            db.query(Partner)
            .filter_by(id=data.vendor_id, company_id=company_id)
            .first()
        )
        if not vendor or not vendor.is_vendor:
            raise HTTPException(status_code=422, detail="Invalid vendor")

    update_data = data.model_dump(exclude_unset=True)
    replace_lines = "lines" in update_data
    update_data.pop("lines", None)

    # A PATCH may carry either date alone (or neither), so the guard has to
    # see the values the order will actually end up with, not just what was
    # sent — otherwise moving the order date past an untouched planned date
    # would sail through unnoticed.
    next_date_order = (
        date_type.fromisoformat(update_data["date_order"])
        if update_data.get("date_order")
        else order.date_order
    )
    if "date_planned" in update_data:
        next_date_planned = (
            date_type.fromisoformat(update_data["date_planned"])
            if update_data["date_planned"]
            else None
        )
    else:
        next_date_planned = order.date_planned
    _guard_order_dates(next_date_order, next_date_planned)

    for field, value in update_data.items():
        if field in ("date_order", "date_planned") and value:
            value = date_type.fromisoformat(value)
        setattr(order, field, value)

    # Another vendor has its own codes for the same products (lines replaced
    # below get theirs in _new_line).
    if "vendor_id" in update_data and not replace_lines:
        for line in order.lines:
            line.vendor_code = _vendor_code_for(
                db, company_id, order.vendor_id, line.product_id
            )

    if replace_lines:
        vendor_id = data.vendor_id or order.vendor_id
        before = [audit.line_snapshot(line) for line in order.lines]
        # delete-orphan cascade removes the old rows
        order.lines.clear()
        for i, line_data in enumerate(data.lines or []):
            order.lines.append(_new_line(db, company_id, vendor_id, line_data, i))

        _recompute_amounts(order)
        db.flush()
        audit.lines_replaced(db, order, before)

    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order, db)


def delete_purchase_order(
    db: Session,
    company_id: UUID,
    order_id: UUID,
) -> None:
    """Delete a purchase order (draft only)."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state != PurchaseOrderState.draft:
        raise HTTPException(status_code=409, detail="Only draft orders can be deleted")
    db.delete(order)
    safe_commit(db)


def bulk_delete_purchase_orders(
    db: Session,
    company_id: UUID,
    ids: list[UUID],
) -> int:
    """Delete several purchase orders, refusing unless every one is draft.

    ``core.bulk_delete`` scopes by id + company only, so calling it directly
    would bypass the draft-only rule that ``delete_purchase_order`` enforces.
    Confirmed orders must be reset to draft first.
    """
    if not ids:
        return 0

    orders = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id.in_(ids), PurchaseOrder.company_id == company_id)
        .all()
    )
    blocked = [o for o in orders if o.state != PurchaseOrderState.draft]
    if blocked:
        names = ", ".join(sorted(o.name or str(o.id) for o in blocked))
        raise HTTPException(
            status_code=409,
            detail=(f"Only draft orders can be deleted. Reset to draft first: {names}"),
        )

    return bulk_delete(db, PurchaseOrder, [o.id for o in orders], company_id=company_id)


def add_purchase_order_line(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    data: PurchaseOrderLineCreate,
) -> PurchaseOrderLineResponse:
    """Add a line to a purchase order."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.draft, PurchaseOrderState.sent):
        raise HTTPException(
            status_code=409, detail="Cannot add lines to confirmed orders"
        )

    sequence = max((line.sequence for line in order.lines), default=-1) + 1
    line = _new_line(db, company_id, order.vendor_id, data, sequence)
    order.lines.append(line)

    _recompute_amounts(order)
    db.flush()
    audit.line_added(db, line)
    safe_commit(db)
    db.refresh(line)

    qty_maps = {
        "received": _qty_received_map(db, order_id),
        "billed": _qty_billed_map(db, order_id),
    }
    return _build_line_response(line, qty_maps, _shown_vendor_code(db, order, line))


def update_purchase_order_line(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    line_id: UUID,
    data: PurchaseOrderLineCreate,
) -> PurchaseOrderLineResponse:
    """Update a purchase order line."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.draft, PurchaseOrderState.sent):
        raise HTTPException(
            status_code=409, detail="Cannot edit lines in confirmed orders"
        )

    line = db.query(PurchaseOrderLine).filter_by(id=line_id, order_id=order_id).first()
    if not line:
        raise HTTPException(status_code=404, detail="Line not found")

    before = audit.line_snapshot(line)
    update_data = data.model_dump(exclude_unset=True)
    # `tax_ids` maps to the `taxes` relationship, not a column — omit to keep as-is.
    replace_taxes = "tax_ids" in update_data
    update_data.pop("tax_ids", None)
    # `price_unit=None` means "re-derive from the vendor", not "write NULL" —
    # the column is NOT NULL. Resolve it instead of letting setattr through.
    if "price_unit" in update_data and update_data["price_unit"] is None:
        update_data["price_unit"] = _resolve_price_unit(
            db, company_id, order.vendor_id, data
        )

    # A different product is a different vendor code (unless one was sent).
    if "product_id" in update_data and "vendor_code" not in update_data:
        update_data["vendor_code"] = _vendor_code_for(
            db, company_id, order.vendor_id, update_data["product_id"]
        )
    for field, value in update_data.items():
        setattr(line, field, value)

    if replace_taxes:
        line.taxes = _resolve_taxes(db, company_id, data.tax_ids)

    _apply_line_amounts(line)

    _recompute_amounts(order)
    db.flush()
    db.expire(line, ["product"])
    audit.line_changed(db, before, line)
    safe_commit(db)
    db.refresh(line)

    qty_maps = {
        "received": _qty_received_map(db, order_id),
        "billed": _qty_billed_map(db, order_id),
    }
    return _build_line_response(line, qty_maps, _shown_vendor_code(db, order, line))


def delete_purchase_order_line(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    line_id: UUID,
) -> None:
    """Delete a purchase order line."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.draft, PurchaseOrderState.sent):
        raise HTTPException(
            status_code=409, detail="Cannot delete lines from confirmed orders"
        )

    line = db.query(PurchaseOrderLine).filter_by(id=line_id, order_id=order_id).first()
    if not line:
        raise HTTPException(status_code=404, detail="Line not found")

    audit.line_removed(db, line)
    order.lines.remove(line)  # delete-orphan cascade issues the DELETE
    _recompute_amounts(order)
    safe_commit(db)


# ── State transitions ──────────────────────────────────────────────────────────────


def send_rfq(
    db: Session,
    company_id: UUID,
    order_id: UUID,
) -> PurchaseOrderResponse:
    """Transition RFQ from draft to sent."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state != PurchaseOrderState.draft:
        raise HTTPException(status_code=409, detail="Only draft RFQs can be sent")
    if not order.lines:
        raise HTTPException(status_code=422, detail="Cannot send an RFQ without lines")

    _freeze_vendor_codes(db, order)
    order.state = PurchaseOrderState.sent
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order, db)


def confirm_purchase_order(
    db: Session,
    company_id: UUID,
    order_id: UUID,
) -> PurchaseOrderResponse:
    """Confirm an RFQ/order (draft or sent → purchase), assigning the PO number."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.draft, PurchaseOrderState.sent):
        raise HTTPException(
            status_code=409, detail="Only draft/sent orders can be confirmed"
        )
    if not order.lines:
        raise HTTPException(
            status_code=422, detail="Cannot confirm an order without lines"
        )
    if order.amount_total <= 0:
        raise HTTPException(status_code=422, detail="Order total must be > 0")
    # Orders are numbered on save now, so this only catches rows created before
    # that change — or any that somehow reached confirm unnumbered.
    if not order.name:
        draw = sequences_services.next_by_code(
            db, company_id, "po", draw_date=order.date_order
        )
        if draw is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    "No sequence configured for purchase orders. "
                    "Please configure PO numbering in settings."
                ),
            )
        order.name = draw.formatted
    _freeze_vendor_codes(db, order)
    order.state = PurchaseOrderState.purchase
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order, db)


def cancel_purchase_order(
    db: Session,
    company_id: UUID,
    order_id: UUID,
) -> PurchaseOrderResponse:
    """Cancel a purchase order."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state == PurchaseOrderState.cancel:
        raise HTTPException(status_code=409, detail="Order is already cancelled")
    _assert_no_live_documents(db, order, "cancel this order")

    order.state = PurchaseOrderState.cancel
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order, db)


def reset_to_draft_purchase_order(
    db: Session,
    company_id: UUID,
    order_id: UUID,
) -> PurchaseOrderResponse:
    """Reset a purchase order to draft."""
    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state == PurchaseOrderState.draft:
        raise HTTPException(status_code=409, detail="Order is already in draft")
    _assert_no_live_documents(db, order, "reset to draft")

    order.state = PurchaseOrderState.draft
    # order.name = None
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order, db)


# ── Inventory integration (step 3) ─────────────────────────────────────────────────


def _receivable_lines(
    order: PurchaseOrder,
    received: dict[UUID, Decimal],
    line_ids: list[UUID] | None,
    pending: dict[UUID, Decimal] | None = None,
) -> list[tuple[PurchaseOrderLine, Decimal]]:
    """PO lines with stock left to receive, paired with the outstanding qty.

    Outstanding subtracts both what has landed (``received``) and what is
    already committed to an open receipt (``pending``) — otherwise pressing
    Receive twice would raise two pickings for the same goods.

    Lines without a product are description/service lines — they never move
    stock, so they are skipped rather than silently receiving zero.
    """
    selected = set(line_ids) if line_ids else None
    pending = pending or {}
    out: list[tuple[PurchaseOrderLine, Decimal]] = []
    for line in order.lines:
        if line.product_id is None:
            continue
        if selected is not None and line.id not in selected:
            continue
        remaining = (
            Decimal(str(line.product_qty))
            - received.get(line.id, Decimal("0"))
            - pending.get(line.id, Decimal("0"))
        )
        if remaining > 0:
            out.append((line, remaining))
    return out


def create_receipt_from_po(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    data: PurchaseReceiptCreate,
    created_by: UUID | None = None,
) -> PurchaseReceiptResponse:
    """Create an incoming picking for whatever is still outstanding on a PO."""
    # Imported locally: inventory is a peer module and this avoids an import cycle.
    from api.v1.inventory.models import PickingState, PickingTypeCode, StockPicking
    from api.v1.inventory.pickings import (
        _add_move,
        _operation_type,
        _picking_endpoints,
        next_picking_name,
        recompute_picking_state,
    )
    from api.v1.inventory.schemas import StockMoveCreate, StockPickingCreate

    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.purchase, PurchaseOrderState.done):
        raise HTTPException(
            status_code=409,
            detail="Only confirmed orders can be received",
        )

    existing = _open_receipt(db, order.id)
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This order already has a receipt waiting ({existing.name}). "
                "Validate or cancel it before creating another."
            ),
        )

    if data.line_ids:
        known = {line.id for line in order.lines}
        unknown = set(data.line_ids) - known
        if unknown:
            raise HTTPException(
                status_code=422,
                detail="line_ids contains lines that do not belong to this order",
            )

    pending = _receivable_lines(
        order,
        _qty_received_map(db, order_id),
        data.line_ids,
        _qty_on_open_receipts_map(db, order_id),
    )
    if not pending:
        raise HTTPException(
            status_code=422, detail="Nothing left to receive on this order"
        )

    picking_type = _operation_type(db, company_id, PickingTypeCode.incoming, None)
    header = StockPickingCreate(
        origin=order.name or str(order.id),
        partner_id=order.vendor_id,
        scheduled_date=data.scheduled_date,
    )
    src, dest = _picking_endpoints(
        db, company_id, picking_type, header, PickingTypeCode.incoming
    )
    picking = StockPicking(
        company_id=company_id,
        name=next_picking_name(db, picking_type),
        origin=header.origin,
        picking_type_id=picking_type.id,
        picking_type_code=PickingTypeCode.incoming,
        state=PickingState.draft,
        location_id=src.id,
        location_dest_id=dest.id,
        partner_id=order.vendor_id,
        user_id=created_by,
        scheduled_date=header.scheduled_date,
        purchase_order_id=order.id,
    )
    db.add(picking)
    db.flush()

    total_qty = Decimal("0")
    for line, remaining in pending:
        move = _add_move(
            db,
            picking,
            StockMoveCreate(
                product_id=line.product_id,
                product_uom_qty=remaining,
                unit_cost=line.price_unit,
                # The shelf the line was ordered for (Replenish), else the
                # receipt's own.
                location_dest_id=line.location_dest_id,
            ),
        )
        # Stamped after the fact: `_add_move` returns the move, so the PO line is
        # mapped 1:1 without widening the inventory schema. Matching on product
        # instead would be ambiguous when two PO lines share a product.
        move.purchase_order_line_id = line.id
        total_qty += remaining

    recompute_picking_state(picking)
    db.flush()
    audit.receipt_raised(db, order, picking, len(pending))
    safe_commit(db)
    db.refresh(picking)

    return PurchaseReceiptResponse(
        id=picking.id,
        name=picking.name,
        state=picking.state.value,
        line_count=len(pending),
        total_qty=total_qty,
    )


# ── Accounting integration (step 4) ────────────────────────────────────────────────


def _billable_lines(
    order: PurchaseOrder,
    billed: dict[UUID, Decimal],
    line_ids: list[UUID] | None,
) -> list[tuple[PurchaseOrderLine, Decimal]]:
    """PO lines with qty left to bill, paired with the outstanding qty.

    Unlike receipts, service lines (no product) *are* billable — they are
    exactly the lines a vendor charges for without shipping anything.
    """
    selected = set(line_ids) if line_ids else None
    out: list[tuple[PurchaseOrderLine, Decimal]] = []
    for line in order.lines:
        if selected is not None and line.id not in selected:
            continue
        remaining = Decimal(str(line.product_qty)) - billed.get(line.id, Decimal("0"))
        if remaining > 0:
            out.append((line, remaining))
    return out


def create_bill_from_po(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    data: PurchaseBillCreate,
) -> PurchaseBillResponse:
    """Create a draft vendor bill for whatever is still unbilled on a PO."""
    # Imported locally: accounting is a peer module and this avoids an import cycle.
    from api.v1.accounting.schemas import BillCreate, InvoiceLineCreate
    from api.v1.accounting.services import create_bill

    order = (
        db.query(PurchaseOrder).filter_by(id=order_id, company_id=company_id).first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.state not in (PurchaseOrderState.purchase, PurchaseOrderState.done):
        raise HTTPException(
            status_code=409, detail="Only confirmed orders can be billed"
        )

    existing = _live_bill(db, order.id)
    if existing is not None:
        ref = existing.number if existing.number != "/" else "draft"
        raise HTTPException(
            status_code=409,
            detail=(
                f"This order already has a bill ({ref}). "
                "Reverse or delete it before creating another."
            ),
        )

    if data.line_ids:
        known = {line.id for line in order.lines}
        unknown = set(data.line_ids) - known
        if unknown:
            raise HTTPException(
                status_code=422,
                detail="line_ids contains lines that do not belong to this order",
            )

    pending = _billable_lines(order, _qty_billed_map(db, order_id), data.line_ids)
    if not pending:
        raise HTTPException(
            status_code=422, detail="Nothing left to bill on this order"
        )

    bill = create_bill(
        db,
        BillCreate(
            partner_id=order.vendor_id,
            journal_id=data.journal_id,
            date=data.date,
            due_date=data.due_date,
            currency=order.currency,
            ref=order.name,
            purchase_order_id=order.id,
            lines=[
                InvoiceLineCreate(
                    account_id=data.account_id,
                    product_id=line.product_id,
                    purchase_order_line_id=line.id,
                    description=line.description or "",
                    quantity=remaining,
                    price_unit=line.price_unit,
                    tax_ids=[tax.id for tax in line.taxes],
                )
                for line, remaining in pending
            ],
        ),
        company_id=company_id,
    )
    audit.bill_created(db, order, bill.number if bill.number != "/" else None)
    safe_commit(db)

    return PurchaseBillResponse(
        id=bill.id,
        number=bill.number,
        status=bill.status.value,
        line_count=len(pending),
        amount_total=bill.amount_total,
    )
