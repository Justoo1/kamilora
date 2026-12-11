"""Transfers — pickings, moves and Validate (NAP-133 / S4).

The beating heart of the module: goods move, someone confirms what actually
moved and where it went, and on-hand changes to match. One set of rules covers
all three directions — a receipt in from Vendors, a delivery out to Customers,
and an internal transfer between two of our own shelves.

Four ideas carry the whole file:

1. **Demand and done are different numbers.** ``move.product_uom_qty`` is what
   was ordered and never changes; ``line.qty_done`` is what arrived. Keeping
   them apart is the only reason backorders are expressible.
2. **Which ends are ours decides everything else.** See the block above
   ``_source_is_ours``: the editable locations, the sign of each quant change,
   and whether anything is posted all follow from it.
3. **State is derived, never set.** A picking's state is recomputed from its
   moves after every change, so the board can't drift from reality.
4. **Validate is all-or-nothing.** Quants, move states, the picking and any
   backorder either all land together or none of them do.

Reservations exist for deliveries only (NAP-189, see ``reservations.py``), and
the reasoning for the other two directions is unchanged from D-3. For a receipt
it is structural: the source is the shared virtual Vendors location, so there is
nothing to reserve. For an internal transfer the source *is* a real shelf, but
two-step transit (NAP-188) already parks the stock somewhere visible while it
travels, which answers the same worry a different way.

D-3 originally argued no direction needed reservations, because
``_assert_enough_on_hand`` refuses to overdraw and that was "the same protection
without the held-quantity bookkeeping". That held for a receipts-only cut and
stopped holding the moment two people could prepare deliveries at once: both
drafts pass the guard when written, and whoever validates second is refused
stock the first had already promised a customer.
"""

import enum
from datetime import UTC, datetime
from datetime import date as _date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequences_services
from core.db import safe_commit
from core.validators import field_error

from .hooks import picking_finished
from .lots import assert_lines_valid, assert_serials_available, tracking_of
from .models import (
    LocationUsage,
    PickingState,
    PickingTypeCode,
    StockLocation,
    StockMove,
    StockMoveLine,
    StockPicking,
    StockPickingType,
    StockWarehouse,
)
from .schemas import (
    BackorderShortfall,
    StockMoveCreate,
    StockMoveLineResponse,
    StockMoveLineUpdate,
    StockMoveResponse,
    StockMoveUpdate,
    StockPickingCreate,
    StockPickingListItem,
    StockPickingResponse,
    StockPickingUpdate,
    ValidateRequest,
    ValidateResponse,
)
from .services import update_available_quantity
from .valuation_posting import (
    is_valued,
    post_stock_entry,
    recalculate_average_cost,
    receipt_posting_cost,
    transfer_rule,
    unit_cost_now,
    valuation_effect,
)


def _not_found(label: str = "Receipt"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── Reference numbering ───────────────────────────────────────────────────────


def next_picking_name(db: Session, picking_type: StockPickingType) -> str:
    """Allocate the next reference for this operation type — drawn from the sequence."""
    draw = sequences_services.next_by_id(
        db, picking_type.sequence_id, company_id=picking_type.company_id
    )
    return draw.formatted


# ── Derived state ─────────────────────────────────────────────────────────────


def recompute_picking_state(picking: StockPicking) -> None:
    """Derive the picking's state from its moves.

    Rules, in the order they're checked:
      * no moves at all           -> draft (an empty receipt isn't confirmed)
      * every move cancelled      -> cancel
      * every live move done      -> done
      * anything still open       -> the lowest state among them

    Never call this with a state you want; it reads the moves and tells you.
    """
    moves = list(picking.moves)
    if not moves:
        picking.state = PickingState.draft
        return

    # A two-step transfer derives from NET sent and received rather than from
    # each move's own state, because an undo is a second done move rather than
    # an edit of the first (NAP-188).
    from .transit import derive_two_step_state, is_two_step

    if is_two_step(picking):
        picking.state = derive_two_step_state(picking)
        return

    live = [m for m in moves if m.state != PickingState.cancel]
    if not live:
        picking.state = PickingState.cancel
        return

    if all(m.state == PickingState.done for m in live):
        picking.state = PickingState.done
    elif any(m.state == PickingState.draft for m in live):
        picking.state = PickingState.draft
    else:
        picking.state = PickingState.confirmed


# ── Lookup & scoping ──────────────────────────────────────────────────────────


def _label(code: PickingTypeCode) -> str:
    """What to call this thing in a message the operator will read."""
    if code == PickingTypeCode.outgoing:
        return "delivery"
    if code == PickingTypeCode.internal:
        return "internal transfer"
    return "receipt"


def _get_picking(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    code: PickingTypeCode | None = None,
    *,
    lock: bool = False,
) -> StockPicking:
    """Fetch a picking, optionally pinned to one direction.

    Passing ``code`` keeps the two boards genuinely separate: asking the
    deliveries endpoint for a receipt's id is a 404, not a surprise edit of
    someone else's document.

    ``lock`` takes the row FOR UPDATE, and Validate is the caller that needs it:
    it reads the state and then acts on it, so without the lock those two steps
    straddle another transaction's commit. Two simultaneous Validates both saw
    ``draft``, both applied every quant change and both posted an entry —
    doubling on-hand, silently, with numbers that looked plausible (NAP-177).

    Read paths deliberately leave it off. Locking a picking to display it would
    make the board block on any transfer mid-validation.
    """
    query = db.query(StockPicking).filter_by(id=picking_id, company_id=company_id)
    if code is not None:
        query = query.filter(StockPicking.picking_type_code == code)
    if lock:
        # populate_existing so the locked read refreshes the instance rather
        # than handing back whatever the identity map already held — reading the
        # committed truth is the entire point of waiting for the lock.
        query = query.with_for_update().populate_existing()
    picking = query.first()
    if picking is None:
        _not_found(_label(code).capitalize() if code else "Transfer")
    return picking


def _operation_type(
    db: Session,
    company_id: UUID,
    code: PickingTypeCode,
    picking_type_id: UUID | None = None,
) -> StockPickingType:
    """Which operation type this transfer runs through.

    Named explicitly when a tenant has more than one warehouse; otherwise the
    default warehouse's type, falling back to any of the right direction so a
    tenant whose warehouses predate `is_default` still works (NAP-142).
    """
    if picking_type_id is not None:
        chosen = (
            db.query(StockPickingType)
            .filter_by(id=picking_type_id, company_id=company_id)
            .first()
        )
        if chosen is None:
            _not_found("Operation type")
        if chosen.code != code:
            _invalid(
                f"'{chosen.name}' is a {_label(chosen.code)} operation type, "
                f"so it cannot be used for a {_label(code)}."
            )
        return chosen

    query = db.query(StockPickingType).filter_by(company_id=company_id, code=code)

    # A warehouse can hold several types in one direction ("Receipts" and
    # "Returns" are both incoming), so "the first one found" is not an answer.
    # The warehouse nominates which of its types is the everyday one.
    warehouse = (
        db.query(StockWarehouse)
        .filter_by(company_id=company_id, is_default=True)
        .first()
    )
    picking_type = None
    if warehouse is not None:
        # A warehouse nominates an everyday in- and out-type, but has no column
        # for an internal one — so an internal transfer skips straight to "any
        # internal type belonging to this warehouse" below.
        nominated = {
            PickingTypeCode.incoming: warehouse.in_type_id,
            PickingTypeCode.outgoing: warehouse.out_type_id,
        }.get(code)
        if nominated is not None:
            picking_type = query.filter(StockPickingType.id == nominated).first()
        if picking_type is None:
            picking_type = query.filter(
                StockPickingType.warehouse_id == warehouse.id
            ).first()

    picking_type = picking_type or query.first()
    if picking_type is None:
        _invalid(
            f"This company has no {_label(code)} operation type yet. Create a "
            "warehouse under Inventory → Configuration → Warehouse Management "
            "→ Warehouses, which sets one up for you."
        )
    return picking_type


# ── Which ends are ours ───────────────────────────────────────────────────────
#
# These three replaced a single `_internal_side_is_source` boolean, and the
# reason is the whole shape of internal transfers.
#
# With only receipts and deliveries, exactly one end of a transfer was ever ours
# and the other was always a virtual counterparty, so one question — "is our end
# the source?" — answered everything: which location the operator may edit, which
# side Validate touches, and the sign of the quant change.
#
# An internal transfer has BOTH ends on our own shelves. That breaks the single
# boolean rather than extending it: the answer is no longer one end or the other
# but a pair, and code that asked "is it the source?" and treated `False` as
# "then it's the destination" gets internal transfers backwards. Asking about
# each end separately is what makes all three directions fall out of one rule:
#
#     incoming   src = Vendors      dest = ours       -> increment dest
#     outgoing   src = ours         dest = Customers  -> decrement src
#     internal   src = ours         dest = ours       -> both


def _source_is_ours(code: PickingTypeCode) -> bool:
    """Is the SOURCE end one of our own shelves?"""
    return code in (PickingTypeCode.outgoing, PickingTypeCode.internal)


def _dest_is_ours(code: PickingTypeCode) -> bool:
    """Is the DESTINATION end one of our own shelves?"""
    return code in (PickingTypeCode.incoming, PickingTypeCode.internal)


def _ours_count(code: PickingTypeCode) -> int:
    """How many ends of this transfer are our own shelves — 1, or 2 for internal."""
    return int(_source_is_ours(code)) + int(_dest_is_ours(code))


def _resolve_internal_location(
    db: Session, company_id: UUID, location_id: UUID
) -> StockLocation:
    """An end the operator sets must be a real internal shelf of this tenant's.

    Used for whichever ends are ours — a receipt's destination, a delivery's
    source, or both on an internal transfer. A counterparty end never comes
    through here; it is the operation type's to decide.
    """
    location = (
        db.query(StockLocation).filter_by(id=location_id, company_id=company_id).first()
    )
    if location is None:
        _not_found("Shelf")
    if location.usage != LocationUsage.internal:
        _invalid(
            f"'{location.complete_name}' is not a shelf, "
            "so stock cannot be stored there."
        )
    return location


def _resolve_responsible(db: Session, user_id: UUID | None) -> UUID | None:
    """Check that a named Responsible is a real, active user.

    Not scoped by company: `users` is a global table here — the same person can
    hold groups in several tenants — so tenant isolation on this field comes from
    the picking's own ``company_id``, not from the user row.

    An inactive user is refused rather than silently dropped: assigning work to
    someone whose account is switched off is a mistake worth surfacing while the
    operator is still looking at the form.
    """
    if user_id is None:
        return None

    from api.v1.users.models import User

    user = db.query(User).filter_by(id=user_id).first()
    if user is None:
        _not_found("User")
    if not user.active:
        _invalid(
            f"{user.email} is not an active user, so they cannot be made "
            "responsible for this transfer."
        )
    return user.id


def _resolve_variant(db: Session, company_id: UUID, product_id: UUID):
    from api.v1.products.models import ProductVariant

    variant = (
        db.query(ProductVariant).filter_by(id=product_id, company_id=company_id).first()
    )
    if variant is None:
        _not_found("Product")
    return variant


def _assert_counterparty_named(
    code: PickingTypeCode,
    partner_id: UUID | None,
    *,
    is_issue: bool,
    is_return: bool,
) -> None:
    """A receipt names the vendor it is from; a delivery, the customer it is for.

    Without one a document has nobody on the other side, and every board showed
    it as a dash that nothing could ever fill in. Two exceptions, both because
    the document already says who it is with: an issue is for the study or room
    its lines name (NAP-213), and a return takes its original's partner as it
    stands. An internal transfer has no counterparty to name.
    """
    if partner_id is not None or is_issue or is_return:
        return
    if code == PickingTypeCode.incoming:
        _invalid("Pick the vendor this receipt is from.")
    if code == PickingTypeCode.outgoing:
        _invalid(
            "Pick the customer this delivery is for, or issue it to a study or a room."
        )


def _assert_partner_allowed(
    db: Session, company_id: UUID, partner_id: UUID | None, code: PickingTypeCode
) -> None:
    """A receipt is with a vendor; a delivery is with a customer (NAP-138).

    Three things this deliberately does *not* do:

    * It doesn't require a partner. ``None`` is allowed through here, and
      ``_assert_counterparty_named`` decides separately where one is due.
    * It doesn't require exclusivity. Many partners are both a vendor and a
      customer; the question is "do they have the flag we need", not "are they
      only this".
    * It doesn't look at ``is_active``. A partner archived after the fact keeps
      their place on the document rather than invalidating it.

    The picker filters the dropdown for convenience; this is the actual rule.
    """
    if partner_id is None:
        return

    from api.v1.partners.models import Partner

    partner = db.query(Partner).filter_by(id=partner_id, company_id=company_id).first()
    if partner is None:
        # Also the answer for another tenant's partner — it doesn't exist here.
        _not_found("Partner")

    # An internal transfer has no counterparty: both ends are our own shelves, so
    # goods never change hands. Odoo labels the field "Contact" here rather than
    # Receive From / Delivery Address for exactly that reason — whoever is named
    # is a person to ask about the move, not a party to it. So any partner of
    # ours is allowed and no flag is required.
    if code == PickingTypeCode.internal:
        return

    flag, role = (
        ("is_customer", "customer")
        if code == PickingTypeCode.outgoing
        else ("is_vendor", "vendor")
    )
    if not getattr(partner, flag):
        _invalid(
            f"'{partner.name}' is not marked as a {role}, so they cannot be "
            f"set on a {_label(code)}."
        )


# ── Response building ─────────────────────────────────────────────────────────


def _product_name(variant) -> str:
    from api.v1.products.services import _variant_display_name

    return _variant_display_name(variant.template, variant)


def _resolve_line_lot(db: Session, company_id: UUID, variant, data) -> UUID | None:
    """Turn whatever the caller sent into a lot id, or None (NAP-186).

    ``lot_name`` creates the batch when it is new; ``lot_id`` picks an existing
    one. Naming wins if both are sent, because a typed name is the more
    deliberate of the two. ``lot_expiration_date`` rides along with either
    (NAP-209), so the date is typed on the same row as the number.
    """
    from .lots import get_or_create_lot, needs_lot, resolve_lot

    name = (getattr(data, "lot_name", None) or "").strip()
    lot_id = getattr(data, "lot_id", None)
    expires = getattr(data, "lot_expiration_date", None)

    if name:
        if not needs_lot(variant):
            _invalid(
                f"{_product_name(variant)} is not tracked by batch or serial "
                "number, so a batch cannot be set on its lines."
            )
        return get_or_create_lot(db, company_id, variant, name, expires).id

    if lot_id is not None:
        if not needs_lot(variant):
            _invalid(
                f"{_product_name(variant)} is not tracked by batch or serial "
                "number, so a batch cannot be set on its lines."
            )
        lot = resolve_lot(db, company_id, variant, lot_id)
        # Picking a known batch and typing a date is the case where the carton
        # was read after the batch row already existed. Same three rules as
        # creating one by name.
        if expires is not None:
            get_or_create_lot(db, company_id, variant, lot.name, expires)
        return lot.id

    return None


def _line_response(line: StockMoveLine) -> StockMoveLineResponse:
    from .packs import reading as packs_reading

    return StockMoveLineResponse(
        id=line.id,
        move_id=line.move_id,
        product_id=line.product_id,
        product_name=_product_name(line.product),
        qty_done=line.qty_done,
        # What this operation line adds up to in batches (NAP-211).
        qty_done_packs=packs_reading(line.product, line.qty_done),
        lot_name=line.lot.name if line.lot is not None else None,
        lot_expiration_date=(
            line.lot.expiration_date if line.lot is not None else None
        ),
        lot_expired=bool(
            line.lot is not None
            and line.lot.expiration_date
            and line.lot.expiration_date < _date.today()
        ),
        location_id=line.location_id,
        location_name=line.location.complete_name if line.location else None,
        location_dest_id=line.location_dest_id,
        location_dest_name=(
            line.location_dest.complete_name if line.location_dest else None
        ),
        # What this line is actually holding. The field has been on the schema
        # since reservations shipped and was never filled here, so it fell back
        # to its default of zero — the move carried the right figure and the
        # line reported none, which the screen drew as a dash on a delivery that
        # was plainly holding stock (NAP-203).
        reserved_qty=line.reserved_qty or Decimal("0"),
        lot_id=line.lot_id,
    )


def _study_label(move: StockMove) -> str | None:
    """How a study reads on a stock document.

    The number when it has one and the title otherwise — a study has no number
    until it is won (``uq_sr_study_number`` is partial on NOT NULL), and stock
    can be issued to one before that. Falling back to the title keeps the line
    readable instead of showing a blank where the reason should be.
    """
    study = move.study
    if study is None:
        return None
    return study.study_number or study.title


def _move_response(move: StockMove) -> StockMoveResponse:
    from api.v1.products.services import is_inventory_tracked

    from .packs import reading as packs_reading

    variant = move.product
    return StockMoveResponse(
        id=move.id,
        product_id=move.product_id,
        product_name=_product_name(variant),
        product_default_code=variant.default_code,
        product_tmpl_id=variant.product_tmpl_id,
        product_uom_qty=move.product_uom_qty,
        quantity_done=move.quantity_done,
        # Both figures read back in batches when the product comes in them
        # (NAP-211). Demand and done are separate readings on purpose: "5
        # batches ordered, 4 batches + 200 shipped" is the sentence a
        # shortfall actually needs.
        demand_packs=packs_reading(variant, move.product_uom_qty),
        done_packs=packs_reading(variant, move.quantity_done),
        unit_cost=move.unit_cost,
        location_id=move.location_id,
        location_dest_id=move.location_dest_id,
        study_id=move.study_id,
        study_label=_study_label(move),
        room_id=move.room_id,
        room_label=move.room.name if move.room is not None else None,
        state=move.state,
        is_tracked=is_inventory_tracked(variant.template),
        tracking=tracking_of(variant),
        reserved_qty=sum(
            (line.reserved_qty or Decimal("0") for line in move.move_lines),
            Decimal("0"),
        ),
        transit_leg=move.transit_leg,
        move_lines=[_line_response(line) for line in move.move_lines],
    )


def _responsible_name(picking: StockPicking) -> str | None:
    """Who to show as Responsible — see ``services.user_display_name``."""
    from .services import user_display_name

    return user_display_name(picking.responsible)


def _list_item(picking: StockPicking) -> StockPickingListItem:
    return StockPickingListItem(
        id=picking.id,
        name=picking.name,
        origin=picking.origin,
        partner_id=picking.partner_id,
        partner_name=picking.partner.name if picking.partner else None,
        user_id=picking.user_id,
        user_name=_responsible_name(picking),
        picking_type_code=picking.picking_type_code,
        state=picking.state,
        scheduled_date=picking.scheduled_date,
        date_done=picking.date_done,
        location_id=picking.location_id,
        location_name=picking.location.complete_name if picking.location else None,
        location_dest_id=picking.location_dest_id,
        location_dest_name=(
            picking.location_dest.complete_name if picking.location_dest else None
        ),
        backorder_id=picking.backorder_id,
        move_count=len(picking.moves),
        issued_for=_issued_for(picking),
        purchase_order_id=picking.purchase_order_id,
        purchase_order_name=(
            picking.purchase_order.name if picking.purchase_order else None
        ),
    )


def _issued_for(picking: StockPicking) -> str | None:
    """The study or room this transfer's stock was issued for, read off its
    first line that names one — "NAP-8841 · Room 204" when it names both.

    The lines are where the attribution lives (the header has nowhere to keep
    it), and every line raised through the form shares it, so the first one
    answers for the document — the same reading the detail page makes. An
    issue sent to the Consumption location for nobody in particular (an item
    request with no study) reads "Internal use".
    """
    move = next((m for m in picking.moves if m.study_id or m.room_id), None)
    if move is None:
        from .consumption import INTERNAL_USE

        dest = picking.location_dest
        if dest is not None and dest.usage == LocationUsage.consumption:
            return INTERNAL_USE
        return None
    room = move.room.name if move.room is not None else None
    return " · ".join(label for label in (_study_label(move), room) if label) or None


def _validated_by(picking: StockPicking):
    """Who completed this transfer — the person, not the Responsible.

    Every move on a transfer is stamped in one Validate call, so the first one
    carrying a user answers for the whole document (NAP-180). Derived rather
    than stored: a second copy of the same fact could only ever disagree with
    the moves, and the moves are what the stock history is built from.

    None until the transfer is validated, and None forever on one that was
    cancelled — nothing moved, so nobody moved it.
    """
    from .services import user_display_name

    move = next((m for m in picking.moves if m.user_id is not None), None)
    if move is None:
        return None, None
    return move.user_id, user_display_name(move.user)


def _returned_by_names(picking: StockPicking) -> list[str]:
    """References of the returns raised against this transfer (NAP-184).

    Shown on the original so the link is navigable in both directions —
    "what did this send back" is as ordinary a question as "what does this
    reverse". Cancelled returns are left out: they sent nothing back.
    """
    from sqlalchemy.orm import object_session

    session = object_session(picking)
    if session is None:  # pragma: no cover - a detached picking has no returns
        return []
    rows = (
        session.query(StockPicking)
        .filter(
            StockPicking.return_of_id == picking.id,
            StockPicking.state != PickingState.cancel,
        )
        .order_by(StockPicking.name)
        .all()
    )
    return [row.name for row in rows]


def _return_state(picking: StockPicking) -> tuple[bool, StockPicking | None]:
    """Whether a return could still send anything back, and the open one if not.

    Asked so the screen can say so before anyone clicks, rather than after: the
    return action greys out with the reason, and points at the open return
    (draft or ready) when that is what is holding the rest. Counts exactly what
    `create_return` would, drafts included, so the two cannot disagree.
    """
    if picking.state != PickingState.done:
        return False, None
    already = _returned_quantities(picking)
    returnable = any(
        move.quantity_done - already.get(move.product_id, Decimal("0")) > 0
        for move in picking.moves
        if move.state != PickingState.cancel
    )
    if returnable:
        return True, None
    from sqlalchemy.orm import object_session

    session = object_session(picking)
    if session is None:  # pragma: no cover - a detached picking has no returns
        return False, None
    pending = (
        session.query(StockPicking)
        .filter(
            StockPicking.return_of_id == picking.id,
            StockPicking.state.notin_([PickingState.cancel, PickingState.done]),
        )
        .order_by(StockPicking.name)
        .first()
    )
    return False, pending


def _picking_response(picking: StockPicking) -> StockPickingResponse:
    base = _list_item(picking)
    # Every move on a transfer shares one entry, so the first one that posted
    # answers for the document.
    entry = next((m.account_move for m in picking.moves if m.account_move_id), None)
    validated_by_id, validated_by_name = _validated_by(picking)

    from .transit import is_two_step, net_received, net_sent

    two_step = is_two_step(picking)
    sent = net_sent(picking) if two_step else Decimal("0")
    received = net_received(picking) if two_step else Decimal("0")
    returnable, pending_return = _return_state(picking)

    return StockPickingResponse(
        **base.model_dump(),
        picking_type_id=picking.picking_type_id,
        backorder_name=(picking.backorder_of.name if picking.backorder_of else None),
        return_of_id=picking.return_of_id,
        return_of_name=(picking.return_of.name if picking.return_of else None),
        returned_by=_returned_by_names(picking),
        returnable=returnable,
        pending_return_id=pending_return.id if pending_return else None,
        pending_return_name=pending_return.name if pending_return else None,
        two_step=two_step,
        qty_sent=sent,
        qty_received=received,
        # What is on the van right now: sent and not yet arrived.
        qty_in_transit=max(sent - received, Decimal("0")),
        account_move_id=entry.id if entry is not None else None,
        account_move_name=entry.name if entry is not None else None,
        validated_by_id=validated_by_id,
        validated_by_name=validated_by_name,
        origin_document=picking.origin_document,
        origin_document_name=picking.origin_document_name,
        moves=[_move_response(m) for m in picking.moves],
    )


# ── Source document, as a file ────────────────────────────────────────────────

# A PO, a delivery note, a vendor's invoice. Same pipeline as profile pictures
# and support attachments: libmagic decides what the file really is and the
# extension comes from that, never from the filename the browser sent.
_ORIGIN_DOC_MIMES = {"application/pdf", "image/jpeg", "image/png"}
# SEC-007. The same 5 MB ceiling every other upload in the app uses.
_ORIGIN_DOC_MAX_BYTES = 5 * 1024 * 1024


def attach_origin_document(
    db: Session, company_id: UUID, picking_id: UUID, code: PickingTypeCode, upload
) -> StockPickingResponse:
    """Put the source document itself on the transfer.

    `origin` is a reference someone types. That works when the vendor quotes a
    number and not at all when they email a PDF, which is the common case: the
    operator types something approximate and files the real thing somewhere
    else, and the two drift apart. The file lives on the document it belongs to
    instead.

    Replacing one deletes the old bytes. Keeping them would leave an orphan
    nobody can reach and nobody knows to clean up.
    """
    from core.file_validation import validate_file_size, validate_upload
    from core.storage import delete_by_public_url, public_url_for, store_upload

    picking = _get_picking(db, company_id, picking_id, code)
    _assert_paperwork_open(picking)

    validate_file_size(upload, _ORIGIN_DOC_MAX_BYTES)
    _, ext = validate_upload(upload, _ORIGIN_DOC_MIMES)
    backend, key, _size = store_upload(upload, subdir="stock_origin_docs", ext=ext)

    previous = picking.origin_document
    picking.origin_document = public_url_for(backend, key)
    # The stored name is a UUID; "PO-1188.pdf" is the only part worth showing.
    picking.origin_document_name = (upload.filename or f"document.{ext}")[:255]
    safe_commit(db)
    _delete_if_unused(db, previous, delete_by_public_url)

    db.refresh(picking)
    return _picking_response(picking)


def _assert_paperwork_open(picking: StockPicking) -> None:
    """The source document is settled with the goods: a validated or cancelled
    transfer keeps the file it closed with. Attach and Remove skipped the guard
    every other header change goes through, so a validated receipt could lose
    the only source it had (2026-10-22)."""
    label = _label(picking.picking_type_code)
    if picking.state == PickingState.done:
        _conflict(f"This {label} is already validated and can no longer be changed.")
    if picking.state == PickingState.cancel:
        _conflict(f"This {label} was cancelled and can no longer be changed.")


def _delete_if_unused(db: Session, url: str | None, delete) -> None:
    """A backorder copies its original's file reference, so the two share the
    bytes. Replacing or removing the file on one used to delete the other's as
    well (found 2026-10-22); the bytes now go only once no transfer points at
    them."""
    if not url:
        return
    if db.query(StockPicking.id).filter(StockPicking.origin_document == url).first():
        return
    delete(url)


def remove_origin_document(
    db: Session, company_id: UUID, picking_id: UUID, code: PickingTypeCode
) -> StockPickingResponse:
    """Take the file off again, bytes and all."""
    from core.storage import delete_by_public_url

    picking = _get_picking(db, company_id, picking_id, code)
    _assert_paperwork_open(picking)

    previous = picking.origin_document
    picking.origin_document = None
    picking.origin_document_name = None
    safe_commit(db)
    _delete_if_unused(db, previous, delete_by_public_url)

    db.refresh(picking)
    return _picking_response(picking)


# ── Create / read / update ────────────────────────────────────────────────────


def _line_endpoints(
    db: Session, picking: StockPicking, data: StockMoveCreate
) -> tuple[UUID, UUID]:
    """Where one line's goods come from and go to.

    Both ends default to the picking header's, and any override is validated as a
    real internal shelf of ours before it is accepted — a line can move our end,
    never the counterparty's.

    The two single-ended directions accept our shelf in EITHER field, because
    with one editable end there is no ambiguity about which end is being named.
    That tolerance predates internal transfers and callers rely on it. An
    internal transfer has two ends of its own, so there each field means exactly
    the end it names.
    """
    code = picking.picking_type_code
    src, dest = picking.location_id, picking.location_dest_id

    if _ours_count(code) == 2:
        if data.location_id:
            src = _resolve_internal_location(
                db, picking.company_id, data.location_id
            ).id
        if data.location_dest_id:
            dest = _resolve_internal_location(
                db, picking.company_id, data.location_dest_id
            ).id
        return src, dest

    override = data.location_id or data.location_dest_id
    if override:
        ours = _resolve_internal_location(db, picking.company_id, override).id
        if _source_is_ours(code):
            src = ours
        else:
            dest = ours

    # Stock issued for a study or a room is consumed, so it does not go to
    # Customers — nobody received it and no invoice is coming (NAP-213). The
    # counterparty end swaps to the shared Consumption endpoint instead, which
    # is what keeps a location-based reading of the history honest.
    #
    # Only on a single-ended direction, and only the end that is not ours: an
    # internal transfer has two of our own shelves and no counterparty to
    # replace. If seeding has not run there is no Consumption location, and the
    # line falls back to the header rather than failing — an attribution is
    # worth recording even when the endpoint is not yet there.
    if (data.study_id or data.room_id) and not _dest_is_ours(code):
        from .consumption import consumption_location

        endpoint = consumption_location(db)
        if endpoint is not None:
            dest = endpoint.id

    return src, dest


def _add_move(
    db: Session,
    picking: StockPicking,
    data: StockMoveCreate,
) -> StockMove:
    """Add a demand line, plus the operation line the operator will edit.

    The line is prefilled with the full demand: the common case is "everything
    arrived / everything shipped", so the operator only touches it when reality
    disagrees.
    """
    variant = _resolve_variant(db, picking.company_id, data.product_id)
    src, dest = _line_endpoints(db, picking, data)

    from .lots import is_serial

    lot_id = _resolve_line_lot(db, picking.company_id, variant, data)

    # What this is being used for (NAP-213). Company-scoped before it is
    # stored — another tenant's study reads as absent, not forbidden.
    from .consumption import assert_allowed

    assert_allowed(db, picking.company_id, study_id=data.study_id, room_id=data.room_id)

    # Batches in, units stored (NAP-211). The one place this conversion
    # happens: past here every figure is units, which is what reservations,
    # FEFO, backorders, the ledger and valuation all read. A batch count
    # reaching any of them would be a second truth to keep in step.
    demand = data.product_uom_qty
    if data.qty_unit == "batches":
        from .packs import to_units

        try:
            demand = to_units(demand, variant)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    move = StockMove(
        company_id=picking.company_id,
        picking_id=picking.id,
        product_id=variant.id,
        product_uom_qty=demand,
        location_id=src,
        location_dest_id=dest,
        study_id=data.study_id,
        room_id=data.room_id,
        state=PickingState.draft,
        # Prefilled from the product's current cost so the common case needs no
        # typing; on a receipt it's editable, because that's where a genuinely
        # new price enters (NAP-140).
        unit_cost=(
            data.unit_cost
            if data.unit_cost is not None
            else Decimal(str(variant.standard_price or 0))
        ),
    )
    db.add(move)
    db.flush()

    # A serial identifies one physical item, so its pre-filled line is 1 however
    # much was ordered — the operator adds a line per serial. Everything else
    # pre-fills the full demand, because "all of it arrived" is the common case
    # and the operator should only have to touch it when reality disagrees.
    prefill = Decimal("1") if is_serial(variant) else demand

    db.add(
        StockMoveLine(
            company_id=picking.company_id,
            move_id=move.id,
            picking_id=picking.id,
            product_id=variant.id,
            qty_done=prefill,
            lot_id=lot_id,
            location_id=src,
            location_dest_id=dest,
        )
    )
    db.flush()
    return move


def _picking_endpoints(
    db: Session,
    company_id: UUID,
    picking_type: StockPickingType,
    data: StockPickingCreate,
    code: PickingTypeCode,
) -> tuple[StockLocation, StockLocation]:
    """The header's two ends, from the operation type plus any override.

    An end that is ours may be overridden; a counterparty end may not, because
    which virtual location a receipt arrives from is a property of the operation
    type, not a per-document choice.
    """

    def ours(location_id: UUID | None, side: str) -> StockLocation:
        if location_id:
            return _resolve_internal_location(db, company_id, location_id)
        default = (
            db.query(StockLocation)
            .filter_by(id=getattr(picking_type, f"default_location_{side}_id"))
            .first()
            if getattr(picking_type, f"default_location_{side}_id")
            else None
        )
        if default is None:
            _invalid(f"The {_label(code)} operation type has no default shelf.")
        return default

    def theirs(side: str) -> StockLocation:
        location_id = getattr(picking_type, f"default_location_{side}_id")
        counterparty = (
            db.query(StockLocation).filter_by(id=location_id).first()
            if location_id
            else None
        )
        if counterparty is None:
            _invalid(f"The {_label(code)} operation type has no counterpart location.")
        return counterparty

    if _ours_count(code) == 2:
        # Both ends editable and independent. Falling back to the type's own
        # pair keeps a transfer created with no locations at all workable.
        return (
            ours(data.location_id, "src"),
            ours(data.location_dest_id, "dest"),
        )

    # One end ours, one theirs. The override arrives in either field — see
    # `_line_endpoints` for why that tolerance exists.
    override = data.location_id or data.location_dest_id
    if _source_is_ours(code):
        return ours(override, "src"), theirs("dest")
    return theirs("src"), ours(override, "dest")


def create_picking(
    db: Session,
    company_id: UUID,
    data: StockPickingCreate,
    code: PickingTypeCode,
    *,
    created_by: UUID | None = None,
) -> StockPickingResponse:
    """Open a draft transfer in the given direction.

    Receipts pull their default endpoints straight off the operation type
    (Vendors → WH/Stock); deliveries run the same way in reverse
    (WH/Stock → Customers); an internal transfer takes both ends from the type
    (Input → Stock by default) because both are shelves of ours.

    ``created_by`` is who Responsible falls back to when the request names
    nobody, matching Odoo's ``default=lambda self: self.env.user``. The caller
    passes it rather than this reading the request, so the service stays callable
    from a script or a test without a token.
    """
    picking_type = _operation_type(db, company_id, code, data.picking_type_id)
    _assert_counterparty_named(
        code,
        data.partner_id,
        is_issue=any(m.study_id or m.room_id for m in data.moves),
        is_return=False,
    )
    _assert_partner_allowed(db, company_id, data.partner_id, code)
    _assert_origin_not_an_order(db, company_id, code, data.origin)
    responsible_id = _resolve_responsible(db, data.user_id) or created_by

    src, dest = _picking_endpoints(db, company_id, picking_type, data, code)

    picking = StockPicking(
        company_id=company_id,
        name=next_picking_name(db, picking_type),
        origin=data.origin,
        picking_type_id=picking_type.id,
        picking_type_code=code,
        state=PickingState.draft,
        location_id=src.id,
        location_dest_id=dest.id,
        partner_id=data.partner_id,
        user_id=responsible_id,
        scheduled_date=data.scheduled_date,
    )
    db.add(picking)
    db.flush()

    for move_data in data.moves:
        _add_move(db, picking, move_data)

    # A two-step type turns each move into a send leg and a receive leg, so both
    # halves of the journey are documents in their own right (NAP-188).
    if code == PickingTypeCode.internal and getattr(picking_type, "two_step", False):
        from .transit import split_into_legs

        split_into_legs(db, picking)

    recompute_picking_state(picking)
    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


class TransferView(str, enum.Enum):
    """The narrower cuts the Overview cards link through to.

    All three mean *open* work — draft or confirmed — because that is what the
    cards count, and a board that disagreed with its card would be a figure
    nobody trusts. ``late`` uses the same calendar-day cutoff as the card.
    """

    open = "open"
    late = "late"
    backorders = "backorders"


def pickings_query(
    company_id: UUID,
    code: PickingTypeCode,
    *,
    states: list[PickingState] | None = None,
    partner_id: UUID | None = None,
    picking_type_id: UUID | None = None,
    q: str | None = None,
    view: TransferView | None = None,
) -> Select:
    """One board's transfers, newest scheduled first, filtered in SQL.

    A Select rather than rows, so the endpoint pages it with LIMIT/OFFSET: a
    receipts board grows for as long as the tenant trades, and loading every
    transfer to show fifty was what made the board slow to open.

    The relationships a row displays are loaded per page in one query each
    rather than one query per row.
    """
    from sqlalchemy import or_, select
    from sqlalchemy.orm import selectinload

    from api.v1.partners.models import Partner

    from .warehouses import _start_of_today

    stmt = (
        select(StockPicking)
        .where(
            StockPicking.company_id == company_id,
            StockPicking.picking_type_code == code,
        )
        .options(
            selectinload(StockPicking.partner),
            selectinload(StockPicking.responsible),
            selectinload(StockPicking.location),
            selectinload(StockPicking.location_dest),
            selectinload(StockPicking.purchase_order),
            # The study and room too, for the row's `issued_for`.
            selectinload(StockPicking.moves).selectinload(StockMove.study),
            selectinload(StockPicking.moves).selectinload(StockMove.room),
        )
    )
    if states:
        stmt = stmt.where(StockPicking.state.in_(states))
    if picking_type_id is not None:
        # What the Overview cards link through to (NAP-157). Filters on the
        # type, not the direction, so a tenant with "Receipts" and "Returns"
        # can see one without the other. An unknown id matches nothing, same
        # rule as partner_id below.
        stmt = stmt.where(StockPicking.picking_type_id == picking_type_id)
    if partner_id is not None:
        # An unknown id simply matches nothing — the board is a view, not a
        # place to discover that a partner was deleted.
        stmt = stmt.where(StockPicking.partner_id == partner_id)
    if view is not None:
        stmt = stmt.where(
            StockPicking.state.in_((PickingState.draft, PickingState.confirmed))
        )
        if view == TransferView.late:
            stmt = stmt.where(StockPicking.scheduled_date < _start_of_today())
        elif view == TransferView.backorders:
            stmt = stmt.where(StockPicking.backorder_id.isnot(None))
    if q and q.strip():
        # The board's one search box answers for the partner too (NAP-216),
        # so the name is matched here rather than on whichever page is loaded.
        # And for the purchase order through its link, not only through the
        # number copied into `origin`.
        from api.v1.purchase.models import PurchaseOrder
        from core.search import ilike_any

        stmt = stmt.where(
            or_(
                ilike_any(q, StockPicking.name, StockPicking.origin),
                StockPicking.partner.has(ilike_any(q, Partner.name)),
                StockPicking.purchase_order.has(ilike_any(q, PurchaseOrder.name)),
            )
        )
    # `id` last so a page boundary never splits two transfers scheduled at the
    # same moment differently from one request to the next.
    return stmt.order_by(
        StockPicking.scheduled_date.desc(), StockPicking.name, StockPicking.id
    )


def picking_list_items(pickings) -> list[StockPickingListItem]:
    """The page transformer for ``pickings_query``: rows for this page only."""
    return [_list_item(p) for p in pickings]


def get_picking(
    db: Session, company_id: UUID, picking_id: UUID, code: PickingTypeCode
) -> StockPickingResponse:
    return _picking_response(_get_picking(db, company_id, picking_id, code))


def _assert_editable(picking: StockPicking) -> None:
    label = _label(picking.picking_type_code)
    if picking.state == PickingState.done:
        _conflict(f"This {label} is already validated and can no longer be changed.")
    if picking.state == PickingState.cancel:
        _conflict(f"This {label} was cancelled and can no longer be changed.")
    if picking.state == PickingState.in_transit:
        _conflict(
            f"This {label} is in transit — the goods are already moving. Undo "
            "the send first if it needs changing."
        )


def _assert_po_receipt_unchanged(picking: StockPicking, changes: dict) -> None:
    """A receipt raised from a purchase order keeps the order's number and
    vendor. Either one typed over would leave a receipt that reads as coming
    from somewhere else while Purchase still counts it against the order."""
    if picking.purchase_order_id is None:
        return
    order = picking.purchase_order
    number = order.name if order is not None else picking.origin
    if "origin" in changes and (changes["origin"] or None) != picking.origin:
        raise field_error(
            "origin", f"This receipt comes from {number}; its source can't be changed."
        )
    if "partner_id" in changes and changes["partner_id"] != picking.partner_id:
        raise field_error(
            "partner_id",
            f"This receipt comes from {number}; its vendor is the order's.",
        )


def _assert_receipt_has_source(picking: StockPicking) -> None:
    """A receipt names where its goods came from before it is validated (Nii,
    2026-10-22): a reference, the document itself, or both. Asked at Validate,
    not at creation, because the paperwork may still be on its way when the
    receipt is opened. A receipt raised from a purchase order carries the
    order's number, a backorder copies its original's, and a customer return
    names the delivery it reverses, so only a receipt made by hand can be
    without one."""
    if (picking.origin or "").strip() or picking.origin_document:
        return
    raise field_error(
        "origin",
        "Add the source document before validating: its reference or the file.",
    )


def _assert_origin_not_an_order(
    db: Session, company_id: UUID, code: PickingTypeCode, origin: str | None
) -> None:
    """A receipt typed by hand must not name a purchase order. Purchase counts
    only what arrives through the order's own receipt, so a hand-made one
    naming it would leave the order still waiting for goods already on the
    shelf — and its Receive button would take them in a second time."""
    if code != PickingTypeCode.incoming or not origin or not origin.strip():
        return
    from sqlalchemy import func

    from api.v1.purchase.models import PurchaseOrder

    order = (
        db.query(PurchaseOrder.name)
        .filter(
            PurchaseOrder.company_id == company_id,
            func.lower(PurchaseOrder.name) == origin.strip().lower(),
        )
        .first()
    )
    if order is not None:
        raise field_error(
            "origin",
            f"{order.name} is a purchase order. Receive it from the order so "
            "it counts as received.",
        )


def update_picking(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    data: StockPickingUpdate,
    code: PickingTypeCode,
) -> StockPickingResponse:
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    changes = data.model_dump(exclude_unset=True)
    _assert_po_receipt_unchanged(picking, changes)
    if "origin" in changes and picking.purchase_order_id is None:
        _assert_origin_not_an_order(
            db, company_id, picking.picking_type_code, changes["origin"]
        )
    if "partner_id" in changes:
        # Clearing it is the one way an existing draft could lose its vendor or
        # customer; a document that never had one is left to be filled in.
        from .consumption import is_consumed

        _assert_counterparty_named(
            code,
            changes["partner_id"],
            is_issue=any(is_consumed(m) for m in picking.moves),
            is_return=picking.return_of_id is not None,
        )
        _assert_partner_allowed(db, company_id, changes["partner_id"], code)
    if changes.get("user_id") is not None:
        _resolve_responsible(db, changes["user_id"])

    src_change = changes.pop("location_id", None)
    dest_change = changes.pop("location_dest_id", None)
    two_ended = _ours_count(picking.picking_type_code) == 2

    if two_ended:
        # Both ends are ours and independent, so each is applied to the end it
        # names — collapsing them here would silently move the wrong shelf.
        _move_header_end(db, company_id, picking, src_change, is_source=True)
        _move_header_end(db, company_id, picking, dest_change, is_source=False)
    else:
        override = src_change or dest_change
        _move_header_end(
            db,
            company_id,
            picking,
            override,
            is_source=_source_is_ours(picking.picking_type_code),
        )

    for key, value in changes.items():
        setattr(picking, key, value)

    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def _move_header_end(
    db: Session,
    company_id: UUID,
    picking: StockPicking,
    location_id: UUID | None,
    *,
    is_source: bool,
) -> None:
    """Point one end of the header at a new shelf, dragging its lines along.

    Every line still sitting on the old shelf follows; a line the operator has
    already pointed somewhere else keeps its own choice. Without the drag the
    header would claim one destination while its lines wrote to another.
    """
    if not location_id:
        return

    internal = _resolve_internal_location(db, company_id, location_id)
    field = "location_id" if is_source else "location_dest_id"
    old = getattr(picking, field)

    for move in picking.moves:
        for row in (move, *move.move_lines):
            if getattr(row, field) == old:
                setattr(row, field, internal.id)

    setattr(picking, field, internal.id)


def add_picking_move(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    data: StockMoveCreate,
    code: PickingTypeCode,
) -> StockPickingResponse:
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    _add_move(db, picking, data)

    # A delivery holds stock while it is open, so a product added to one has to
    # be held too — otherwise it is short at validate and nothing said so.
    from .reservations import reserve_picking, reserves_stock

    if picking.state == PickingState.confirmed and reserves_stock(picking):
        reserve_picking(db, picking)

    recompute_picking_state(picking)
    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def delete_picking_move(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    move_id: UUID,
    code: PickingTypeCode,
) -> StockPickingResponse:
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    move = db.query(StockMove).filter_by(id=move_id, picking_id=picking.id).first()
    if move is None:
        _not_found("Move")

    # Give the hold back before the rows that record it are gone. Deleting the
    # move cascades its lines away, and each line's stored `reserved_qty` is the
    # only record of what it took — losing it strands the quant's reservation
    # with no document left pointing at it (NAP-189).
    from .reservations import release_lines

    release_lines(db, list(move.move_lines))

    db.delete(move)
    db.flush()
    db.refresh(picking)
    recompute_picking_state(picking)
    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def update_picking_move(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    move_id: UUID,
    data: StockMoveUpdate,
    code: PickingTypeCode,
) -> StockPickingResponse:
    """Change what was asked for.

    Demand and the done figure start equal, because "all of it arrived" is the
    common case (`_add_move`). So a demand corrected before anyone has touched
    the done figure drags that untouched prefill along with it — correcting an
    order of 200 to 300 must not leave Received quietly reading 200.

    A done figure that already differs is left alone: that difference is the
    operator telling us what actually turned up, and it is not ours to discard.
    Same for a move split across batches — several lines mean several deliberate
    figures.
    """
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    move = db.query(StockMove).filter_by(id=move_id, picking_id=picking.id).first()
    if move is None:
        _not_found("Move")

    changes = data.model_dump(exclude_unset=True)
    if changes.get("product_uom_qty") is not None:
        was = move.product_uom_qty
        move.product_uom_qty = changes["product_uom_qty"]
        lines = move.move_lines
        if len(lines) == 1 and lines[0].qty_done == was:
            lines[0].qty_done = move.product_uom_qty
    db.flush()

    # The hold follows the figures, for the same reason a line edit re-reserves:
    # the pass releases before it takes, so re-running it converges.
    from .reservations import reserve_picking, reserves_stock

    if picking.state == PickingState.confirmed and reserves_stock(picking):
        reserve_picking(db, picking)

    recompute_picking_state(picking)
    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def update_move_line(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    line_id: UUID,
    data: StockMoveLineUpdate,
    code: PickingTypeCode,
) -> StockPickingResponse:
    """Edit the quantity and which shelf it lands on / comes off.

    The editable location follows the direction: a receipt sets where goods go, a
    delivery sets where they're picked from, and an internal transfer sets both.
    For the two single-ended directions the shelf arrives as either
    `location_id` or `location_dest_id` and is applied to whichever end is
    genuinely ours; for an internal transfer each field means the end it names.
    """
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    line = db.query(StockMoveLine).filter_by(id=line_id, picking_id=picking.id).first()
    if line is None:
        _not_found("Operation line")

    changes = data.model_dump(exclude_unset=True)
    # Keep the parent move in step while it has one line; with several, the
    # lines are the truth and the move keeps its default.
    rows = (line, line.move) if len(line.move.move_lines) == 1 else (line,)

    if _ours_count(picking.picking_type_code) == 2:
        for field in ("location_id", "location_dest_id"):
            if changes.get(field):
                internal = _resolve_internal_location(db, company_id, changes[field])
                for row in rows:
                    setattr(row, field, internal.id)
    else:
        override = changes.get("location_id") or changes.get("location_dest_id")
        if override:
            internal = _resolve_internal_location(db, company_id, override)
            field = (
                "location_id"
                if _source_is_ours(picking.picking_type_code)
                else "location_dest_id"
            )
            for row in rows:
                setattr(row, field, internal.id)

    if "qty_done" in changes and changes["qty_done"] is not None:
        line.qty_done = changes["qty_done"]

    # An explicit null clears the lot; a name or an id sets it. Only touched
    # when the caller actually sent one of the two fields, so editing a
    # quantity never silently drops the batch (NAP-186).
    if "lot_name" in changes or "lot_id" in changes:
        if changes.get("lot_name") is None and changes.get("lot_id") is None:
            line.lot_id = None
        else:
            line.lot_id = _resolve_line_lot(db, company_id, line.product, data)
    elif changes.get("lot_expiration_date") is not None and line.lot_id is not None:
        # The date on its own, for the batch already on this line (NAP-209).
        # Goods first, paperwork after: the number goes on at the loading bay
        # and the date is read off the carton a minute later. Without this the
        # date would be silently dropped, because the branch above only runs
        # when the batch itself was sent.
        from .lots import get_or_create_lot

        get_or_create_lot(
            db,
            company_id,
            line.product,
            line.lot.name,
            changes.get("lot_expiration_date"),
        )
    # One product, one price — so the cost belongs to the move even though it
    # is edited from the line's row (NAP-140).
    if "unit_cost" in changes and changes["unit_cost"] is not None:
        line.move.unit_cost = changes["unit_cost"]

    # Editing a confirmed delivery re-holds to match the new figures (NAP-189).
    # Reducing a line from 10 to 4 must give 6 back, and the reservation pass
    # releases before it takes, so re-running it converges rather than stacking.
    from .reservations import reserve_picking, reserves_stock

    if picking.state == PickingState.confirmed and reserves_stock(picking):
        reserve_picking(db, picking)

    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def add_move_line(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    move_id: UUID,
    data,
    code: PickingTypeCode,
) -> StockPickingResponse:
    """Split a move across batches by giving it another line (NAP-186).

    One move, several lines, one per lot — which is what the shape has always
    allowed and nothing until now produced. ``StockMove.quantity_done`` already
    sums its lines, so demand-versus-done and backorders need no change.

    Each line keeps its own ends, defaulting to the move's, so a receipt can put
    batch A on one shelf and batch B on another in a single transfer.

    With ``split_from_line_id`` the new batch is carved out of that line rather
    than added on top, because a receipt prefills its one line with everything
    ordered: 20 arriving as 12 of A and 8 of B must end as 12 + 8, not 20 + 8.
    Only the part past the demand is taken, so on a short delivery the figure
    the operator already typed stays as it is.
    """
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    move = db.query(StockMove).filter_by(id=move_id, picking_id=picking.id).first()
    if move is None:
        _not_found("Move")

    variant = move.product

    # Checked before the lot is resolved, so a refused split does not leave a
    # new batch behind in the register.
    source = None
    overflow = Decimal("0")
    if data.split_from_line_id is not None:
        source = next(
            (ln for ln in move.move_lines if ln.id == data.split_from_line_id), None
        )
        if source is None:
            _not_found("Operation line")
        done = sum(
            (ln.qty_done or Decimal("0") for ln in move.move_lines), Decimal("0")
        )
        overflow = max(Decimal("0"), done + data.qty_done - move.product_uom_qty)
        held = source.qty_done or Decimal("0")
        if overflow >= held:
            _invalid(
                f"That line only has {held.normalize():f} to split. "
                "Enter less for the new batch, or raise the demand if more arrived."
            )

    lot_id = _resolve_line_lot(db, company_id, variant, data)
    if source is not None:
        source.qty_done -= overflow

    src = move.location_id
    dest = move.location_dest_id
    if data.location_id:
        src = _resolve_internal_location(db, company_id, data.location_id).id
    if data.location_dest_id:
        dest = _resolve_internal_location(db, company_id, data.location_dest_id).id

    db.add(
        StockMoveLine(
            company_id=company_id,
            move_id=move.id,
            picking_id=picking.id,
            product_id=variant.id,
            qty_done=data.qty_done,
            lot_id=lot_id,
            location_id=src,
            location_dest_id=dest,
        )
    )
    db.flush()

    # A line added to a confirmed delivery must be held for like any other
    # (NAP-189).
    from .reservations import reserve_picking, reserves_stock

    if picking.state == PickingState.confirmed and reserves_stock(picking):
        db.refresh(picking)
        reserve_picking(db, picking)

    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def delete_move_line(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    line_id: UUID,
    code: PickingTypeCode,
) -> StockPickingResponse:
    """Drop one batch line. The last line on a move may not be removed —
    a move with no lines has nothing to validate, and deleting the move is the
    honest way to say "not this product after all"."""
    picking = _get_picking(db, company_id, picking_id, code)
    _assert_editable(picking)

    line = db.query(StockMoveLine).filter_by(id=line_id, picking_id=picking.id).first()
    if line is None:
        _not_found("Operation line")
    if len(line.move.move_lines) <= 1:
        _conflict(
            "This is the move's only line. Remove the product from the transfer "
            "instead."
        )

    # The line's own `reserved_qty` is the only record of what it took from the
    # quant. Delete it first and the hold is stranded with no owner (NAP-189).
    from .reservations import release_lines, reserves_stock

    if reserves_stock(picking):
        release_lines(db, [line])

    db.delete(line)
    db.flush()
    safe_commit(db)
    db.refresh(picking)
    return _picking_response(picking)


def delete_picking(
    db: Session, company_id: UUID, picking_id: UUID, code: PickingTypeCode
) -> None:
    picking = _get_picking(db, company_id, picking_id, code)
    if picking.state == PickingState.done:
        _conflict(f"A validated {_label(code)} cannot be deleted.")

    # Release before the rows go, or the quant keeps a reservation whose owner
    # no longer exists and nothing can ever give it back (NAP-189).
    from .reservations import release_picking, reserves_stock

    if reserves_stock(picking):
        release_picking(db, picking)

    db.delete(picking)
    safe_commit(db)


# ── Cancel ────────────────────────────────────────────────────────────────────


def cancel_picking(
    db: Session, company_id: UUID, picking_id: UUID, code: PickingTypeCode
) -> StockPickingResponse:
    """Abandon a transfer, keeping the document and its reference (NAP-183).

    ``PickingState.cancel`` existed from the start — derived by
    ``recompute_picking_state``, honoured by ``_assert_editable`` and by
    Validate, and even given a chip in the transfer list. Nothing could ever
    set it. This is what sets it.

    **Cancel the moves and let the state derive.** ``recompute_picking_state``
    already returns ``cancel`` when every live move is cancelled, so this writes
    the moves and asks. Assigning ``picking.state`` directly would be the one
    place in the module where state is typed rather than derived, and that rule
    is what keeps the board from drifting off the data.

    **A validated transfer cannot be cancelled.** Stock has already moved.
    Unwinding it here would be a second stock change with no movement record
    behind it — reversing a completed transfer is a return, which is its own
    document (NAP-184).

    Changes no stock and posts nothing: a cancelled move never moved anything,
    which is also why it keeps a null acting user (NAP-180).
    """
    picking = _get_picking(db, company_id, picking_id, code)
    label = _label(picking.picking_type_code)

    if picking.state == PickingState.done:
        _conflict(
            f"This {label} has already been validated, so it cannot be "
            "cancelled. Return it instead if the goods are going back."
        )
    if picking.state == PickingState.cancel:
        _conflict(f"This {label} is already cancelled.")
    if picking.state == PickingState.in_transit:
        _conflict(
            f"This {label} is in transit, so cancelling it would strand the "
            "goods. Undo the send first."
        )

    # A cancelled document must not keep holding stock (NAP-189).
    from .reservations import release_picking, reserves_stock

    if reserves_stock(picking):
        release_picking(db, picking)

    for move in picking.moves:
        move.state = PickingState.cancel
    db.flush()

    if picking.moves:
        recompute_picking_state(picking)
    else:
        # An empty transfer has nothing to derive a state from —
        # `recompute_picking_state` reads "no moves" as draft, which would make
        # cancelling one silently do nothing. Cancelling an empty draft is still
        # meaningful (keeping the reference is the whole point of cancel over
        # delete), so this is the single place the state is written rather than
        # read off the moves, and only because there are none to read.
        picking.state = PickingState.cancel
    safe_commit(db)
    db.refresh(picking)
    response = _picking_response(picking)
    picking_finished(db, company_id, picking)
    return response


# ── Return ────────────────────────────────────────────────────────────────────


# Which direction sends a transfer back. A receipt came in, so its return goes
# out; a delivery went out, so its return comes in; an internal transfer is
# already both ends ours and simply runs backwards.
_REVERSE_OF = {
    PickingTypeCode.incoming: PickingTypeCode.outgoing,
    PickingTypeCode.outgoing: PickingTypeCode.incoming,
    PickingTypeCode.internal: PickingTypeCode.internal,
}


def _returned_quantities(picking: StockPicking) -> dict[UUID, Decimal]:
    """How much of each product has already gone back on earlier returns.

    Summed over every return of this transfer that has not been cancelled,
    including drafts. Counting only validated ones would let two open returns
    each be filled to the full quantity and both validated — sending back twice
    what ever arrived.

    An open return claims its demand; a validated one, what it actually sent.
    Counting a validated return's demand meant "send back 2 of 6, cancel the
    rest" left the other 4 unreturnable for good ("Everything on this receipt
    has already been returned.", found 2026-10-20).
    """
    from sqlalchemy.orm import object_session

    session = object_session(picking)
    if session is None:  # pragma: no cover - a detached picking has no returns
        return {}

    returns = (
        session.query(StockPicking)
        .filter(
            StockPicking.return_of_id == picking.id,
            StockPicking.state != PickingState.cancel,
        )
        .all()
    )
    already: dict[UUID, Decimal] = {}
    for other in returns:
        for move in other.moves:
            if move.state == PickingState.cancel:
                continue
            claimed = (
                move.quantity_done
                if move.state == PickingState.done
                else (move.product_uom_qty or Decimal("0"))
            )
            already[move.product_id] = already.get(move.product_id, Decimal("0")) + (
                claimed
            )
    return already


def create_return(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    code: PickingTypeCode,
    *,
    created_by: UUID | None = None,
) -> StockPickingResponse:
    """Open a draft that sends a validated transfer's goods back.

    Three things carry this:

    1. **The ends are swapped, not recalculated.** The return's source is the
       original's destination and vice versa. Deriving them fresh from an
       operation type would send the goods to whatever the default counterparty
       happens to be now, which is not necessarily where they came from.

    2. **It is an ordinary draft transfer.** It validates through
       ``validate_picking``, so stock moves by the usual rules, the on-hand
       guard applies, and the journal entry posts by the ordinary rules for its
       direction. A return of a receipt is simply a delivery to a vendor —
       there is no bespoke reversal path, and that is what keeps returns from
       becoming a second way to move stock.

    3. **Quantities default to what actually moved, less anything already sent
       back.** Partial returns are the common case, and a second return must not
       be able to send back what the first one already claimed.

    **The moving average is deliberately not unwound** on a return of a receipt.
    The average absorbed that price when the goods arrived, and later movements
    have already been valued at the result; recomputing it now would restate
    costs that have already been reported. The return posts at what the stock is
    currently carried at, exactly as any outgoing transfer does — which is what
    ``_post_transfer`` already does without being told.
    """
    original = _get_picking(db, company_id, picking_id, code)
    label = _label(original.picking_type_code)

    if original.state != PickingState.done:
        _conflict(
            f"This {label} has not been validated, so there is nothing to "
            "return. Cancel it instead if it is not going ahead."
        )

    reverse_code = _REVERSE_OF[original.picking_type_code]
    picking_type = _operation_type(db, company_id, reverse_code)

    already = _returned_quantities(original)
    outstanding: list[tuple[StockMove, Decimal]] = []
    for move in original.moves:
        if move.state == PickingState.cancel:
            continue
        done = move.quantity_done
        remaining = done - already.get(move.product_id, Decimal("0"))
        if remaining > 0:
            outstanding.append((move, remaining))

    if not outstanding:
        _conflict(f"Everything on this {label} has already been returned.")

    # Swapped, not re-derived — see the docstring.
    returned = StockPicking(
        company_id=company_id,
        name=next_picking_name(db, picking_type),
        origin=original.name,
        picking_type_id=picking_type.id,
        picking_type_code=reverse_code,
        state=PickingState.draft,
        location_id=original.location_dest_id,
        location_dest_id=original.location_id,
        partner_id=original.partner_id,
        user_id=created_by or original.user_id,
        return_of_id=original.id,
    )
    db.add(returned)
    db.flush()

    for move, remaining in outstanding:
        new_move = StockMove(
            company_id=company_id,
            picking_id=returned.id,
            product_id=move.product_id,
            product_uom_qty=remaining,
            # Ends swapped per line too, so a receipt put away on Shelf 3 is
            # returned from Shelf 3 rather than from the header's default.
            location_id=move.location_dest_id,
            location_dest_id=move.location_id,
            state=PickingState.draft,
            # What the goods were booked in at. The return posts at the cost the
            # stock is carried at, but the line keeps the original price so a
            # receipt's return reads back against what was agreed.
            unit_cost=move.unit_cost,
            # The return carries the attribution it is reversing, so a
            # consumption report nets rather than counting the issue and
            # ignoring the come-back. Issuing 100 to a study and returning 20
            # should read as 80 consumed, not 100 (NAP-213).
            study_id=move.study_id,
            room_id=move.room_id,
            # Likewise the purchase order line a receipt's goods came in on:
            # Purchase counts them as no longer received once they go back,
            # so the order can receive the replacement (2026-10-20).
            purchase_order_line_id=move.purchase_order_line_id,
        )
        db.add(new_move)
        db.flush()
        # One return line per original line, so the batches that came in are the
        # batches that go back. Rebuilding a single line would lose which lot
        # was which, and a lot-tracked return would then be unvalidatable.
        #
        # `remaining` is the budget once earlier returns are taken off, so the
        # lines are filled in order until it runs out. Which batch that leaves
        # behind is arbitrary, and deliberately so — the operator edits the
        # draft to send back the batch they actually have in their hands.
        budget = remaining
        for line in move.move_lines:
            if budget <= 0:
                break
            take = min(line.qty_done or Decimal("0"), budget)
            if take <= 0:
                continue
            budget -= take
            db.add(
                StockMoveLine(
                    company_id=company_id,
                    move_id=new_move.id,
                    picking_id=returned.id,
                    product_id=move.product_id,
                    qty_done=take,
                    lot_id=line.lot_id,
                    location_id=line.location_dest_id,
                    location_dest_id=line.location_id,
                )
            )

    db.flush()
    recompute_picking_state(returned)
    safe_commit(db)
    db.refresh(returned)
    return _picking_response(returned)


# ── Validate ──────────────────────────────────────────────────────────────────


def _clamp_to_reserved(db: Session, live_moves) -> None:
    """Shrink each line to what it actually holds, dropping the ones holding
    nothing.

    Only ever called on a document that reserves, and only at validate. What is
    left is what will ship; ``_shortfalls`` then reads demand against it and the
    remainder becomes the backorder, exactly as a short receipt does.

    A line holding nothing is removed rather than left at zero: a zero line
    still has to satisfy the lot rules, so a batch-tracked product with nothing
    held would fail the "every line needs a lot" check with a message about
    batches when the real problem is that there is no stock.
    """
    touched = False
    for move in live_moves:
        for line in list(move.move_lines):
            wanted = line.qty_done or Decimal("0")
            held = line.reserved_qty or Decimal("0")
            if wanted <= held:
                continue
            if held <= 0:
                db.delete(line)
            else:
                line.qty_done = held
            touched = True

    if not touched:
        return

    db.flush()
    # Expire the collections, or every check after this reads the lines that
    # were just deleted: `quantity_done` sums `move_lines`, and a stale
    # collection still holds the removed rows — so a delivery holding nothing
    # would sail past the "nothing to ship" check and fail later on a message
    # about missing batches instead.
    for move in live_moves:
        db.expire(move, ["move_lines"])


def _shortfalls(picking: StockPicking) -> list[BackorderShortfall]:
    """Moves that received less than they asked for."""
    result = []
    for move in picking.moves:
        if move.state == PickingState.cancel:
            continue
        done = move.quantity_done
        missing = (move.product_uom_qty or Decimal("0")) - done
        if missing > 0:
            result.append(
                BackorderShortfall(
                    product_id=move.product_id,
                    product_name=_product_name(move.product),
                    demand=move.product_uom_qty,
                    done=done,
                    missing=missing,
                )
            )
    return result


def _create_backorder(db: Session, picking: StockPicking) -> StockPicking:
    """Open a fresh draft for whatever didn't arrive / didn't ship.

    Linked back via ``backorder_id``, so a backorder that falls short again
    chains and the whole history stays walkable.
    """
    if picking.purchase_order_id is not None:
        # Its moves are done by now; the picking must read done in the
        # database before the backorder takes the order, or the one-open-
        # receipt-per-order index sees two open at once.
        recompute_picking_state(picking)
        db.flush()
    backorder = StockPicking(
        company_id=picking.company_id,
        name=next_picking_name(db, picking.picking_type),
        origin=picking.origin,
        # The backorder is the rest of the SAME order, so it answers to the same
        # paperwork. Copying the reference and dropping the file would leave the
        # second half looking like it came from nowhere.
        origin_document=picking.origin_document,
        origin_document_name=picking.origin_document_name,
        picking_type_id=picking.picking_type_id,
        picking_type_code=picking.picking_type_code,
        state=PickingState.draft,
        location_id=picking.location_id,
        location_dest_id=picking.location_dest_id,
        partner_id=picking.partner_id,
        # Whoever is answerable for the transfer is answerable for the part of
        # it that didn't turn up. Odoo reaches the same answer by copying the
        # picking; missing this left every backorder with no Responsible, which
        # is the one field the create form is careful to default.
        user_id=picking.user_id,
        scheduled_date=picking.scheduled_date,
        backorder_id=picking.id,
        # The rest of a purchase order's receipt is still that order's: without
        # the link the PO never counted it as received and never listed it,
        # and the order read "4 of 6" for good after the last box arrived.
        purchase_order_id=picking.purchase_order_id,
    )
    db.add(backorder)
    db.flush()

    for move in picking.moves:
        if move.state == PickingState.cancel:
            continue
        missing = (move.product_uom_qty or Decimal("0")) - move.quantity_done
        if missing <= 0:
            continue
        new_move = StockMove(
            company_id=picking.company_id,
            picking_id=backorder.id,
            product_id=move.product_id,
            product_uom_qty=missing,
            location_id=move.location_id,
            location_dest_id=move.location_dest_id,
            state=PickingState.draft,
            # The outstanding goods are expected at the price that was agreed,
            # so the backorder inherits it rather than re-reading a cost that
            # this very validation may have just moved (NAP-140).
            unit_cost=move.unit_cost,
            # Issuing 100 to a study and shipping 60 leaves 40 still owed to
            # that study. Dropping the attribution here would quietly make the
            # remainder untagged, and the consumption report would under-count
            # by exactly the amount that was short (NAP-213).
            study_id=move.study_id,
            room_id=move.room_id,
            purchase_order_line_id=move.purchase_order_line_id,
        )
        db.add(new_move)
        db.flush()
        db.add(
            StockMoveLine(
                company_id=picking.company_id,
                move_id=new_move.id,
                picking_id=backorder.id,
                product_id=move.product_id,
                qty_done=missing,
                location_id=move.location_id,
                location_dest_id=move.location_dest_id,
            )
        )
    db.flush()
    recompute_picking_state(backorder)
    return backorder


def _assert_enough_on_hand(db: Session, picking: StockPicking, live_moves) -> None:
    """Nothing can leave a shelf that isn't on it.

    Applies to every transfer whose source is ours — a delivery on its way out,
    and an internal transfer's source just the same, since moving 5 off a shelf
    holding 2 is as impossible as shipping them.

    We guard rather than letting on-hand go negative, and the message points at
    the fix: if more genuinely went out the door, the count was wrong, so adjust
    it (NAP-134) and then ship. Consistent with relocate, which guards the same
    way for the same reason.

    Demand exceeding on-hand is a different thing and stays allowed — the
    operator ships what they have and the rest becomes a backorder.
    """
    from api.v1.products.services import is_inventory_tracked

    from .services import get_available_quantity

    # Several lines can draw on the same shelf, so tally the whole picking
    # before comparing — checking line by line would miss the overdraw.
    wanted: dict[tuple, Decimal] = {}
    for move in live_moves:
        for line in move.move_lines:
            qty = line.qty_done or Decimal("0")
            if qty <= 0 or not is_inventory_tracked(line.product.template):
                continue
            key = (line.product_id, line.location_id, line.lot_id)
            wanted[key] = wanted.get(key, Decimal("0")) + qty

    for (product_id, location_id, lot_id), qty in wanted.items():
        line = next(
            line
            for move in live_moves
            for line in move.move_lines
            if line.product_id == product_id and line.location_id == location_id
        )
        # Locked, not a plain read. This guard and the decrement that follows it
        # are two steps; unlocked, two deliveries of 5 against 5 on hand both
        # passed here and both decremented, leaving -5 — the exact state the
        # guard exists to prevent, and its message ("adjust the counted quantity
        # first") stopped being true (NAP-178).
        available = get_available_quantity(
            db, line.product, line.location, lot_id=lot_id, for_update=True
        )
        if qty > available:
            _invalid(
                f"Only {available} of {_product_name(line.product)} on hand at "
                f"{line.location.complete_name}, but {qty} is going out. "
                "Adjust the counted quantity first if more really went out."
            )


def _receipt_cost_batches(live_moves) -> list[tuple]:
    """Fold a receipt's moves into one (variant, quantity, value) batch per product.

    One receipt can legitimately carry the same product on several moves. With
    one line per move, two moves is exactly how you put 10 on Shelf 1 and 10 on
    Shelf 2 — and each may carry its own price.

    Re-averaging once per move got that wrong. ``recalculate_average_cost``
    weighs the position as it stood BEFORE the receipt, and the quants have not
    moved yet when it runs, so every move read the same pre-receipt total and
    the last one simply overwrote the earlier ones' answer: 10 @ 5 then 10 @ 15
    onto an empty shelf produced 15 instead of 10. The journal entry posts each
    move's own cost, so it then disagreed with on-hand value by the difference —
    a gap in the valuation report that no stock count could ever clear, because
    the quantity was right and only the cost was wrong (NAP-176).

    Folding first makes the average absorb the receipt as the single batch it
    is. Insertion order is the moves' order, so the result is reproducible.
    """
    batches: dict[UUID, list] = {}
    for move in live_moves:
        done = move.quantity_done
        if done <= 0 or not is_valued(move.product):
            continue
        batch = batches.setdefault(
            move.product_id, [move.product, Decimal("0"), Decimal("0")]
        )
        batch[1] += done
        batch[2] += done * Decimal(str(move.unit_cost or 0))
    return [tuple(batch) for batch in batches.values()]


def _post_transfer(
    db: Session,
    company_id: UUID,
    picking: StockPicking,
    live_moves,
    *,
    outgoing: bool,
) -> None:
    """Post the transfer's journal entry and stamp it back onto its moves.

    Both directions book at the cost the stock is actually carried at, which is
    what keeps the valuation account and the on-hand value in step — see
    ``valuation_posting`` for why that isn't always the price paid. A delivery
    uses the cost method's answer at delivery time, so a cost that moved since
    the goods arrived means the delivery books the newer figure.

    Nothing is posted when no move on the transfer is valued, so a tenant that
    never enabled valuation is untouched — no entry, no empty entry, no change.

    The accounts are decided per line (``transfer_rule``): one delivery can carry
    both a sale and an issue to a study, and a return reverses whatever its
    original line booked.
    """
    entries = []
    posted: list[tuple] = []  # (move, rule, value) — stamped once the entry exists
    for move in live_moves:
        done = move.quantity_done
        if done <= 0:
            continue
        rule = transfer_rule(picking, move)
        if rule is None:
            continue
        cost = (
            unit_cost_now(move.product)
            if outgoing
            else receipt_posting_cost(move.product, move)
        )
        entries.append((move.product, rule, done * cost, done))
        posted.append((move, rule, done * cost))

    entry = post_stock_entry(
        db,
        company_id,
        entries=entries,
        ref=picking.name,
        # Who the goods came from or went to. An internal transfer has no
        # partner and posts nothing anyway, so this is None exactly when it
        # should be.
        partner_id=picking.partner_id,
    )
    if entry is None:
        return

    # Every move that contributed points at the one entry — that's what makes
    # it navigable in both directions.
    for move in live_moves:
        if move.quantity_done > 0 and is_valued(move.product):
            move.account_move_id = entry.id
    # And what each one did to the valuation account, at the cost it was just
    # posted at — the only place a category's share of the account survives,
    # since the entry sums products together. Same skip rule as the entry: a
    # zero or unvalued line posted nothing, so it records nothing.
    for move, rule, value in posted:
        if value > 0 and is_valued(move.product):
            move.valuation_amount = valuation_effect(rule, value)
    db.flush()


def _outgoing_words(picking) -> tuple[str, str]:
    """What a transfer taking stock off our shelves does with it, as
    ``(verb, past)`` — the words its screen uses.

    A return goes back to whoever sent it; stock for a study or a room is
    issued, because it is used up rather than sold; anything else is
    delivered.
    """
    if picking.return_of_id is not None:
        return "send back", "sent back"
    from .consumption import is_consumed

    if any(is_consumed(m) for m in picking.moves):
        return "issue", "issued"
    return "deliver", "delivered"


def validate_picking(
    db: Session,
    company_id: UUID,
    picking_id: UUID,
    data: ValidateRequest,
    code: PickingTypeCode,
    *,
    acting_user_id: UUID | None = None,
) -> ValidateResponse:
    """Complete the transfer: stock moves, states done, date stamped.

    Each end that is ours takes its side of the change — a receipt adds stock at
    the line's destination, a delivery takes it from the line's source, and an
    internal transfer does both, which is what makes it move rather than create
    or consume. Everything else, including backorders, is shared.

    ``acting_user_id`` is stamped on every move this validation completes
    (NAP-180). Here and not at draft, because this is the instant stock actually
    changes — and deliberately not on the backorder's moves, which have moved
    nothing yet and take their own name when they are themselves validated.

    Transactional by construction: every quant update, state change and the
    backorder happen in one transaction, so a failure part-way leaves on-hand
    exactly as it was.
    """
    picking = _get_picking(db, company_id, picking_id, code, lock=True)
    picking_code = picking.picking_type_code
    label = _label(picking_code)
    takes_from_us = _source_is_ours(picking_code)
    gives_to_us = _dest_is_ours(picking_code)
    # A journal entry belongs to a transfer that changes what we own in total.
    # An internal transfer does not: the same goods on a different shelf carry
    # the same value, so any entry would be noise. That is the documented rule
    # for relocations too (``services.relocate_quant``, NAP-140), and an internal
    # transfer is the same movement with a document wrapped round it.
    changes_total_value = _ours_count(picking_code) == 1

    if picking.state == PickingState.done:
        _conflict(f"This {label} has already been validated.")
    if picking.state == PickingState.cancel:
        _conflict(f"A cancelled {label} cannot be validated.")

    from .transit import is_two_step

    if is_two_step(picking):
        _conflict(
            "This transfer moves in two steps. Use Send, then Receive, rather "
            "than Validate."
        )
    if not picking.moves:
        _invalid(f"Add at least one product before validating this {label}.")
    if picking_code == PickingTypeCode.incoming:
        _assert_receipt_has_source(picking)

    from .reservations import release_picking, reserves_stock

    live_moves = [m for m in picking.moves if m.state != PickingState.cancel]
    total_done = sum((m.quantity_done for m in live_moves), Decimal("0"))
    if total_done <= 0:
        verb, prompt = (
            ("moved", "were moved")
            if not changes_total_value
            else (_outgoing_words(picking)[1], "went out")
            if takes_from_us
            else ("received", "arrived")
        )
        _invalid(
            f"Nothing has been {verb} yet. "
            f"Enter the quantities that {prompt}, then validate."
        )

    # A line ships what it is holding, and the rest becomes a backorder.
    #
    # Done here rather than at reservation, which is where it was tried first
    # and where it does real damage: clamping a line when the hold is taken
    # destroys the figure the customer asked for, so "press Check availability
    # once more stock arrives" could never top it back up. Intent has to survive
    # until the moment of shipping.
    #
    # It also settles which of two answers a shortage gets. A line whose batch
    # was auto-assigned came out of reservation already shortened and offered a
    # backorder; a line whose batch the operator named kept its full figure,
    # exceeded what was held, and was refused instead. Same shortage, two
    # answers, decided by how the line got its batch — which nobody could see
    # (NAP-198). Both now ship what is held.
    #
    # The on-hand guard below stays exactly as it was. It is the backstop for
    # something else entirely: a line asking for more than is physically on the
    # shelf, which is a count problem, not a supply one.
    # Confirmed only. A draft never reserved, so every line holds zero and
    # clamping would delete the document — and a draft is exactly the case the
    # on-hand guard below is for: validating one straight from draft is how an
    # operator finds out the stock was promised elsewhere, and it must keep
    # saying so rather than reporting an empty transfer.
    if reserves_stock(picking) and picking.state == PickingState.confirmed:
        _clamp_to_reserved(db, live_moves)
        live_moves = [m for m in picking.moves if m.state != PickingState.cancel]
        if sum((m.quantity_done for m in live_moves), Decimal("0")) <= 0:
            _invalid(
                f"None of this is held, so there is nothing to "
                f"{_outgoing_words(picking)[0]}. Press Check availability, or "
                "release the delivery and edit it."
            )

    # Pick batches for anything leaving one of our shelves that has none.
    #
    # Reservation already did this for a delivery. An internal transfer takes
    # stock off a real shelf too and never reserves, so without this it arrived
    # at the check below with no batch and could not be validated at all
    # (NAP-205). Lines that already name one are untouched.
    if takes_from_us:
        from .reservations import assign_lots_for

        assign_lots_for(db, picking)
        live_moves = [m for m in picking.moves if m.state != PickingState.cancel]

    # Are the lines even legal for how these products are tracked? Enforced
    # here rather than as each line is typed, because a product's tracking can
    # change and a quantity can be edited after its lot was set — this is the
    # gate that cannot be walked around (NAP-186).
    assert_lines_valid(db, live_moves)
    assert_serials_available(db, live_moves, incoming=gives_to_us and not takes_from_us)

    # Hand back whatever this delivery was holding BEFORE the guard runs
    # (NAP-189). The guard compares against *available*, which is on-hand minus
    # reserved — so a confirmed delivery that did not release first would be
    # refused its own stock.
    if reserves_stock(picking):
        release_picking(db, picking)

    # Anything leaving one of our shelves has to actually be on it — true of a
    # delivery and of an internal transfer's source alike. Already keyed by lot,
    # so a delivery of a batch that is not on that shelf fails here.
    if takes_from_us:
        _assert_enough_on_hand(db, picking, live_moves)

    shortfall = _shortfalls(picking)
    if shortfall and data.create_backorder is None:
        # Stop and ask. Nothing is committed, so the caller can re-send with a
        # real answer — this is the walkthrough's popup.
        #
        # Build the response first, then let the picking's row lock go. Holding
        # it for the length of someone's decision would block every other reader
        # of that transfer, and there is nothing to protect: no write has
        # happened (NAP-177). The response is already plain data by this point,
        # so nothing touches the ORM after the rollback.
        response = ValidateResponse(
            status="backorder_required",
            picking=_picking_response(picking),
            shortfall=shortfall,
        )
        db.rollback()
        return response

    try:
        # A receipt's moving average has to be folded in BEFORE the quants
        # change, because the average weighs the position as it stood when the
        # goods arrived. Doing it after would average against a total that
        # already includes them (NAP-140).
        #
        # Only a receipt does this. A delivery reads the cost method's answer
        # rather than moving it, and an internal transfer brings no new price
        # into the building at all — re-averaging on one would drag the cost
        # towards a figure that was never paid.
        if picking_code == PickingTypeCode.incoming:
            # Per PRODUCT, not per move — several moves can carry the same
            # product, and the average has to absorb them as one batch or the
            # last one wins outright (NAP-176). See `_receipt_cost_batches`.
            for variant, batch_qty, batch_value in _receipt_cost_batches(live_moves):
                recalculate_average_cost(
                    db,
                    variant,
                    received_qty=batch_qty,
                    received_cost=batch_value / batch_qty,
                )

        for move in live_moves:
            for line in move.move_lines:
                qty = line.qty_done or Decimal("0")
                if qty <= 0:
                    continue
                # Each end that is ours takes its own side of the change. A
                # single-ended transfer touches one shelf; an internal one
                # debits the destination and credits the source, which is
                # exactly a relocation with a document attached. Untracked
                # products complete their move but never produce a quant —
                # update_available_quantity enforces that itself.
                if takes_from_us:
                    source = (
                        db.query(StockLocation).filter_by(id=line.location_id).one()
                    )
                    update_available_quantity(
                        db, line.product, source, -qty, lot_id=line.lot_id
                    )
                if gives_to_us:
                    target = (
                        db.query(StockLocation)
                        .filter_by(id=line.location_dest_id)
                        .one()
                    )
                    update_available_quantity(
                        db, line.product, target, qty, lot_id=line.lot_id
                    )
            move.state = PickingState.done
            # Stamped alongside the state change, so the name and the stock
            # movement it explains can never land separately (NAP-180).
            move.user_id = acting_user_id

        # One entry for the whole transfer, not one per line. Posted inside
        # this try, so an accounting failure rolls the stock back with it —
        # goods and books land together or neither does. Skipped entirely for an
        # internal transfer, which moves no value across the company boundary.
        if changes_total_value:
            _post_transfer(db, company_id, picking, live_moves, outgoing=takes_from_us)

        backorder = None
        if shortfall and data.create_backorder:
            backorder = _create_backorder(db, picking)

        picking.date_done = datetime.now(UTC)
        recompute_picking_state(picking)
        safe_commit(db)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(picking)
    response = ValidateResponse(
        status="done",
        picking=_picking_response(picking),
        backorder=_list_item(backorder) if backorder is not None else None,
        shortfall=shortfall,
    )
    # After the commit and after the response is read, so nothing a listener
    # does can change what this validation reports or undo it (hooks.py).
    picking_finished(db, company_id, picking)
    return response
