"""Lots and serials — batch traceability and expiry (NAP-186 / S8).

The columns were reserved from the start: ``lot_id`` has sat on the quant, the
move line and the count line since each was written, and the quant's unique key
has always been ``(product, location, lot)`` with NULLS NOT DISTINCT. This is
what fills them in.

**One table for lots and serials.** A serial is a lot the engine holds to a
quantity of one. ``product.tracking`` decides which rules apply, not which table
the row lives in.

**Where the rules actually live.** Validation is deliberately not spread across
the endpoints — ``assert_lines_valid`` is called once, by Validate, and answers
"is this document allowed to move stock?" for all three tracking modes at once.
A rule enforced at the point a line is typed can always be dodged by editing
another field afterwards; a rule enforced at Validate cannot.

**Expiry flags, never blocks.** An expired lot can still be moved. What to do
with expired stock — quarantine, scrap, ship under concession — is a human
decision, and an engine that refused would simply be routed around by people
back-dating a count.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import (
    LocationUsage,
    StockLocation,
    StockLot,
    StockMove,
    StockMoveLine,
    StockQuant,
)
from .schemas import (
    LotCreate,
    LotResponse,
    LotTraceabilityRow,
    LotUpdate,
)

_ZERO = Decimal("0")


def _not_found(label: str = "Lot"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── Tracking mode ─────────────────────────────────────────────────────────────


def tracking_of(variant) -> str:
    """``none`` / ``lot`` / ``serial`` for a variant, as a plain string.

    Untracked products (``is_storable = false``) report ``none``: they keep no
    quantity at all, so there is nothing for a lot to subdivide.
    """
    from api.v1.products.services import is_inventory_tracked

    template = variant.template if variant is not None else None
    if template is None or not is_inventory_tracked(template):
        return "none"
    value = template.tracking
    return getattr(value, "value", value) or "none"


def needs_lot(variant) -> bool:
    return tracking_of(variant) in ("lot", "serial")


def is_serial(variant) -> bool:
    return tracking_of(variant) == "serial"


# ── Lookup & resolution ───────────────────────────────────────────────────────


def _get_lot(db: Session, company_id: UUID, lot_id: UUID) -> StockLot:
    lot = db.query(StockLot).filter_by(id=lot_id, company_id=company_id).first()
    if lot is None:
        _not_found()
    return lot


def resolve_lot(db: Session, company_id: UUID, variant, lot_id: UUID) -> StockLot:
    """A lot the tenant owns that belongs to this product.

    The product check is the one that matters: without it a line could carry a
    batch number from an entirely different item, and traceability would answer
    confidently and wrongly.
    """
    lot = _get_lot(db, company_id, lot_id)
    if lot.product_id != variant.id:
        _invalid(
            f"Batch '{lot.name}' belongs to a different product, so it cannot be "
            "used on this line."
        )
    return lot


def get_or_create_lot(
    db: Session,
    company_id: UUID,
    variant,
    name: str,
    expiration_date: date | None = None,
) -> StockLot:
    """Find this product's lot by name, or make it.

    Receiving is where new batches enter, and making someone create the lot on
    another screen first would just mean two screens for one action. Everywhere
    else takes a lot id, because using a batch that does not exist yet is a
    typo rather than an intention.

    The same argument applies to the date (NAP-209). Holding expiry per batch is
    what stops a second delivery of the same product becoming a second product —
    but only if the date can be typed where the batch is. Sending somebody to
    the register afterwards to fill it in is how it ends up blank.

    Three cases, deliberately different:

    * **New batch** — the date is set.
    * **Known batch, no date yet** — the date is filled in. Nothing is
      overwritten; this is information arriving late, which is the normal way a
      date gets read off a carton after the goods were booked in.
    * **Known batch, a different date** — refused. One batch number cannot have
      two expiry dates. It is either a typo or two genuinely different batches
      wearing the same number, and both are worth stopping at the keyboard
      rather than discovering from a digest six weeks later.
    """
    name = (name or "").strip()
    if not name:
        _invalid("A batch or serial number is required.")

    existing = (
        db.query(StockLot)
        .filter(
            StockLot.company_id == company_id,
            StockLot.product_id == variant.id,
            func.lower(StockLot.name) == name.lower(),
        )
        .first()
    )
    if existing is not None:
        if expiration_date is not None:
            if existing.expiration_date is None:
                existing.expiration_date = expiration_date
                db.flush()
            elif existing.expiration_date != expiration_date:
                _invalid(
                    f"Batch '{existing.name}' already expires on "
                    f"{existing.expiration_date:%d %b %Y}, so it cannot also "
                    f"expire on {expiration_date:%d %b %Y}. If this is a "
                    "different batch, give it its own number."
                )
        return existing

    lot = StockLot(
        company_id=company_id,
        name=name,
        product_id=variant.id,
        expiration_date=expiration_date,
    )
    db.add(lot)
    db.flush()
    return lot


# ── On-hand for a lot ─────────────────────────────────────────────────────────


def _on_hand(db: Session, lot_ids: list[UUID]) -> dict[UUID, Decimal]:
    """Total on hand per lot, across internal locations only.

    Virtual locations are excluded for the same reason the valuation report
    excludes them: stock parked against Vendors or the adjustment counterpart
    is a bookkeeping counterparty, not something on a shelf.
    """
    if not lot_ids:
        return {}
    rows = (
        db.query(
            StockQuant.lot_id,
            func.coalesce(func.sum(StockQuant.quantity), 0),
        )
        .join(StockLocation, StockLocation.id == StockQuant.location_id)
        .filter(
            StockQuant.lot_id.in_(lot_ids),
            StockLocation.usage == LocationUsage.internal,
        )
        .group_by(StockQuant.lot_id)
        .all()
    )
    return {lot_id: Decimal(str(total or 0)) for lot_id, total in rows}


def lot_on_hand_at(
    db: Session, variant, location: StockLocation, lot_id: UUID | None
) -> Decimal:
    """What is on one shelf, for one lot. Used by the serial guard."""
    from .services import get_available_quantity

    return get_available_quantity(db, variant, location, lot_id=lot_id)


# ── Responses ─────────────────────────────────────────────────────────────────


def _build(lot: StockLot, on_hand: Decimal) -> LotResponse:
    from api.v1.products.services import _variant_display_name

    from .packs import describe, units_per_batch

    variant = lot.product
    today = date.today()
    per_batch = units_per_batch(variant)
    return LotResponse(
        id=lot.id,
        name=lot.name,
        product_id=lot.product_id,
        product_name=_variant_display_name(variant.template, variant),
        product_default_code=variant.default_code,
        tracking=tracking_of(variant),
        expiration_date=lot.expiration_date,
        ref=lot.ref,
        on_hand=on_hand,
        # Flags only — an expired lot still moves. See the module docstring.
        expired=bool(lot.expiration_date and lot.expiration_date < today),
        days_to_expiry=(
            (lot.expiration_date - today).days if lot.expiration_date else None
        ),
        units_per_batch=per_batch,
        on_hand_packs=describe(on_hand, per_batch),
    )


def _responses(db: Session, lots: list[StockLot]) -> list[LotResponse]:
    on_hand = _on_hand(db, [lot.id for lot in lots])
    return [_build(lot, on_hand.get(lot.id, _ZERO)) for lot in lots]


# ── CRUD ──────────────────────────────────────────────────────────────────────


def _filtered_lots(
    db: Session,
    stmt,
    company_id: UUID,
    *,
    q: str | None = None,
    product_id: UUID | None = None,
    location_id: UUID | None = None,
    in_stock_only: bool = False,
    expiring_within_days: int | None = None,
    expiring_only: bool = False,
):
    """The register's filters, every one of them in SQL.

    They used to run in Python over every batch the tenant ever received, which
    is fine at fifty batches and is a full-table read on every keystroke at
    thousands. The product and template are always joined: the order needs the
    product name.
    """
    from datetime import timedelta

    from sqlalchemy import case, select

    from api.v1.products.models import ProductTemplate, ProductVariant

    stmt = (
        stmt.join(ProductVariant, StockLot.product_id == ProductVariant.id)
        .join(ProductTemplate, ProductVariant.product_tmpl_id == ProductTemplate.id)
        .where(StockLot.company_id == company_id)
    )
    if product_id is not None:
        stmt = stmt.where(StockLot.product_id == product_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                StockLot.name.ilike(like),
                StockLot.ref.ilike(like),
                ProductTemplate.name.ilike(like),
                ProductVariant.default_code.ilike(like),
            )
        )
    if expiring_within_days is not None:
        cutoff = date.today() + timedelta(days=expiring_within_days)
        stmt = stmt.where(
            StockLot.expiration_date.isnot(None),
            StockLot.expiration_date <= cutoff,
        )
    elif expiring_only:
        # "Nearing expiry" with no window named means each batch against its
        # own product category's horizon (NAP-208) — the same question the
        # overview card and the digest email ask. The register agreeing with
        # them matters more than it sounds: the card links here, and a filter
        # that showed a different set would make the card look wrong rather
        # than the filter. The horizons are resolved once in Python (a tenant
        # has tens of categories) and handed to SQL as one CASE.
        from .expiry import resolve_horizons, tenant_horizon

        horizons = resolve_horizons(db, company_id)
        fallback = tenant_horizon(db, company_id)
        horizon = (
            case(horizons, value=ProductTemplate.categ_id, else_=fallback)
            if horizons
            else fallback
        )
        stmt = stmt.where(
            StockLot.expiration_date.isnot(None),
            StockLot.expiration_date - date.today() <= horizon,
        )

    # Narrowing to one shelf is what makes this usable as a picker on a
    # delivery: offering batches that exist but are somewhere else would invite
    # the operator to pick one the on-hand guard then refuses.
    if location_id is not None:
        stmt = stmt.where(
            StockLot.id.in_(
                select(StockQuant.lot_id).where(
                    StockQuant.location_id == location_id,
                    StockQuant.lot_id.isnot(None),
                    StockQuant.quantity > 0,
                )
            )
        )
    if in_stock_only:
        # The same internal-locations-only rule `_on_hand` applies.
        stmt = stmt.where(
            StockLot.id.in_(
                select(StockQuant.lot_id)
                .join(StockLocation, StockLocation.id == StockQuant.location_id)
                .where(
                    StockQuant.lot_id.isnot(None),
                    StockLocation.usage == LocationUsage.internal,
                )
                .group_by(StockQuant.lot_id)
                .having(func.sum(StockQuant.quantity) > 0)
            )
        )
    return stmt


def lots_query(db: Session, company_id: UUID, **filters):
    """The register as a Select, soonest to expire first, paged in SQL.

    What anyone opening this screen is actually looking for; lots with no
    expiry sort last rather than first. On-hand is read per page by the
    transformer, at request time, the same rule the reordering rules follow: it
    changes on every movement, so a stored figure would be wrong more often
    than right.
    """
    from sqlalchemy import select

    from api.v1.products.models import ProductTemplate

    return _filtered_lots(db, select(StockLot), company_id, **filters).order_by(
        StockLot.expiration_date.is_(None),
        StockLot.expiration_date,
        ProductTemplate.name,
        StockLot.name,
        StockLot.id,
    )


def lot_rows(db: Session):
    """The page transformer for ``lots_query``: on-hand for this page only."""
    return lambda lots: _responses(db, list(lots))


def lots_summary(db: Session, company_id: UUID, **filters) -> dict:
    """How many batches the filter matches, and how many of those are expired."""
    from sqlalchemy import select

    stmt = _filtered_lots(
        db,
        select(
            func.count(StockLot.id),
            func.count(StockLot.id).filter(StockLot.expiration_date < date.today()),
        ).select_from(StockLot),
        company_id,
        **filters,
    )
    rows, expired = db.execute(stmt).one()
    return {"rows": rows, "expired": expired}


def get_lot(db: Session, company_id: UUID, lot_id: UUID) -> LotResponse:
    return _responses(db, [_get_lot(db, company_id, lot_id)])[0]


def create_lot(db: Session, company_id: UUID, data: LotCreate) -> LotResponse:
    from api.v1.products.models import ProductVariant

    variant = (
        db.query(ProductVariant)
        .filter_by(id=data.product_id, company_id=company_id)
        .first()
    )
    if variant is None:
        _not_found("Product")
    if not needs_lot(variant):
        _invalid(
            "This product is not tracked by batch or serial number, so it cannot "
            "have one. Set Track By on the product first."
        )

    name = (data.name or "").strip()
    if not name:
        _invalid("A batch or serial number is required.")

    clash = (
        db.query(StockLot)
        .filter(
            StockLot.company_id == company_id,
            StockLot.product_id == variant.id,
            func.lower(StockLot.name) == name.lower(),
        )
        .first()
    )
    if clash is not None:
        _conflict(f"'{name}' already exists for this product.")

    lot = StockLot(
        company_id=company_id,
        name=name,
        product_id=variant.id,
        expiration_date=data.expiration_date,
        ref=data.ref,
    )
    db.add(lot)
    safe_commit(db)
    db.refresh(lot)
    return _responses(db, [lot])[0]


def update_lot(
    db: Session, company_id: UUID, lot_id: UUID, data: LotUpdate
) -> LotResponse:
    """Expiry and reference are editable; the number and product are not.

    Renaming a lot that stock already points at would rewrite history — the
    movements say batch A-100 arrived, and they must keep saying so.
    """
    lot = _get_lot(db, company_id, lot_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(lot, key, value)
    safe_commit(db)
    db.refresh(lot)
    return _responses(db, [lot])[0]


def delete_lot(db: Session, company_id: UUID, lot_id: UUID) -> None:
    """Only a lot nothing points at.

    The FKs are RESTRICT and would refuse anyway; these checks exist to say
    *why* rather than surfacing an opaque constraint violation.
    """
    lot = _get_lot(db, company_id, lot_id)

    if db.query(StockQuant).filter_by(lot_id=lot.id).first() is not None:
        _conflict("This batch still holds stock. Count it away or move it out first.")
    if db.query(StockMoveLine).filter_by(lot_id=lot.id).first() is not None:
        _conflict(
            "This batch appears in the movement history, so it cannot be deleted. "
            "History has to stay explainable."
        )

    db.delete(lot)
    safe_commit(db)


# ── Traceability ──────────────────────────────────────────────────────────────


def lot_traceability(
    db: Session, company_id: UUID, lot_id: UUID
) -> list[LotTraceabilityRow]:
    """Everywhere this batch has been, oldest first.

    The question this exists to answer is "which customers got batch 4471?",
    so it reads forwards through time rather than newest-first like the rest of
    the module's history screens.
    """
    from sqlalchemy.orm import joinedload

    from .services import user_display_name

    lot = _get_lot(db, company_id, lot_id)

    lines = (
        db.query(StockMoveLine)
        .join(StockMove, StockMove.id == StockMoveLine.move_id)
        .filter(
            StockMoveLine.lot_id == lot.id,
            StockMoveLine.company_id == company_id,
        )
        .options(
            joinedload(StockMoveLine.move).joinedload(StockMove.picking),
            joinedload(StockMoveLine.move).joinedload(StockMove.user),
            joinedload(StockMoveLine.location),
            joinedload(StockMoveLine.location_dest),
        )
        .all()
    )

    from .moves import ORIGIN_LABELS, _row_date

    rows = []
    for line in lines:
        move = line.move
        picking = move.picking if move is not None else None
        rows.append(
            LotTraceabilityRow(
                id=line.id,
                date=_row_date(line),
                reference=(
                    picking.name
                    if picking is not None
                    else ORIGIN_LABELS.get(move.origin_kind if move else None)
                ),
                picking_id=picking.id if picking is not None else None,
                partner_name=(
                    picking.partner.name
                    if picking is not None and picking.partner is not None
                    else None
                ),
                quantity=line.qty_done,
                location_name=(line.location.complete_name if line.location else None),
                location_dest_name=(
                    line.location_dest.complete_name if line.location_dest else None
                ),
                state=move.state if move is not None else None,
                user_name=user_display_name(move.user) if move is not None else None,
            )
        )

    rows.sort(key=lambda r: (r.date is None, r.date, str(r.id)))
    return rows


# ── The rules, enforced once at Validate ──────────────────────────────────────


def assert_lines_valid(db: Session, live_moves) -> None:
    """Is this document allowed to move stock, given how its products are tracked?

    Called by Validate and nowhere else. Checking at the point a line is typed
    would be friendlier but not sufficient — a product's tracking can change,
    and a line's quantity can be edited after its lot was set. This is the gate
    that cannot be walked around.

    Untracked and by-quantity products fall straight through, so a tenant that
    never uses lots sees no behaviour change at all.
    """
    for move in live_moves:
        variant = move.product
        mode = tracking_of(variant)
        lines = [line for line in move.move_lines if (line.qty_done or _ZERO) > 0]

        if mode == "none":
            if any(line.lot_id is not None for line in lines):
                _invalid(
                    f"{_name(variant)} is not tracked by batch or serial number, "
                    "so its lines cannot carry one."
                )
            continue

        if not lines:
            # Nothing done on this move; Validate's own "nothing has been
            # received yet" check covers the whole document.
            continue

        missing = [line for line in lines if line.lot_id is None]
        if missing:
            label = "serial number" if mode == "serial" else "batch number"
            _invalid(
                f"{_name(variant)} is tracked by {label}, so every line needs "
                f"one. {len(missing)} line(s) are missing it."
            )

        if mode == "serial":
            for line in lines:
                if (line.qty_done or _ZERO) != 1:
                    _invalid(
                        f"{_name(variant)} is tracked by serial number, so each "
                        f"line must be exactly 1 — not {line.qty_done}. Add one "
                        "line per serial."
                    )

        # One lot may not appear twice on the same move going to the same place:
        # it would produce two quant writes that the unique key then folds into
        # one row, which is correct arithmetic but an unreadable document.
        seen: set[tuple] = set()
        for line in lines:
            key = (line.lot_id, line.location_id, line.location_dest_id)
            if key in seen:
                _invalid(
                    f"{_name(variant)} has the same batch twice on one line's "
                    "route. Combine them into a single line."
                )
            seen.add(key)


def assert_serials_available(db: Session, live_moves, *, incoming: bool) -> None:
    """A serial exists once, so it cannot arrive twice or leave twice.

    On the way in: refuse a serial already on a shelf somewhere.
    On the way out: the ordinary on-hand guard already covers it, because
    on-hand is keyed by lot — this only adds the clearer message.
    """
    for move in live_moves:
        variant = move.product
        if not is_serial(variant):
            continue
        for line in move.move_lines:
            if (line.qty_done or _ZERO) <= 0 or line.lot_id is None:
                continue
            if not incoming:
                continue
            held = _on_hand(db, [line.lot_id]).get(line.lot_id, _ZERO)
            if held > 0:
                lot = db.query(StockLot).filter_by(id=line.lot_id).first()
                _invalid(
                    f"Serial '{lot.name if lot else line.lot_id}' is already on "
                    "hand, so it cannot be received again. A serial number "
                    "identifies one physical item."
                )


def _name(variant) -> str:
    from api.v1.products.services import _variant_display_name

    return _variant_display_name(variant.template, variant)
