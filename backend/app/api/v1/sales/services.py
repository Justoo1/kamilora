from datetime import UTC, datetime
from datetime import date as date_type
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Tax
from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.partners.models import Partner
from api.v1.sequences import services as sequences_services
from core.db import safe_commit
from core.mail_engines import send_email
from core.report_engine import render_pdf
from core.tax_utils import compute_line_taxes

from .models import (
    PROBABILITY_BY_STATE,
    SaleInvoiceStatus,
    SaleLostReason,
    SaleOrder,
    SaleOrderInvoiceScheduleLine,
    SaleOrderLine,
    SaleOrderState,
    SaleTag,
)
from .schemas import (
    SaleLostReasonCreate,
    SaleLostReasonResponse,
    SaleLostReasonUpdate,
    SaleOrderCreate,
    SaleOrderInvoiceCreate,
    SaleOrderInvoiceScheduleLineCreate,
    SaleOrderInvoiceScheduleLineResponse,
    SaleOrderInvoiceScheduleLineUpdate,
    SaleOrderLineCreate,
    SaleOrderLineResponse,
    SaleOrderLineUpdate,
    SaleOrderResponse,
    SaleOrderSend,
    SaleOrderSendPreview,
    SaleOrderUpdate,
    SaleTagCreate,
    SaleTagResponse,
    SaleTagSummary,
    SaleTagUpdate,
    TaxSummary,
)

_ZERO = Decimal("0")
_Q2 = Decimal("0.01")
_HUNDRED = Decimal("100")

#: The states a quotation can be marked lost from. A confirmed order is
#: cancelled, not lost — "lost" is a sales outcome, and an order that was
#: already won has no sales outcome left to record (decision 19).
_LOSABLE_STATES = (SaleOrderState.draft, SaleOrderState.sent)

#: What the labels say on screen — used in error messages and thread notes so
#: they read the way the sales team sees the states.
STATE_LABELS: dict[SaleOrderState, str] = {
    SaleOrderState.draft: "Quotation",
    SaleOrderState.sent: "Quotation Sent",
    SaleOrderState.sale: "Sales Order",
    SaleOrderState.cancel: "Cancelled",
    SaleOrderState.lost: "Lost",
}


def _not_found(label: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _guard_editable(order: SaleOrder) -> None:
    if order.state not in (SaleOrderState.draft, SaleOrderState.sent):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Order cannot be modified in its current state",
        )


def _guard_not_locked(order: SaleOrder) -> None:
    if order.is_locked:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Order is locked",
        )


def _apply_state(order: SaleOrder, state: SaleOrderState) -> None:
    """Move the order and give it the probability that state implies.

    Only on an actual change: re-sending a sent quotation must not knock a
    hand-set 80 % back to 70 %, which is also why the probability is stored
    rather than computed (Odoo's addon recomputed on every write of ``state``
    and lost the override that way).
    """
    if order.state == state:
        return
    order.state = state
    order.probability = Decimal(PROBABILITY_BY_STATE[state])


def _guard_probability_editable(order: SaleOrder) -> None:
    """A closed quotation's probability is its outcome — 100 or 0 — and
    cannot be overtyped; reopen it (Set to Draft / Restore) first."""
    if order.state not in (SaleOrderState.draft, SaleOrderState.sent):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Probability follows the outcome of a closed quotation "
                f"({STATE_LABELS[order.state]}) and cannot be changed."
            ),
        )


def _partner_or_404(db: Session, company_id: UUID, partner_id: UUID) -> Partner:
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if not partner:
        _not_found("Customer")
    return partner


def _tags_or_422(db: Session, company_id: UUID, tag_ids: list[UUID]) -> list[SaleTag]:
    if not tag_ids:
        return []
    wanted = set(tag_ids)
    tags = (
        db.query(SaleTag)
        .filter(SaleTag.company_id == company_id, SaleTag.id.in_(wanted))
        .all()
    )
    if len(tags) != len(wanted):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="One or more tags do not exist",
        )
    return tags


def _lost_reason_or_422(
    db: Session, company_id: UUID, reason_id: UUID
) -> SaleLostReason:
    reason = (
        db.query(SaleLostReason)
        .filter(SaleLostReason.id == reason_id, SaleLostReason.company_id == company_id)
        .first()
    )
    if not reason:
        _not_found("Lost reason")
    if not reason.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Lost reason '{reason.name}' has been retired — pick another.",
        )
    return reason


def _post_note(db: Session, order: SaleOrder, actor_id: UUID | None, body: str) -> None:
    """Log an outcome on the quotation's thread as an internal note.

    ``post_message`` commits, so this doubles as the save of whatever state
    change preceded it — one transaction, the note and the change together.
    """
    post_message(
        db,
        res_model=SaleOrder.__chatter_model__,
        res_id=order.id,
        company_id=order.company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
    )


def _draw_order_number(db: Session, company_id: UUID, draw_date: date_type) -> str:
    """Allocate the next sale order reference from the ``so`` sequence.

    Drawn when the order is first saved, so a quotation carries its reference
    from the moment it exists — it can be quoted to the customer, searched for
    and filed before anyone decides whether to confirm it.

    The ``so`` sequence is ``no_gap``, so the counter moves inside this
    transaction and rolls back with it if the save fails. Abandoning a draft
    afterwards does strand its number, which is the accepted cost of numbering
    at creation rather than at confirmation.
    """
    draw = sequences_services.next_by_code(db, company_id, "so", draw_date=draw_date)
    if draw is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No sequence configured for sale orders. "
                "Please configure SO numbering in settings."
            ),
        )
    return draw.formatted


def _guard_order_dates(
    date_order: date_type | None, validity_date: date_type | None
) -> None:
    """A quotation cannot expire before it was raised.

    Lives here rather than on the schema because a PATCH may carry either date
    alone, so the rule has to see the values the order will actually end up
    with. Clearing the expiration entirely is allowed — only an order with one
    is constrained.
    """
    if date_order is None or validity_date is None:
        return
    if validity_date < date_order:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Expiration date ({validity_date}) cannot be earlier than the "
                f"order date ({date_order})."
            ),
        )


def _line_subtotal(qty, price_unit, discount) -> Decimal:
    """The rounded subtotal a line would carry — same arithmetic as the recompute."""
    effective_price = Decimal(str(price_unit)) * (1 - Decimal(str(discount)) / 100)
    return (Decimal(str(qty)) * effective_price).quantize(_Q2, rounding=ROUND_HALF_UP)


def _guard_line_value(qty, price_unit, discount) -> None:
    """Reject a line that is worth nothing once rounded.

    The bounds on the individual fields live in the schema; this catches the
    combinations they cannot see — a 100% discount, or a quantity and price so
    small their product rounds away. The order total is summed from these
    rounded figures, so a line that rounds to zero really does add nothing.
    """
    if _line_subtotal(qty, price_unit, discount) <= _ZERO:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This line works out to zero. Quantity, unit price and discount "
                "must combine to a subtotal greater than zero."
            ),
        )


def _guard_invoice_schedule_total(
    order: SaleOrder, new_percentage: Decimal, *, exclude_line_id=None
) -> None:
    """A Study Sale's stages must never bill for more than the whole study.

    Summed against every OTHER line the order already has, so a line being
    edited is compared to what the order would end up with rather than what
    it already has -- the same "payload the record would end up with" rule
    ``_guard_order_dates`` follows for the order's own two dates.
    """
    total = new_percentage + sum(
        (
            Decimal(str(ln.percentage))
            for ln in order.invoice_schedule_lines
            if ln.id != exclude_line_id
        ),
        _ZERO,
    )
    if total > _HUNDRED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"The invoice schedule would total {total}%, which is more than "
                "100%. Reduce this line or another one first."
            ),
        )


def _guard_invoice_schedule_complete(order: SaleOrder) -> None:
    """A schedule submitted as a whole set (vs. built up one line at a time
    on the order's own detail page) must account for the entire order, not
    just avoid exceeding it. Only fires when the caller supplied at least one
    line — an order can still be saved with its schedule left for later, the
    same way the order detail page already allows a schedule under 100% while
    it's being built up.
    """
    if not order.invoice_schedule_lines:
        return
    total = sum(
        (Decimal(str(ln.percentage)) for ln in order.invoice_schedule_lines), _ZERO
    )
    if total != _HUNDRED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"The invoice schedule totals {total}%, not 100%. "
                "Adjust the lines so they add up to exactly 100%."
            ),
        )


def _build_invoice_schedule_line_response(
    line: SaleOrderInvoiceScheduleLine,
) -> SaleOrderInvoiceScheduleLineResponse:
    return SaleOrderInvoiceScheduleLineResponse(
        id=line.id,
        order_id=line.order_id,
        sequence=line.sequence,
        stage_id=line.stage_id,
        stage_name=line.stage_name,
        percentage=line.percentage,
    )


def _build_line_response(line: SaleOrderLine) -> SaleOrderLineResponse:
    return SaleOrderLineResponse(
        id=line.id,
        order_id=line.order_id,
        sequence=line.sequence,
        product_id=line.product_id,
        description=line.description,
        qty=line.qty,
        price_unit=line.price_unit,
        discount=line.discount,
        price_subtotal=line.price_subtotal,
        price_tax=line.price_tax,
        price_total=line.price_total,
        changes_note=line.changes_note,
        taxes=[TaxSummary(id=t.id, name=t.name, amount=t.amount) for t in line.taxes],
    )


def _user_display_name(user) -> str | None:
    """What to show for a user. ``UserProfile.full_name`` is nullable, so someone
    who never filled one in falls back to their email — a name the operator
    recognises either way, which a bare UUID is not.
    """
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return full_name or user.email


def _build_order_response(order: SaleOrder) -> SaleOrderResponse:
    partner_name = order.partner.name if order.partner else ""
    invoice_number = order.invoice.number if order.invoice else None
    return SaleOrderResponse(
        id=order.id,
        name=order.name,
        state=order.state,
        partner_id=order.partner_id,
        partner_name=partner_name,
        date_order=order.date_order,
        validity_date=order.validity_date,
        is_locked=order.is_locked,
        note=order.note,
        amount_untaxed=order.amount_untaxed,
        amount_tax=order.amount_tax,
        amount_total=order.amount_total,
        invoice_status=order.invoice_status,
        currency=order.currency,
        salesperson_id=order.salesperson_id,
        salesperson_name=_user_display_name(order.salesperson),
        invoice_id=order.invoice_id,
        invoice_number=invoice_number,
        study_sale=order.study_sale,
        probability=order.probability,
        won_at=order.won_at,
        lost_at=order.lost_at,
        lost_reason_id=order.lost_reason_id,
        lost_reason_name=order.lost_reason.name if order.lost_reason else None,
        lost_from_state=(
            SaleOrderState(order.lost_from_state) if order.lost_from_state else None
        ),
        additional_info=order.additional_info,
        client_reference=order.client_reference,
        payment_terms=order.payment_terms,
        tags=[SaleTagSummary(id=t.id, name=t.name, color=t.color) for t in order.tags],
        lines=[_build_line_response(line) for line in order.lines],
        invoice_schedule_lines=[
            _build_invoice_schedule_line_response(line)
            for line in order.invoice_schedule_lines
        ],
    )


def _recompute_amounts(order: SaleOrder) -> None:
    total_untaxed = _ZERO
    total_tax = _ZERO
    for line in order.lines:
        effective_price = Decimal(str(line.price_unit)) * (
            1 - Decimal(str(line.discount)) / 100
        )
        sub, tax, total = compute_line_taxes(
            line.taxes, Decimal(str(line.qty)), effective_price
        )
        line.price_subtotal = sub.quantize(_Q2, rounding=ROUND_HALF_UP)
        line.price_tax = tax.quantize(_Q2, rounding=ROUND_HALF_UP)
        line.price_total = total.quantize(_Q2, rounding=ROUND_HALF_UP)
        total_untaxed += line.price_subtotal
        total_tax += line.price_tax

    order.amount_untaxed = total_untaxed.quantize(_Q2, rounding=ROUND_HALF_UP)
    order.amount_tax = total_tax.quantize(_Q2, rounding=ROUND_HALF_UP)
    order.amount_total = (total_untaxed + total_tax).quantize(
        _Q2, rounding=ROUND_HALF_UP
    )


# ── CRUD ──────────────────────────────────────────────────────────────────────


#: Sortable columns for `list_sale_orders`, keyed by the frontend's field
#: name. A `sort` value of `"-name"` means descending; an unrecognized key
#: falls back to the default (`date_order`), matching `chem_inventory`'s own
#: convention (`chem_inventory/services.py::CHEMICAL_SORT_COLUMNS`). Plain
#: columns only — no partner/salesperson-name sort without an explicit join.
SALE_ORDER_SORT_COLUMNS = {
    "name": SaleOrder.name,
    "state": SaleOrder.state,
    "date_order": SaleOrder.date_order,
    "validity_date": SaleOrder.validity_date,
    "amount_total": SaleOrder.amount_total,
    "invoice_status": SaleOrder.invoice_status,
    "probability": SaleOrder.probability,
    "client_reference": SaleOrder.client_reference,
    "created_at": SaleOrder.created_at,
}


def list_sale_orders(
    db: Session,
    company_id: UUID,
    state: list[SaleOrderState] | SaleOrderState | None = None,
    partner_id: UUID | None = None,
    search: str | None = None,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    study_sale: bool | None = None,
    salesperson_id: UUID | None = None,
    min_probability: Decimal | None = None,
    tag_id: UUID | None = None,
    without_tag: str | None = None,
    sort: str | None = None,
) -> list[SaleOrderResponse]:
    q = db.query(SaleOrder).filter_by(company_id=company_id)
    if state:
        states = state if isinstance(state, list) else [state]
        q = q.filter(SaleOrder.state.in_(states))
    if partner_id:
        q = q.filter(SaleOrder.partner_id == partner_id)
    if date_from:
        q = q.filter(SaleOrder.date_order >= date_from)
    if date_to:
        q = q.filter(SaleOrder.date_order <= date_to)
    # A study's own sale-order picker passes `study_sale=True` so a plain
    # commercial order can never be attached to a study by accident.
    if study_sale is not None:
        q = q.filter(SaleOrder.study_sale.is_(study_sale))
    # The sales team's working filters, as their Odoo list opened: mine,
    # "Higher Probabilities" (≥ 70), and "Not A Grant" — a tag excluded by
    # name because that is what the filter means to them, not an id.
    if salesperson_id:
        q = q.filter(SaleOrder.salesperson_id == salesperson_id)
    if min_probability is not None:
        q = q.filter(SaleOrder.probability >= min_probability)
    if tag_id:
        q = q.filter(SaleOrder.tags.any(SaleTag.id == tag_id))
    if without_tag:
        q = q.filter(
            ~SaleOrder.tags.any(func.lower(SaleTag.name) == without_tag.lower())
        )
    if search:
        q = q.join(Partner, SaleOrder.partner_id == Partner.id, isouter=True).filter(
            (SaleOrder.name.ilike(f"%{search}%")) | (Partner.name.ilike(f"%{search}%"))
        )
    if sort:
        key = sort.lstrip("-")
        column = SALE_ORDER_SORT_COLUMNS.get(key, SaleOrder.date_order)
        direction = column.desc() if sort.startswith("-") else column.asc()
        # `SaleOrder.id` is the deterministic tie-breaker: without one, two
        # rows sharing a sort value can swap positions across a page
        # boundary, duplicating or hiding a row.
        q = q.order_by(direction.nulls_last(), SaleOrder.id)
    else:
        q = q.order_by(SaleOrder.date_order.desc())

    rows = q.all()
    return [_build_order_response(r) for r in rows]


def get_sale_order(db: Session, company_id: UUID, order_id: UUID) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    return _build_order_response(order)


def create_sale_order(
    db: Session,
    company_id: UUID,
    data: SaleOrderCreate,
    *,
    created_by: UUID | None = None,
) -> SaleOrderResponse:
    _guard_order_dates(data.date_order, data.validity_date)
    partner = _partner_or_404(db, company_id, data.partner_id)
    tags = _tags_or_422(db, company_id, data.tag_ids)
    order = SaleOrder(
        company_id=company_id,
        name=_draw_order_number(db, company_id, data.date_order),
        partner_id=data.partner_id,
        date_order=data.date_order,
        validity_date=data.validity_date,
        note=data.note,
        currency=data.currency,
        # Whoever raises the quotation owns it unless they say otherwise, so the
        # default is set here rather than in the client — every entry point gets
        # it, and an explicit choice still wins.
        salesperson_id=data.salesperson_id or created_by,
        study_sale=data.study_sale,
        state=SaleOrderState.draft,
        probability=(
            data.probability
            if data.probability is not None
            else Decimal(PROBABILITY_BY_STATE[SaleOrderState.draft])
        ),
        additional_info=data.additional_info,
        client_reference=data.client_reference,
        # Snapshot, not a join: the terms this quotation promised stay put
        # even if the customer's default changes later.
        payment_terms=(
            data.payment_terms
            if data.payment_terms is not None
            else partner.payment_terms
        ),
    )
    order.tags = tags
    db.add(order)
    db.flush()

    for i, line_data in enumerate(data.lines):
        _add_line_to_order(db, company_id, order, line_data, sequence=i)

    if data.invoice_schedule_lines:
        _guard_study_sale(order)
    for i, schedule_line_data in enumerate(data.invoice_schedule_lines):
        _add_invoice_schedule_line_to_order(
            db, company_id, order, schedule_line_data, sequence=i
        )
    _guard_invoice_schedule_complete(order)

    _recompute_amounts(order)
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def update_sale_order(
    db: Session, company_id: UUID, order_id: UUID, data: SaleOrderUpdate
) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)

    payload = data.model_dump(exclude_unset=True)
    # Check the dates the order will end up with — a PATCH moving only one of
    # them can still land the expiration before the order date.
    _guard_order_dates(
        payload.get("date_order", order.date_order),
        payload.get("validity_date", order.validity_date),
    )
    if "probability" in payload:
        _guard_probability_editable(order)
        if payload["probability"] is None:
            # Clearing it means "back to what the state implies".
            payload["probability"] = Decimal(PROBABILITY_BY_STATE[order.state])
    tag_ids = payload.pop("tag_ids", None)
    if tag_ids is not None:
        order.tags = _tags_or_422(db, company_id, tag_ids)
    new_partner_id = payload.get("partner_id")
    if new_partner_id is not None and new_partner_id != order.partner_id:
        partner = _partner_or_404(db, company_id, new_partner_id)
        # A new customer brings their own terms unless the caller set them
        # in the same request.
        if "payment_terms" not in payload:
            payload["payment_terms"] = partner.payment_terms

    for k, v in payload.items():
        setattr(order, k, v)
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def delete_sale_order(db: Session, company_id: UUID, order_id: UUID) -> None:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state == SaleOrderState.sale:
        raise HTTPException(
            status_code=422, detail="Cannot delete a confirmed order — cancel it first"
        )
    db.delete(order)
    safe_commit(db)


def bulk_delete_sale_orders(db: Session, company_id: UUID, ids: list[UUID]) -> int:
    """Delete several orders in one transaction.

    All-or-nothing, matching the single-order rule: if any id is unknown or names
    a confirmed order, nothing is deleted. A partial success would leave the
    caller guessing which half of their selection is gone.
    """
    orders = (
        db.query(SaleOrder)
        .filter(SaleOrder.company_id == company_id, SaleOrder.id.in_(ids))
        .all()
    )

    missing = set(ids) - {o.id for o in orders}
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{len(missing)} of the selected orders no longer exist",
        )

    confirmed = [o for o in orders if o.state == SaleOrderState.sale]
    if confirmed:
        names = ", ".join(o.name or str(o.id) for o in confirmed)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot delete confirmed orders — cancel them first: {names}",
        )

    for order in orders:
        db.delete(order)
    safe_commit(db)
    return len(orders)


# ── Line management ───────────────────────────────────────────────────────────


def _add_line_to_order(
    db: Session,
    company_id: UUID,
    order: SaleOrder,
    data: SaleOrderLineCreate,
    sequence: int = 0,
) -> SaleOrderLine:
    _guard_line_value(data.qty, data.price_unit, data.discount)
    taxes = db.query(Tax).filter(Tax.id.in_(data.tax_ids)).all() if data.tax_ids else []
    line = SaleOrderLine(
        company_id=company_id,
        order_id=order.id,
        sequence=sequence,
        product_id=data.product_id,
        description=data.description,
        qty=data.qty,
        price_unit=data.price_unit,
        discount=data.discount,
        product_uom_id=data.product_uom_id,
        changes_note=data.changes_note,
    )
    line.order = (
        order  # keeps order.lines in sync so _recompute_amounts sees the new line
    )
    line.taxes = taxes
    db.add(line)
    return line


def add_sale_order_line(
    db: Session, company_id: UUID, order_id: UUID, data: SaleOrderLineCreate
) -> SaleOrderLineResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)
    _guard_not_locked(order)

    seq = max((ln.sequence for ln in order.lines), default=-1) + 1
    line = _add_line_to_order(db, company_id, order, data, sequence=seq)
    db.flush()
    _recompute_amounts(order)
    safe_commit(db)
    db.refresh(line)
    return _build_line_response(line)


def update_sale_order_line(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    line_id: UUID,
    data: SaleOrderLineUpdate,
) -> SaleOrderLineResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)
    _guard_not_locked(order)

    line = db.query(SaleOrderLine).filter_by(id=line_id, order_id=order_id).first()
    if not line:
        _not_found("Line")

    payload = data.model_dump(exclude_unset=True)
    tax_ids = payload.pop("tax_ids", None)

    # Validate the values the line *would* end up with — a PATCH touching only
    # qty can still zero out a line whose price came from an earlier request.
    _guard_line_value(
        payload.get("qty", line.qty),
        payload.get("price_unit", line.price_unit),
        payload.get("discount", line.discount),
    )

    for k, v in payload.items():
        setattr(line, k, v)
    if tax_ids is not None:
        line.taxes = db.query(Tax).filter(Tax.id.in_(tax_ids)).all()

    _recompute_amounts(order)
    safe_commit(db)
    db.refresh(line)
    return _build_line_response(line)


def delete_sale_order_line(
    db: Session, company_id: UUID, order_id: UUID, line_id: UUID
) -> None:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)
    _guard_not_locked(order)

    line = db.query(SaleOrderLine).filter_by(id=line_id, order_id=order_id).first()
    if not line:
        _not_found("Line")
    db.delete(line)
    db.flush()
    _recompute_amounts(order)
    safe_commit(db)


# ── Invoice schedule line management (Study Sale only) ───────────────────────


def _guard_study_sale(order: SaleOrder) -> None:
    if not order.study_sale:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Invoice schedule lines require Study Sale to be enabled on this order."
            ),
        )


def _add_invoice_schedule_line_to_order(
    db: Session,
    company_id: UUID,
    order: SaleOrder,
    data: SaleOrderInvoiceScheduleLineCreate,
    sequence: int = 0,
) -> SaleOrderInvoiceScheduleLine:
    _guard_invoice_schedule_total(order, data.percentage)
    line = SaleOrderInvoiceScheduleLine(
        company_id=company_id,
        order_id=order.id,
        sequence=sequence,
        stage_id=data.stage_id,
        stage_name=data.stage_name,
        percentage=data.percentage,
    )
    # Keeps order.invoice_schedule_lines in sync so the next guard call in the
    # same request sees this line too — the same reasoning `_add_line_to_order`
    # documents for `line.order = order`.
    line.order = order
    db.add(line)
    return line


def add_sale_order_invoice_schedule_line(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    data: SaleOrderInvoiceScheduleLineCreate,
) -> SaleOrderInvoiceScheduleLineResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)
    _guard_not_locked(order)
    _guard_study_sale(order)

    seq = max((ln.sequence for ln in order.invoice_schedule_lines), default=-1) + 1
    line = _add_invoice_schedule_line_to_order(
        db, company_id, order, data, sequence=seq
    )
    safe_commit(db)
    db.refresh(line)
    return _build_invoice_schedule_line_response(line)


def update_sale_order_invoice_schedule_line(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    line_id: UUID,
    data: SaleOrderInvoiceScheduleLineUpdate,
) -> SaleOrderInvoiceScheduleLineResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)
    _guard_not_locked(order)

    line = (
        db.query(SaleOrderInvoiceScheduleLine)
        .filter_by(id=line_id, order_id=order_id)
        .first()
    )
    if not line:
        _not_found("Invoice schedule line")

    payload = data.model_dump(exclude_unset=True)

    # Same "payload the line would end up with" check as
    # `update_sale_order_line`'s own qty/price/discount guard.
    if "percentage" in payload:
        _guard_invoice_schedule_total(
            order, payload["percentage"], exclude_line_id=line.id
        )

    for k, v in payload.items():
        setattr(line, k, v)

    safe_commit(db)
    db.refresh(line)
    return _build_invoice_schedule_line_response(line)


def delete_sale_order_invoice_schedule_line(
    db: Session, company_id: UUID, order_id: UUID, line_id: UUID
) -> None:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_editable(order)
    _guard_not_locked(order)

    line = (
        db.query(SaleOrderInvoiceScheduleLine)
        .filter_by(id=line_id, order_id=order_id)
        .first()
    )
    if not line:
        _not_found("Invoice schedule line")
    db.delete(line)
    safe_commit(db)


# ── State transitions ─────────────────────────────────────────────────────────


def confirm_sale_order(
    db: Session, company_id: UUID, order_id: UUID
) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state not in (SaleOrderState.draft, SaleOrderState.sent):
        raise HTTPException(
            status_code=422, detail="Order is already confirmed or cancelled"
        )
    if not order.lines:
        raise HTTPException(
            status_code=422, detail="Cannot confirm an order with no order lines"
        )
    if Decimal(str(order.amount_total)) <= _ZERO:
        raise HTTPException(
            status_code=422, detail="Cannot confirm an order with a total of zero"
        )
    # Mirrors the order-lines rule just above, at the same point in the
    # lifecycle: a draft can still be missing its schedule while someone is
    # mid-edit, the same way it can still have no lines. Confirming is what
    # says "this order is finished" for both.
    if order.study_sale and not order.invoice_schedule_lines:
        raise HTTPException(
            status_code=422,
            detail="An Invoice Schedule is required when Study Sale is enabled.",
        )
    # Orders are numbered when saved, so a name is normally already there. This
    # covers rows created before that change, which reached confirmation unnamed.
    if not order.name:
        order.name = _draw_order_number(db, company_id, order.date_order)
    # Confirming *is* winning (decision N1): one path, one date. Odoo had two
    # — Mark Won bypassed confirm, Confirm set no date — and won reporting
    # by date missed every confirmed order.
    _apply_state(order, SaleOrderState.sale)
    order.won_at = datetime.now(UTC)
    order.lost_at = None
    order.lost_reason_id = None
    order.lost_from_state = None
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def cancel_sale_order(
    db: Session, company_id: UUID, order_id: UUID
) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state == SaleOrderState.cancel:
        raise HTTPException(status_code=422, detail="Order is already cancelled")
    if order.state == SaleOrderState.lost:
        raise HTTPException(
            status_code=422,
            detail="A lost quotation is already closed — restore it first.",
        )
    if order.state == SaleOrderState.sale and order.is_locked:
        raise HTTPException(
            status_code=422, detail="Unlock the order before cancelling"
        )
    if order.state == SaleOrderState.sale and order.invoice_id is not None:
        raise HTTPException(
            status_code=422,
            detail="Cannot cancel an order that has an invoice — void the invoice first",
        )
    _apply_state(order, SaleOrderState.cancel)
    order.won_at = None
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def reset_to_draft_sale_order(
    db: Session, company_id: UUID, order_id: UUID
) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state == SaleOrderState.draft:
        raise HTTPException(status_code=422, detail="Order is already in draft")
    if order.state == SaleOrderState.lost:
        # Restoring is a manager's call (decision N2) and keeps the state the
        # quotation was lost from; Set to Draft must not be a back door.
        raise HTTPException(
            status_code=422,
            detail="A lost quotation is reopened with Restore, not Set to Draft.",
        )
    if order.invoice_id is not None:
        raise HTTPException(
            status_code=422, detail="Cannot reset to draft — this order has an invoice"
        )
    if order.is_locked:
        raise HTTPException(
            status_code=422, detail="Unlock the order before resetting to draft"
        )
    _apply_state(order, SaleOrderState.draft)
    order.won_at = None
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def lock_sale_order(db: Session, company_id: UUID, order_id: UUID) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state != SaleOrderState.sale:
        raise HTTPException(
            status_code=422, detail="Only confirmed orders can be locked"
        )
    order.is_locked = True
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def unlock_sale_order(
    db: Session, company_id: UUID, order_id: UUID
) -> SaleOrderResponse:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    order.is_locked = False
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def _get_sendable_quotation(db: Session, company_id: UUID, order_id: UUID) -> SaleOrder:
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state not in (SaleOrderState.draft, SaleOrderState.sent):
        raise HTTPException(
            status_code=422, detail="Order cannot be sent in its current state"
        )
    return order


def preview_send_quotation(
    db: Session, company_id: UUID, order_id: UUID
) -> SaleOrderSendPreview:
    """Defaults for the compose panel — the same content a bare ``send``
    used to mail out unseen, now shown so it can be edited first."""
    order = _get_sendable_quotation(db, company_id, order_id)
    return SaleOrderSendPreview(
        to=order.partner.email if order.partner else None,
        subject=f"Quotation {order.name or 'Draft'}",
        body=_quotation_email_html(order),
    )


def send_quotation(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    data: SaleOrderSend | None = None,
) -> SaleOrderResponse:
    order = _get_sendable_quotation(db, company_id, order_id)
    data = data or SaleOrderSend()

    # No recipient resolves to a silent no-op, not a failure: the bare
    # endpoint (no compose payload) is also how an order is marked Sent
    # without necessarily emailing anyone, e.g. a customer with no email on
    # file. The compose panel itself requires `to` before its Send button
    # enables, so this only ever applies to that bare call.
    to = data.to or (order.partner.email if order.partner else None)
    if to:
        subject = data.subject or f"Quotation {order.name or 'Draft'}"
        body = data.body if data.body is not None else _quotation_email_html(order)

        import contextlib

        from .report_contexts import sale_order_pdf_ctx

        ref = order.name or str(order.id)
        pdf = render_pdf(
            "sales/sale_order.html",
            sale_order_pdf_ctx(db, company_id=company_id, order_id=order_id),
        )
        with contextlib.suppress(Exception):
            send_email(
                to=to,
                subject=subject,
                html_body=body,
                attachments=[
                    {"filename": f"sale-order-{ref}.pdf", "content": list(pdf)}
                ],
            )

    _apply_state(order, SaleOrderState.sent)
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


# ── Outcomes: lost and restored ───────────────────────────────────────────────


def _guard_losable(order: SaleOrder) -> None:
    if order.state not in _LOSABLE_STATES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"{order.name or 'This quotation'} is {STATE_LABELS[order.state]} "
                "— only an open quotation (Quotation / Quotation Sent) can be "
                "marked lost."
            ),
        )


def _set_lost(order: SaleOrder, reason: SaleLostReason) -> None:
    order.lost_from_state = order.state.value
    _apply_state(order, SaleOrderState.lost)
    order.lost_at = datetime.now(UTC)
    order.lost_reason_id = reason.id
    order.won_at = None


def _lost_note(reason: SaleLostReason, note: str | None) -> str:
    body = f"Marked lost — {reason.name}."
    if note and note.strip():
        body += f"\n\n{note.strip()}"
    return body


def mark_lost(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    *,
    lost_reason_id: UUID,
    note: str | None = None,
    actor_id: UUID | None = None,
) -> SaleOrderResponse:
    """Close an open quotation as lost, with the reason the sales team picked.

    The reason and the free-text note land on the quotation's thread, so the
    story survives a later Restore (which clears the columns).
    """
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    _guard_losable(order)
    reason = _lost_reason_or_422(db, company_id, lost_reason_id)
    _set_lost(order, reason)
    _post_note(db, order, actor_id, _lost_note(reason, note))
    db.refresh(order)
    return _build_order_response(order)


def bulk_mark_lost(
    db: Session,
    company_id: UUID,
    ids: list[UUID],
    *,
    lost_reason_id: UUID,
    note: str | None = None,
    actor_id: UUID | None = None,
) -> int:
    """Mark several quotations lost at once, one reason for all.

    All-or-nothing, like ``bulk_delete_sale_orders``: an unknown id or a
    quotation that is not open stops the whole batch, named, so the caller
    is never left guessing which half of their selection closed.
    """
    orders = (
        db.query(SaleOrder)
        .filter(SaleOrder.company_id == company_id, SaleOrder.id.in_(ids))
        .all()
    )
    missing = set(ids) - {o.id for o in orders}
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{len(missing)} of the selected quotations no longer exist",
        )
    closed = [o for o in orders if o.state not in _LOSABLE_STATES]
    if closed:
        names = ", ".join(o.name or str(o.id) for o in closed)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Only open quotations can be marked lost — not: {names}",
        )
    reason = _lost_reason_or_422(db, company_id, lost_reason_id)
    body = _lost_note(reason, note)
    for order in orders:
        _set_lost(order, reason)
    for order in orders:
        _post_note(db, order, actor_id, body)
    return len(orders)


def restore_lost(
    db: Session,
    company_id: UUID,
    order_id: UUID,
    *,
    actor_id: UUID | None = None,
) -> SaleOrderResponse:
    """Reopen a lost quotation where it was — Quotation Sent, or Quotation if
    it had never been sent (decision N2; the endpoint is manager-only)."""
    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state != SaleOrderState.lost:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only a lost quotation can be restored.",
        )
    try:
        back_to = SaleOrderState(order.lost_from_state or "sent")
    except ValueError:
        back_to = SaleOrderState.sent
    if back_to not in _LOSABLE_STATES:
        back_to = SaleOrderState.sent
    reason_name = order.lost_reason.name if order.lost_reason else None
    _apply_state(order, back_to)
    order.lost_at = None
    order.lost_reason_id = None
    order.lost_from_state = None
    body = f"Restored to {STATE_LABELS[back_to]}"
    if reason_name:
        body += f" (had been lost: {reason_name})"
    _post_note(db, order, actor_id, body + ".")
    db.refresh(order)
    return _build_order_response(order)


# ── Configuration: lost reasons ───────────────────────────────────────────────


def _lost_reason_usage(db: Session, company_id: UUID) -> dict[UUID, int]:
    rows = (
        db.query(SaleOrder.lost_reason_id, func.count(SaleOrder.id))
        .filter(
            SaleOrder.company_id == company_id, SaleOrder.lost_reason_id.isnot(None)
        )
        .group_by(SaleOrder.lost_reason_id)
        .all()
    )
    return {reason_id: count for reason_id, count in rows}


def _build_lost_reason_response(
    reason: SaleLostReason, usage: dict[UUID, int]
) -> SaleLostReasonResponse:
    return SaleLostReasonResponse(
        id=reason.id,
        name=reason.name,
        is_active=reason.is_active,
        usage_count=usage.get(reason.id, 0),
    )


def list_lost_reasons(
    db: Session, company_id: UUID, *, include_inactive: bool = False
) -> list[SaleLostReasonResponse]:
    q = db.query(SaleLostReason).filter(SaleLostReason.company_id == company_id)
    if not include_inactive:
        q = q.filter(SaleLostReason.is_active.is_(True))
    usage = _lost_reason_usage(db, company_id)
    return [
        _build_lost_reason_response(r, usage)
        for r in q.order_by(SaleLostReason.name).all()
    ]


def _guard_lost_reason_name_free(
    db: Session, company_id: UUID, name: str, *, exclude_id: UUID | None = None
) -> None:
    q = db.query(SaleLostReason).filter(
        SaleLostReason.company_id == company_id,
        func.lower(SaleLostReason.name) == name.strip().lower(),
    )
    if exclude_id:
        q = q.filter(SaleLostReason.id != exclude_id)
    if q.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A lost reason named '{name.strip()}' already exists.",
        )


def create_lost_reason(
    db: Session, company_id: UUID, data: SaleLostReasonCreate
) -> SaleLostReasonResponse:
    _guard_lost_reason_name_free(db, company_id, data.name)
    reason = SaleLostReason(
        company_id=company_id, name=data.name.strip(), is_active=data.is_active
    )
    db.add(reason)
    safe_commit(db)
    db.refresh(reason)
    return _build_lost_reason_response(reason, {})


def update_lost_reason(
    db: Session, company_id: UUID, reason_id: UUID, data: SaleLostReasonUpdate
) -> SaleLostReasonResponse:
    reason = (
        db.query(SaleLostReason).filter_by(id=reason_id, company_id=company_id).first()
    )
    if not reason:
        _not_found("Lost reason")
    payload = data.model_dump(exclude_unset=True)
    if "name" in payload and payload["name"] is not None:
        _guard_lost_reason_name_free(
            db, company_id, payload["name"], exclude_id=reason.id
        )
        payload["name"] = payload["name"].strip()
    for k, v in payload.items():
        if v is not None:
            setattr(reason, k, v)
    safe_commit(db)
    db.refresh(reason)
    return _build_lost_reason_response(reason, _lost_reason_usage(db, company_id))


def delete_lost_reason(db: Session, company_id: UUID, reason_id: UUID) -> None:
    """Hard delete — but only a reason no quotation carries. A used reason is
    retired (``is_active = False``) instead, so history keeps its words."""
    reason = (
        db.query(SaleLostReason).filter_by(id=reason_id, company_id=company_id).first()
    )
    if not reason:
        _not_found("Lost reason")
    used = _lost_reason_usage(db, company_id).get(reason.id, 0)
    if used:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{used} quotation{'s' if used != 1 else ''} carr"
                f"{'y' if used != 1 else 'ies'} this reason — retire it instead."
            ),
        )
    db.delete(reason)
    safe_commit(db)


# ── Configuration: tags ───────────────────────────────────────────────────────


def _tag_usage(db: Session, company_id: UUID) -> dict[UUID, int]:
    from .models import sale_order_tag_links as links

    rows = (
        db.query(links.c.tag_id, func.count(links.c.order_id))
        .join(SaleTag, SaleTag.id == links.c.tag_id)
        .filter(SaleTag.company_id == company_id)
        .group_by(links.c.tag_id)
        .all()
    )
    return {tag_id: count for tag_id, count in rows}


def _build_tag_response(tag: SaleTag, usage: dict[UUID, int]) -> SaleTagResponse:
    return SaleTagResponse(
        id=tag.id, name=tag.name, color=tag.color, usage_count=usage.get(tag.id, 0)
    )


def list_tags(db: Session, company_id: UUID) -> list[SaleTagResponse]:
    usage = _tag_usage(db, company_id)
    rows = (
        db.query(SaleTag)
        .filter(SaleTag.company_id == company_id)
        .order_by(SaleTag.name)
        .all()
    )
    return [_build_tag_response(t, usage) for t in rows]


def _guard_tag_name_free(
    db: Session, company_id: UUID, name: str, *, exclude_id: UUID | None = None
) -> None:
    q = db.query(SaleTag).filter(
        SaleTag.company_id == company_id,
        func.lower(SaleTag.name) == name.strip().lower(),
    )
    if exclude_id:
        q = q.filter(SaleTag.id != exclude_id)
    if q.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A tag named '{name.strip()}' already exists.",
        )


def create_tag(db: Session, company_id: UUID, data: SaleTagCreate) -> SaleTagResponse:
    _guard_tag_name_free(db, company_id, data.name)
    tag = SaleTag(company_id=company_id, name=data.name.strip(), color=data.color)
    db.add(tag)
    safe_commit(db)
    db.refresh(tag)
    return _build_tag_response(tag, {})


def update_tag(
    db: Session, company_id: UUID, tag_id: UUID, data: SaleTagUpdate
) -> SaleTagResponse:
    tag = db.query(SaleTag).filter_by(id=tag_id, company_id=company_id).first()
    if not tag:
        _not_found("Tag")
    payload = data.model_dump(exclude_unset=True)
    if payload.get("name") is not None:
        _guard_tag_name_free(db, company_id, payload["name"], exclude_id=tag.id)
        tag.name = payload["name"].strip()
    if "color" in payload:
        # An explicit null clears the colour; leaving the field out keeps it.
        tag.color = payload["color"]
    safe_commit(db)
    db.refresh(tag)
    return _build_tag_response(tag, _tag_usage(db, company_id))


def delete_tag(db: Session, company_id: UUID, tag_id: UUID) -> None:
    """Links cascade — a tag is a label, and losing it from a few quotations
    is what deleting it means."""
    tag = db.query(SaleTag).filter_by(id=tag_id, company_id=company_id).first()
    if not tag:
        _not_found("Tag")
    db.delete(tag)
    safe_commit(db)


def create_invoice_from_order(
    db: Session, company_id: UUID, order_id: UUID, data: SaleOrderInvoiceCreate
) -> SaleOrderResponse:
    from api.v1.accounting.schemas import InvoiceCreate as AccInvoiceCreate
    from api.v1.accounting.schemas import InvoiceLineCreate as AccInvoiceLineCreate
    from api.v1.accounting.services import create_invoice

    order = db.query(SaleOrder).filter_by(id=order_id, company_id=company_id).first()
    if not order:
        _not_found("Sale order")
    if order.state != SaleOrderState.sale:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Order must be confirmed before creating an invoice",
        )
    if order.invoice_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="An invoice already exists for this order",
        )
    if not order.lines:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot invoice an order with no lines",
        )

    invoice_lines = [
        AccInvoiceLineCreate(
            account_id=data.account_id,
            description=line.description or "-",
            quantity=line.qty,
            price_unit=line.price_unit,
            discount=line.discount,
            tax_ids=[t.id for t in line.taxes],
        )
        for line in order.lines
    ]

    invoice_data = AccInvoiceCreate(
        partner_id=order.partner_id,
        journal_id=data.journal_id,
        date=data.invoice_date,
        due_date=data.due_date,
        currency=order.currency,
        ref=order.name,
        lines=invoice_lines,
    )

    invoice = create_invoice(db, invoice_data, company_id=company_id)

    order.invoice_id = invoice.id
    order.invoice_status = SaleInvoiceStatus.invoiced
    safe_commit(db)
    db.refresh(order)
    return _build_order_response(order)


def _quotation_email_html(order: SaleOrder) -> str:
    partner_name = order.partner.name if order.partner else ""
    ref = order.name or "Draft"
    total = f"{order.currency} {order.amount_total:,.2f}"
    return (
        f"<p>Dear {partner_name},</p>"
        f"<p>Please find attached quotation <strong>{ref}</strong>.</p>"
        f"<p>Total: <strong>{total}</strong></p>"
        f"<p>Thank you for your business.</p>"
    )
