"""What Physical Inventory did, written onto the product's thread (NAP-210).

Adjusting and relocating already leave a stock move, and Product Moves reports
it — but a movement row says *what* happened and never *why*. "Three went
missing" and "three were written off after the freezer failure" are the same
row, and only one of them answers the question somebody asks six weeks later.

**Anchored on the product, not the quant.** A quant row exists only while it
carries a non-zero quantity and is deleted the moment a shelf empties, so a
thread hung off one would vanish exactly when the stock did — which is the case
worth discussing. ``product.template`` already carries chatter, already
persists, and is where somebody goes asking "why is this number wrong".

The note is posted as an ordinary comment rather than a tracking message:
tracking values are for a field changing on the record itself, and neither of
these is a field on the product.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)


def _fmt(value: Decimal) -> str:
    """Trim trailing zeros so 10.000000 reads as 10 and 2.5 stays 2.5."""
    normalised = Decimal(str(value or 0)).normalize()
    return f"{normalised:f}"


def _template_id(variant) -> UUID | None:
    return getattr(variant, "product_tmpl_id", None)


def _post(db: Session, company_id: UUID, variant, body: str, actor_id) -> None:
    """Best-effort. A note that cannot be written must never take the stock
    movement down with it — the movement is the thing that had to happen."""
    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message

    template_id = _template_id(variant)
    if template_id is None:
        return
    try:
        post_message(
            db,
            res_model="product.template",
            res_id=template_id,
            company_id=company_id,
            author_id=actor_id,
            data=MessageCreate(body=body, is_internal=True),
            # Correcting a count must not subscribe you to a product's whole
            # future thread. Odoo's message_notify semantics, same as the
            # workflow pings.
            auto_follow=False,
        )
    except Exception:  # noqa: BLE001 — see the docstring above
        _log.warning(
            "could not log the inventory note on product %s", template_id, exc_info=True
        )


def log_adjustment(
    db: Session,
    company_id: UUID,
    *,
    variant,
    location,
    before: Decimal,
    after: Decimal,
    lot_name: str | None = None,
    actor_id: UUID | None = None,
) -> None:
    """A count that disagreed with the system, and by how much."""
    delta = Decimal(str(after)) - Decimal(str(before))
    if delta == 0:
        # Counting what you expected is not an event. Logging it would bury the
        # corrections that matter under a run of "nothing changed".
        return

    direction = "found" if delta > 0 else "written off"
    batch = f" · batch {lot_name}" if lot_name else ""
    _post(
        db,
        company_id,
        variant,
        (
            f"Counted at {location.complete_name}{batch}: "
            f"{_fmt(before)} → {_fmt(after)} "
            f"({_fmt(abs(delta))} {direction})"
        ),
        actor_id,
    )


def log_relocation(
    db: Session,
    company_id: UUID,
    *,
    variant,
    source,
    destination,
    quantity: Decimal,
    lot_name: str | None = None,
    actor_id: UUID | None = None,
) -> None:
    """Stock carried from one of our shelves to another."""
    batch = f" · batch {lot_name}" if lot_name else ""
    _post(
        db,
        company_id,
        variant,
        (
            f"Relocated {_fmt(quantity)}{batch}: "
            f"{source.complete_name} → {destination.complete_name}"
        ),
        actor_id,
    )
