"""Field changes on an item request, written to its thread in words people read.

Chatter's own tracker (`chatter/tracking.py`) prints whatever the column holds:
a quantity read back from the database as "4.000000", a status as `on_po`, and
a vendor or product change as two raw IDs, because those columns are foreign
keys. Chatter is shared and not this module's to change, so the request opts
out of it (`ItemRequest.__chatter_track__` is empty) and this module runs the
same two flush listeners for its own model only, with the values formatted.
The thread rows are still written by chatter's `record_field_tracking`, so they
look and notify exactly like every other tracking message.

Best-effort like chatter's: a failure here is logged and never breaks the
user's save.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from api.v1.partners.models import Partner
from api.v1.products.models import ProductVariant
from api.v1.products.services import _variant_display_name
from core.context import current_actor_id
from core.loggers import logger

from .models import STATE_LABELS, ItemRequest, ItemRequestState

_PENDING_KEY = "supply_ordering_pending_tracking"

# Column → label on the thread. The same six Odoo's form tracked in spirit
# (its `track_visiblity` typo meant it tracked none).
TRACKED = {
    "state": "Status",
    "quantity": "Quantity",
    "unit_price": "Unit Price",
    "date_needed": "Date Needed",
    "vendor_id": "Vendor",
    "product_id": "Product",
}


def _read_old_value(target, value, oldvalue, initiator) -> None:
    """Nothing to do: listening with active history is the point (below)."""


# A field set while its loaded value is expired, as it is right after a
# commit, has no old value in its history unless SQLAlchemy reads it first.
# Active history makes it read it, so moving a request on to an RFQ straight
# after approving it reads "Approved → On Purchase Order", not "— → On
# Purchase Order" (found on the guides' dry run, 2026-10-20).
for _field in TRACKED:
    event.listen(
        getattr(ItemRequest, _field), "set", _read_old_value, active_history=True
    )


def _number(value) -> str:
    """4.000000 → "4", 2.50 → "2.5": a quantity as people write it."""
    try:
        return f"{Decimal(str(value)).normalize():f}"
    except InvalidOperation:
        return str(value)


def _price(value) -> str:
    """Two decimals, no currency sign: the tenant's currency varies by region."""
    try:
        return f"{Decimal(str(value)).quantize(Decimal('0.01')):,}"
    except InvalidOperation:
        return str(value)


def _day(value: date) -> str:
    """ "Nov 13, 2026" — unambiguous whichever order the reader writes dates in."""
    return f"{value:%b} {value.day}, {value.year}"


def _format(session: Session, field: str, value) -> str | None:
    if value is None:
        return None
    if field == "state":
        return STATE_LABELS.get(ItemRequestState(value), str(value))
    if field == "quantity":
        return _number(value)
    if field == "unit_price":
        return _price(value)
    if field == "date_needed" and isinstance(value, date):
        return _day(value)
    if field == "vendor_id":
        partner = session.get(Partner, value)
        return partner.name if partner is not None else str(value)
    if field == "product_id":
        variant = session.get(ProductVariant, value)
        if variant is not None and variant.template is not None:
            return _variant_display_name(variant.template, variant)
        return str(value)
    return str(value)


def _capture(session: Session, req: ItemRequest) -> dict | None:
    state = inspect(req)
    changes: list[dict] = []
    for field, label in TRACKED.items():
        history = state.attrs[field].history
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        if old == new:
            continue
        # Decimal("4.000000") == Decimal("4"), so the check above already
        # drops a quantity re-saved unchanged; formatted equality catches the
        # rest (e.g. a date re-sent as the same day).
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
    if not changes:
        return None
    return {"res_id": req.id, "company_id": req.company_id, "changes": changes}


@event.listens_for(Session, "before_flush")
def _capture_item_request_changes(session: Session, flush_context, instances) -> None:
    pending = None
    for obj in session.dirty:
        if not isinstance(obj, ItemRequest):
            continue
        try:
            if not session.is_modified(obj, include_collections=False):
                continue
            with session.no_autoflush:
                captured = _capture(session, obj)
            if captured:
                if pending is None:
                    pending = session.info.setdefault(_PENDING_KEY, [])
                pending.append(captured)
        except Exception:
            logger.warning("Item request change capture failed", exc_info=True)


@event.listens_for(Session, "after_flush")
def _post_item_request_changes(session: Session, flush_context) -> None:
    pending = session.info.get(_PENDING_KEY)
    if not pending:
        return
    session.info[_PENDING_KEY] = []
    actor_id = current_actor_id.get()
    from api.v1.chatter.services import record_field_tracking

    for change_set in pending:
        try:
            with session.no_autoflush:
                record_field_tracking(
                    session,
                    res_model=ItemRequest.__chatter_model__,
                    res_id=change_set["res_id"],
                    company_id=change_set["company_id"],
                    changes=change_set["changes"],
                    actor_id=actor_id,
                )
        except Exception:
            logger.warning(
                "Item request tracking failed for %s",
                change_set["res_id"],
                exc_info=True,
            )
