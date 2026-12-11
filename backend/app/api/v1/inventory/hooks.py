"""Telling other modules a transfer finished, without depending on them.

Supply Ordering holds stock for its item requests on ordinary deliveries and
buys the rest on purchase orders (supply_ordering/stock_link.py). When a
receipt lands, the goods it brought must be held for the request they were
bought for straight away — left until someone next opens Supply Ordering, they
would read as free stock and the next request could take them. Inventory must
not import that module (the dependency runs the other way), so a module that
cares registers a callback here and Inventory calls it once a transfer has been
validated or cancelled and committed.

A callback failing never undoes the transfer: the goods have moved and the
books are posted. It is logged and its session work rolled back; the
callback's module catches up on its next read.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

PickingCallback = Callable[[Session, UUID, object], None]

_after_finish: list[PickingCallback] = []


def on_picking_finished(callback: PickingCallback) -> PickingCallback:
    """Register `callback(db, company_id, picking)`, run after a transfer is
    validated or cancelled. Idempotent, so a module imported twice registers
    once."""
    if callback not in _after_finish:
        _after_finish.append(callback)
    return callback


def picking_finished(db: Session, company_id: UUID, picking) -> None:
    for callback in list(_after_finish):
        try:
            callback(db, company_id, picking)
        except Exception:
            logger.exception(
                "after-transfer callback %s failed for %s",
                getattr(callback, "__qualname__", callback),
                getattr(picking, "name", picking),
            )
            db.rollback()


# ── Purchase lines bought for something else ──────────────────────────────────
#
# Replenish counts goods already on order before it orders more. Goods a
# purchase order line buys for an item request are held for that request when
# they land, so they will never reach the shelf a reordering rule watches; a
# module that buys like that names its lines here, as a query of
# purchase_order_lines ids, and Replenish leaves them out.

EarmarkProvider = Callable[[Session, UUID], object]

_earmarks: list[EarmarkProvider] = []


def on_earmarked_purchase_lines(provider: EarmarkProvider) -> EarmarkProvider:
    """Register `provider(db, company_id)`, returning a select of the
    purchase_order_lines ids whose goods are held for something on arrival."""
    if provider not in _earmarks:
        _earmarks.append(provider)
    return provider


def earmarked_purchase_lines(db: Session, company_id: UUID) -> list:
    return [provider(db, company_id) for provider in _earmarks]
