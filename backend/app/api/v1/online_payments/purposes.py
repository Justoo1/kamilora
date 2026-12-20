"""What an online payment can be for.

An app that takes money online registers a purpose from its own package:

    register_purpose(Purpose(
        key="fee_bills",
        label="School fees",
        app="fees",
        on_paid=book_fee_payment,         # (db, txn) -> Booking
        on_refund=undo_fee_credit,        # (db, txn, actor_id) -> UUID | None
        on_refund_failed=restore_credit,  # (db, txn) -> None
    ))

``on_paid`` books a payment the gateway confirmed, once (the caller has
claimed the row); whatever it can't put anywhere it returns as credit.
``on_refund`` takes a refunded credit out of the books the moment the
gateway accepts the refund; ``on_refund_failed`` puts it back.

The registering modules are named here as strings and imported on first
use, so a Celery worker or a webhook that never loaded those routers still
finds them; nothing in this package imports them otherwise.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

#: Modules that register purposes.
PURPOSE_MODULES = (
    "api.v1.fees.online",
    "api.v1.admissions.online",
    "api.v1.tenants.billing",
)


@dataclass
class Booking:
    """What ``on_paid`` did."""

    result_model: str | None = None
    result_id: UUID | None = None
    result_label: str | None = None
    #: Money that went nowhere, held for the family.
    credit_amount: Decimal = Decimal("0")
    credit_payment_id: UUID | None = None
    credit_move_id: UUID | None = None
    #: A sentence for the transaction's history.
    note: str | None = None


@dataclass(frozen=True)
class Purpose:
    key: str
    label: str
    #: The launcher id of the app it belongs to.
    app: str
    on_paid: Callable[..., Booking]
    on_refund: Callable[..., UUID | None]
    on_refund_failed: Callable[..., None]
    #: (db, txn) -> the address of the record it booked, for staff screens.
    result_path: Callable[..., str | None] | None = None


PURPOSES: dict[str, Purpose] = {}
_loaded = False


def register_purpose(purpose: Purpose) -> None:
    PURPOSES[purpose.key] = purpose


def _load() -> None:
    global _loaded
    if _loaded:
        return
    for name in PURPOSE_MODULES:
        importlib.import_module(name)
    _loaded = True


def get_purpose(key: str) -> Purpose | None:
    if key not in PURPOSES:
        _load()
    return PURPOSES.get(key)


def purpose_label(key: str) -> str:
    found = get_purpose(key)
    return found.label if found else key.replace("_", " ").capitalize()


def all_purposes() -> list[Purpose]:
    _load()
    return list(PURPOSES.values())


def book(db: Session, txn) -> Booking:
    purpose = get_purpose(txn.purpose)
    if purpose is None:
        raise LookupError(f"Nothing books payments for '{txn.purpose}'.")
    return purpose.on_paid(db, txn)
