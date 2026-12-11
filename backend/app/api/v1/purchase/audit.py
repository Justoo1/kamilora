"""A purchase order's Audit Trail, in words people read (Nii, 2026-10-20).

The order had a thread and no panel, and the thread printed its one tracked
field as the raw value — "Status: draft → purchase". Like Supply Ordering's
request (supply_ordering/thread_tracking.py), the order opts out of chatter's
generic tracker (`PurchaseOrder.__chatter_track__` is empty) and this module
writes its own rows through chatter's `record_field_tracking`, so they look,
notify and refuse deletion exactly like every other tracking entry.

Two kinds of entry:

- **Header fields** (status, vendor, dates, currency, representative, notes),
  caught by flush listeners whatever code path changed them — the order form,
  Send RFQ / Confirm / Cancel / Reset, Supply Ordering or Replenish.
- **Events** the header cannot show: the order created, a line added, changed
  or removed, a receipt raised, a bill created. The services that do those
  call the functions below, in their own transaction, so the change and its
  record land together.

Best-effort like chatter's: a failure here is logged and never breaks the save.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from api.v1.partners.models import Partner
from core.context import current_actor_id
from core.loggers import logger

from .models import PurchaseOrder, PurchaseOrderLine, PurchaseOrderState

_PENDING_KEY = "purchase_pending_tracking"

TRACKED = {
    "state": "Status",
    "vendor_id": "Vendor",
    "date_order": "Order Date",
    "date_planned": "Planned Date",
    "currency": "Currency",
    "buyer_id": "Purchase Representative",
    "note": "Notes",
}

# The screens' words (frontend lib/purchasing.ts PO_STATE_LABELS).
STATE_LABELS = {
    PurchaseOrderState.draft: "Draft",
    PurchaseOrderState.sent: "Sent",
    PurchaseOrderState.purchase: "Purchase Order",
    PurchaseOrderState.done: "Done",
    PurchaseOrderState.cancel: "Cancelled",
}


def _day(value: date) -> str:
    """ "Nov 13, 2026" — unambiguous whichever order the reader writes dates in."""
    return f"{value:%b} {value.day}, {value.year}"


def _number(value) -> str:
    """12.000000 → "12", 2.50 → "2.5"."""
    try:
        return f"{Decimal(str(value)).normalize():f}"
    except InvalidOperation:
        return str(value)


def _money(value) -> str:
    try:
        return f"{Decimal(str(value)).quantize(Decimal('0.01')):,}"
    except InvalidOperation:
        return str(value)


def _format(session: Session, field: str, value) -> str | None:
    if value is None or value == "":
        return None
    if field == "state":
        return STATE_LABELS.get(PurchaseOrderState(value), str(value))
    if field == "vendor_id":
        partner = session.get(Partner, value)
        return partner.name if partner is not None else str(value)
    if field == "buyer_id":
        from api.v1.users.models import User

        user = session.get(User, value)
        if user is None:
            return str(value)
        profile = getattr(user, "profile", None)
        return (profile.full_name if profile else None) or user.email
    if isinstance(value, date):
        return _day(value)
    return str(value)


def _capture(session: Session, order: PurchaseOrder) -> list[dict]:
    state = inspect(order)
    changes: list[dict] = []
    for field, label in TRACKED.items():
        history = state.attrs[field].history
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        old_text, new_text = _format(session, field, old), _format(session, field, new)
        if old_text == new_text:
            continue
        changes.append(
            {
                "field_name": field,
                "field_label": label,
                "old_value": old_text,
                "new_value": new_text,
                "field_type": "char",
            }
        )
    return changes


@event.listens_for(Session, "before_flush")
def _capture_order_changes(session: Session, flush_context, instances) -> None:
    for obj in session.dirty:
        if not isinstance(obj, PurchaseOrder):
            continue
        try:
            if not session.is_modified(obj, include_collections=False):
                continue
            with session.no_autoflush:
                changes = _capture(session, obj)
            if changes:
                session.info.setdefault(_PENDING_KEY, []).append(
                    (obj.id, obj.company_id, changes)
                )
        except Exception:
            logger.warning("Purchase order change capture failed", exc_info=True)


@event.listens_for(Session, "after_flush")
def _post_order_changes(session: Session, flush_context) -> None:
    pending = session.info.get(_PENDING_KEY)
    if not pending:
        return
    session.info[_PENDING_KEY] = []
    for order_id, company_id, changes in pending:
        _record(session, order_id, company_id, changes)


def _record(session: Session, order_id, company_id, changes: list[dict]) -> None:
    from api.v1.chatter.services import record_field_tracking

    try:
        with session.no_autoflush:
            record_field_tracking(
                session,
                res_model=PurchaseOrder.__chatter_model__,
                res_id=order_id,
                company_id=company_id,
                changes=changes,
                actor_id=current_actor_id.get(),
            )
    except Exception:
        logger.warning("Purchase order tracking failed for %s", order_id, exc_info=True)


# ── Events ────────────────────────────────────────────────────────────────────


def _line_name(line: PurchaseOrderLine) -> str:
    if line.product is not None and line.product.template is not None:
        from api.v1.products.services import _variant_display_name

        return _variant_display_name(line.product.template, line.product)
    return line.description or "a line"


def _line_text(line: PurchaseOrderLine) -> str:
    """ "12 × Nitrile Gloves M at 4.50" """
    return (
        f"{_number(line.product_qty)} × {_line_name(line)} at {_money(line.price_unit)}"
    )


def _entry(field: str, label: str, old: str | None, new: str | None) -> dict:
    return {
        "field_name": field,
        "field_label": label[:255],
        "old_value": old,
        "new_value": new,
        "field_type": "char",
    }


def order_created(session: Session, order: PurchaseOrder) -> None:
    vendor = order.vendor.name if order.vendor is not None else None
    count = len(order.lines)
    # The date is spelled out here rather than left to the entry's own
    # timestamp, which the UI only ever shows relative ("3 days ago") and
    # which a printed or exported audit trail would otherwise lose entirely.
    summary = (
        f"{order.name} to {vendor or 'the vendor'}, {count} line"
        + ("" if count == 1 else "s")
        + f", created {_day(date.today())}"
    )
    _record(
        session,
        order.id,
        order.company_id,
        [_entry("created", "Created", None, summary)],
    )


def line_added(session: Session, line: PurchaseOrderLine) -> None:
    _record(
        session,
        line.order_id,
        line.company_id,
        [_entry("line", "Line added", None, _line_text(line))],
    )


def line_removed(session: Session, line: PurchaseOrderLine) -> None:
    _record(
        session,
        line.order_id,
        line.company_id,
        [_entry("line", "Line removed", _line_text(line), None)],
    )


# What a line's change reads as, per field the order form can change.
_LINE_FIELDS = {
    "product_qty": ("Quantity", _number),
    "price_unit": ("Unit Price", _money),
    "description": ("Description", str),
}


def line_snapshot(line: PurchaseOrderLine) -> dict:
    """What a line was, before an edit that may replace it."""
    return {
        "product_id": line.product_id,
        "name": _line_name(line),
        "text": _line_text(line),
        "product_qty": line.product_qty,
        "price_unit": line.price_unit,
        "description": line.description,
    }


def line_changed(session: Session, before: dict, line: PurchaseOrderLine) -> None:
    changes = []
    for field, (label, fmt) in _LINE_FIELDS.items():
        old, new = before[field], getattr(line, field)
        if fmt(old) == fmt(new):
            continue
        changes.append(
            _entry(
                f"line.{field}",
                f"Line · {before['name']} · {label}",
                fmt(old),
                fmt(new),
            )
        )
    if before["product_id"] != line.product_id:
        changes.append(
            _entry(
                "line.product_id", "Line · Product", before["name"], _line_name(line)
            )
        )
    if changes:
        _record(session, line.order_id, line.company_id, changes)


def lines_replaced(session: Session, order: PurchaseOrder, before: list[dict]) -> None:
    """The order form sends every line back on save. Pair the old and new by
    product (in order), so an unchanged line says nothing and a changed one
    reads as a change rather than a removal and an addition."""
    remaining = list(before)
    for line in order.lines:
        match = next((b for b in remaining if b["product_id"] == line.product_id), None)
        if match is None:
            line_added(session, line)
            continue
        remaining.remove(match)
        line_changed(session, match, line)
    for gone in remaining:
        _record(
            session,
            order.id,
            order.company_id,
            [_entry("line", "Line removed", gone["text"], None)],
        )


def receipt_raised(session: Session, order: PurchaseOrder, picking, lines: int) -> None:
    text = f"{picking.name}, {lines} line" + ("" if lines == 1 else "s")
    _record(
        session,
        order.id,
        order.company_id,
        [_entry("receipt", "Receipt raised", None, text)],
    )


def bill_created(session: Session, order: PurchaseOrder, bill_name: str | None) -> None:
    _record(
        session,
        order.id,
        order.company_id,
        [_entry("bill", "Bill created", None, bill_name or "Draft bill")],
    )
