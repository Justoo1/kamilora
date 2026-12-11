"""Inventory foundations service layer (S1).

Two rules run through everything here:

1. **Read wide, write narrow.** A tenant reads its own locations *plus* the
   shared virtual endpoints (``company_id IS NULL``); it writes only what it
   owns. Shared rows are 403 on write, never 404 — the caller can see them, so
   pretending they don't exist would be a lie.
2. **The path is derived, never typed.** ``complete_name`` is stored for cheap
   sorting/searching but is always recomputed from the parent chain, and a
   rename or reparent reflows the whole subtree.
"""

import enum
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.delete_guard import assert_not_referenced

from .models import (
    InventorySettings,
    LocationUsage,
    StockLocation,
    StockPickingType,
    StockQuant,
    StockWarehouse,
)
from .schemas import (
    InventorySettingsResponse,
    InventorySettingsUpdate,
    StockLocationCreate,
    StockLocationResponse,
    StockLocationUpdate,
    StockQuantResponse,
)

# Odoo renders the location path with a bare slash — "WH/Stock/Shelf 3".
PATH_SEPARATOR = "/"


def _not_found(label: str = "Shelf"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


# ── Location lookup ───────────────────────────────────────────────────────────


def _visible_filter(company_id: UUID):
    """Own rows + the shared virtual endpoints."""
    return or_(
        StockLocation.company_id == company_id,
        StockLocation.company_id.is_(None),
    )


def _get_visible(db: Session, company_id: UUID, loc_id: UUID) -> StockLocation:
    """A location the tenant may READ. Cross-tenant rows are 404."""
    loc = (
        db.query(StockLocation)
        .filter(StockLocation.id == loc_id, _visible_filter(company_id))
        .first()
    )
    if loc is None:
        _not_found()
    return loc


def _get_writable(db: Session, company_id: UUID, loc_id: UUID) -> StockLocation:
    """A location the tenant may WRITE.

    Shared virtuals are visible to everyone but owned by no one, so they answer
    403 rather than 404 — the row plainly exists, it is just not yours.
    """
    loc = _get_visible(db, company_id, loc_id)
    if loc.company_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Shared virtual locations are read-only.",
        )
    return loc


def _build_response(loc: StockLocation) -> StockLocationResponse:
    return StockLocationResponse(
        id=loc.id,
        name=loc.name,
        complete_name=loc.complete_name,
        usage=loc.usage,
        location_id=loc.location_id,
        company_id=loc.company_id,
        is_seed=loc.is_seed,
        is_shared=loc.company_id is None,
    )


# ── Derived path ──────────────────────────────────────────────────────────────


def recompute_complete_name(db: Session, loc: StockLocation) -> None:
    """Recompute ``complete_name`` for ``loc`` and cascade to its descendants.

    Children are recomputed after the node so they read its fresh value — a
    rename at the root has to reflow every path beneath it.
    """
    if loc.location_id:
        parent = db.query(StockLocation).filter_by(id=loc.location_id).first()
        parent_path = (parent.complete_name or parent.name) if parent else None
        loc.complete_name = (
            f"{parent_path}{PATH_SEPARATOR}{loc.name}" if parent_path else loc.name
        )
    else:
        loc.complete_name = loc.name
    db.flush()
    for child in loc.children:
        recompute_complete_name(db, child)


# ── Validation ────────────────────────────────────────────────────────────────


def _resolve_parent(
    db: Session, company_id: UUID, parent_id: UUID | None
) -> StockLocation | None:
    """A parent must be something the tenant can see — its own or a shared one."""
    if parent_id is None:
        return None
    parent = (
        db.query(StockLocation)
        .filter(StockLocation.id == parent_id, _visible_filter(company_id))
        .first()
    )
    if parent is None:
        _not_found("Parent shelf")
    return parent


def _check_recursion(
    db: Session, loc: StockLocation, new_parent_id: UUID | None, company_id: UUID
) -> None:
    """Forbid parent cycles — a location may not live inside its own subtree.

    Detected by climbing the ancestor chain from the proposed parent: reaching
    ``loc`` means the parent sits below it.
    """
    if new_parent_id is None:
        return
    if new_parent_id == loc.id:
        _conflict("A shelf cannot be its own parent.")
    node = _resolve_parent(db, company_id, new_parent_id)
    while node is not None:
        if node.id == loc.id:
            _conflict("A shelf cannot be moved inside one of its own shelves.")
        node = node.parent


def _check_duplicate_sibling(
    db: Session,
    company_id: UUID,
    name: str,
    parent_id: UUID | None,
    *,
    exclude_id: UUID | None = None,
) -> None:
    """No two sibling locations share a name.

    Enforced here rather than by the table constraint: Postgres treats NULLs as
    distinct, so the unique index silently misses top-level rows (parent_id
    NULL). Case-insensitive, so "Shelf 1" and "shelf 1" can't both exist.
    """
    query = db.query(StockLocation).filter(
        StockLocation.company_id == company_id,
        StockLocation.name.ilike(name),
    )
    query = (
        query.filter(StockLocation.location_id == parent_id)
        if parent_id is not None
        else query.filter(StockLocation.location_id.is_(None))
    )
    if exclude_id is not None:
        query = query.filter(StockLocation.id != exclude_id)
    if query.first() is not None:
        _conflict(f'A shelf named "{name}" already exists under this parent.')


# ── Location CRUD ─────────────────────────────────────────────────────────────


def locations_query(
    company_id: UUID,
    *,
    q: str | None = None,
    usage: LocationUsage | None = None,
    include_shared: bool = True,
    storage_only: bool = False,
):
    """Locations as a Select, by path, so the endpoint pages them in SQL.

    ``storage_only`` is the Locations screen's own cut: no shared virtuals and
    no seeded view root, the two kinds of row that exist only to make the tree
    hang together (see ``isStorageLocation`` on the client). Pickers leave it
    off, because a Parent Location still has to be able to be ``WH``.
    """
    from sqlalchemy import and_, not_, select

    stmt = select(StockLocation).where(
        _visible_filter(company_id)
        if include_shared and not storage_only
        else StockLocation.company_id == company_id
    )
    if storage_only:
        stmt = stmt.where(
            not_(
                and_(
                    StockLocation.is_seed.is_(True),
                    StockLocation.usage == LocationUsage.view,
                )
            )
        )
    if usage is not None:
        stmt = stmt.where(StockLocation.usage == usage)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(StockLocation.name.ilike(like), StockLocation.complete_name.ilike(like))
        )
    return stmt.order_by(StockLocation.complete_name, StockLocation.id)


def location_rows(locations) -> list[StockLocationResponse]:
    """The page transformer for ``locations_query``."""
    return [_build_response(r) for r in locations]


def get_location(db: Session, company_id: UUID, loc_id: UUID) -> StockLocationResponse:
    return _build_response(_get_visible(db, company_id, loc_id))


def create_location(
    db: Session, company_id: UUID, data: StockLocationCreate
) -> StockLocationResponse:
    _resolve_parent(db, company_id, data.location_id)
    _check_duplicate_sibling(db, company_id, data.name, data.location_id)

    loc = StockLocation(
        company_id=company_id,
        name=data.name,
        usage=data.usage,
        location_id=data.location_id,
    )
    db.add(loc)
    recompute_complete_name(db, loc)
    safe_commit(db)
    db.refresh(loc)
    return _build_response(loc)


def update_location(
    db: Session, company_id: UUID, loc_id: UUID, data: StockLocationUpdate
) -> StockLocationResponse:
    loc = _get_writable(db, company_id, loc_id)
    changes = data.model_dump(exclude_unset=True)

    if "location_id" in changes:
        _check_recursion(db, loc, changes["location_id"], company_id)

    # Duplicate check runs against the *resulting* name and parent, so a plain
    # rename and a plain reparent are both covered by one call.
    resulting_name = changes.get("name", loc.name)
    resulting_parent = changes.get("location_id", loc.location_id)
    if "name" in changes or "location_id" in changes:
        _check_duplicate_sibling(
            db, company_id, resulting_name, resulting_parent, exclude_id=loc.id
        )

    for key, value in changes.items():
        setattr(loc, key, value)
    recompute_complete_name(db, loc)
    safe_commit(db)
    db.refresh(loc)
    return _build_response(loc)


def delete_location(db: Session, company_id: UUID, loc_id: UUID) -> None:
    loc = _get_writable(db, company_id, loc_id)

    if loc.is_seed:
        _conflict(
            "This shelf is part of the warehouse structure and cannot be deleted."
        )
    if db.query(StockLocation).filter_by(location_id=loc.id).first() is not None:
        _conflict("This shelf still has shelves inside it. Move or delete them first.")
    # On-hand stock must never be orphaned (NAP-132). The FK is RESTRICT too,
    # but that surfaces as an opaque conflict — this one says why.
    if db.query(StockQuant).filter_by(location_id=loc.id).first() is not None:
        _conflict("This shelf still holds stock. Move or adjust it away first.")

    # Generic backstop for any other inbound FK not named above (e.g. a
    # picking type's default source/destination, or a purchase order line's
    # receive-to override) -- those would otherwise be silently nulled out
    # (SET NULL) with no error at all.
    assert_not_referenced(db, "stock_locations", loc.id, label="This shelf")

    db.delete(loc)
    safe_commit(db)


# ── Naming a person ───────────────────────────────────────────────────────────


def user_display_name(user) -> str | None:
    """What to show for a user anywhere in this module.

    ``UserProfile.full_name`` is nullable, so someone who never filled one in
    falls back to their email — a name the operator recognises either way, which
    a bare UUID is not.

    Shared by the transfer boards' Responsible column and Product Moves' Done by
    column (NAP-180). One rule, so the same person cannot be named two different
    ways on two screens.
    """
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return full_name or user.email


# ── Stock quants — the on-hand ledger ─────────────────────────────────────────


def update_available_quantity(
    db: Session,
    variant,
    location: StockLocation,
    qty_change,
    *,
    lot_id: UUID | None = None,
) -> StockQuant | None:
    """Move ``qty_change`` of ``variant`` in or out of ``location``.

    Odoo's ``_update_available_quantity``, and the ONLY way stock levels
    change: receipts (S4) pass a positive delta at the destination, deliveries
    (S6) a negative one at the source, adjust/relocate (S5) both. Keeping it
    single-entry is what makes on-hand auditable and the rules testable once.

    Returns the surviving quant, or None when the row hit zero and was pruned.

    Untracked products are a no-op — a product with Track Inventory off is
    stocked but never counted, so it must not leave a row behind (NAP-131).

    Concurrency: the existing row is taken with ``FOR UPDATE`` so two
    simultaneous receipts serialise instead of losing an update. The create
    path runs in a SAVEPOINT — if another transaction wins the race to insert,
    the unique constraint fires, only the savepoint rolls back, and we re-read
    the winner's row and apply our delta on top.

    Deltas are applied, never assigned: `quantity += change`. That's what makes
    it safe under interleaving, and why callers hand it a change, not a total.
    """
    from api.v1.products.services import is_inventory_tracked

    if not is_inventory_tracked(variant.template):
        return None

    delta = Decimal(str(qty_change))
    if delta == 0:
        # Nothing to record. Return any existing row so callers can still read
        # the current level without a special case.
        return _locked_quant(db, variant.id, location.id, lot_id)

    quant = _locked_quant(db, variant.id, location.id, lot_id)

    if quant is None:
        try:
            with db.begin_nested():
                quant = StockQuant(
                    company_id=location.company_id or variant.company_id,
                    product_id=variant.id,
                    location_id=location.id,
                    lot_id=lot_id,
                    quantity=Decimal("0"),
                    reserved_quantity=Decimal("0"),
                )
                db.add(quant)
                db.flush()
        except IntegrityError:
            # Lost the insert race — the winner's row is now visible. Re-read
            # it under lock and fall through to apply our delta to it.
            quant = _locked_quant(db, variant.id, location.id, lot_id)
            if quant is None:  # pragma: no cover - constraint would have held
                raise

    current = quant.quantity or Decimal("0")
    new_quantity = current + delta

    if new_quantity < 0:
        # Last line of defence, and the only one that cannot be raced: it fires
        # while this row is held FOR UPDATE. Callers guard first with a message
        # naming the shelf (`_assert_enough_on_hand`, `relocate_quant`), but
        # those guards read the level before the lock is taken, so two callers
        # could both pass them and both apply their decrement (NAP-178).
        #
        # The CHECK constraint on the column is the third layer: even a future
        # caller that forgets to guard cannot leave on-hand negative.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Only {current} on hand at {location.complete_name}, "
                f"so {abs(delta)} cannot be taken out of it."
            ),
        )

    quant.quantity = new_quantity

    if (quant.reserved_quantity or Decimal("0")) > new_quantity:
        # A shelf recounted below what has been promised off it (NAP-189). The
        # count is the truth, so the promise gives way — not the other way
        # round, and not an opaque CHECK violation.
        from .reservations import trim_reservations_to

        trim_reservations_to(db, quant, new_quantity)

    if quant.quantity == 0 and (quant.reserved_quantity or Decimal("0")) == 0:
        # A zero row is noise, not information — Odoo prunes it too.
        #
        # The reserved half of the condition should never decide anything: the
        # trim above has already brought reservations down to the new quantity,
        # so a row reaching zero holds nothing. It is kept as the guard of last
        # resort (NAP-189) — pruning a row that somehow still held a
        # reservation would take the reservation with it, and the delivery
        # holding it would silently own nothing with no way to find out.
        db.delete(quant)
        db.flush()
        return None

    db.flush()
    return quant


def _quant_query(db: Session, product_id: UUID, location_id: UUID, lot_id: UUID | None):
    """The (product, location, lot) filter, shared by the locked and plain reads.

    `lot_id` needs the explicit IS NULL branch: every by-quantity product has a
    null lot, and `== None` would compile to `= NULL`, which matches nothing.
    """
    query = db.query(StockQuant).filter(
        StockQuant.product_id == product_id,
        StockQuant.location_id == location_id,
    )
    return (
        query.filter(StockQuant.lot_id == lot_id)
        if lot_id is not None
        else query.filter(StockQuant.lot_id.is_(None))
    )


def update_reserved_quantity(
    db: Session,
    variant,
    location: StockLocation,
    delta,
    *,
    lot_id: UUID | None = None,
) -> Decimal:
    """Move ``reserved_quantity`` at one position. The ONLY thing that does.

    Sibling of :func:`update_available_quantity`, and it follows the same rules
    for the same reasons: a delta rather than a total, applied under
    ``FOR UPDATE`` so two callers serialise instead of losing an update.

    NAP-179 is why the lock is not optional here. Reserving is a read
    ("how much is free?") feeding a write derived from it, which is exactly the
    shape that produced three silent wrong-number bugs. Doing the read outside
    the lock would let two deliveries each see the same free stock and both
    take it.

    **Clamped, not refused.** Asking to reserve more than is free reserves what
    is free and returns that. Partial availability is an ordinary situation —
    six of the ten are here, four are not — and refusing the whole delivery
    because one line is short would be worse than the honest partial. The
    caller compares what it asked for against what it got.

    Returns the amount actually reserved (or released, as a negative).
    """
    from api.v1.products.services import is_inventory_tracked

    if not is_inventory_tracked(variant.template):
        # No quants, so nothing to hold. Not an error: an untracked product on
        # a delivery is legitimate, it simply keeps no quantity.
        return Decimal("0")

    delta = Decimal(str(delta))
    if delta == 0:
        return Decimal("0")

    quant = _locked_quant(db, variant.id, location.id, lot_id)
    if quant is None:
        # Nothing on the shelf at all. Reserving is a no-op rather than a
        # failure — `check availability` exists to pick it up once stock lands.
        return Decimal("0")

    held = quant.reserved_quantity or Decimal("0")
    on_hand = quant.quantity or Decimal("0")

    # Bounded by the same two rules the database enforces, so a caller can
    # never drive it out of range and hit an opaque constraint error instead of
    # a sensible answer.
    applied = max(min(delta, on_hand - held), -held)
    if applied == 0:
        return Decimal("0")

    quant.reserved_quantity = held + applied
    db.flush()

    # Releasing can leave a row at zero on both counts, which is exactly the
    # case the prune rule now covers.
    if quant.quantity == 0 and quant.reserved_quantity == 0:
        db.delete(quant)
        db.flush()

    return applied


def _locked_quant(
    db: Session, product_id: UUID, location_id: UUID, lot_id: UUID | None
) -> StockQuant | None:
    """Fetch the (product, location, lot) row FOR UPDATE, or None.

    `populate_existing` so the locked read refreshes the instance instead of
    handing back whatever the identity map already held — the whole point of
    taking the lock is to read the committed truth.
    """
    return (
        _quant_query(db, product_id, location_id, lot_id)
        .with_for_update()
        .populate_existing()
        .first()
    )


def get_available_quantity(
    db: Session,
    variant,
    location: StockLocation,
    *,
    lot_id: UUID | None = None,
    for_update: bool = False,
) -> Decimal:
    """On hand minus reserved at one location — what a caller can actually take.

    Reserved was always 0 until NAP-189; it now moves, which is what makes this
    the number `_assert_enough_on_hand` compares against. A delivery validating
    stock a *different* confirmed delivery is holding is refused here.

    Pass ``for_update`` when the caller's next act depends on the answer still
    being true — `_assert_enough_on_hand` does, because a plain read lets two
    deliveries both pass the check before either one decrements (NAP-178). A
    read-only caller should leave it off; locking rows to display a number would
    make the Physical Inventory screen block on any transfer in flight.
    """
    quant = (
        _locked_quant(db, variant.id, location.id, lot_id)
        if for_update
        else _quant_query(db, variant.id, location.id, lot_id).first()
    )
    if quant is None:
        return Decimal("0")
    return (quant.quantity or Decimal("0")) - (quant.reserved_quantity or Decimal("0"))


def build_quant_response(quant: StockQuant) -> StockQuantResponse:
    from api.v1.products.services import _variant_display_name

    from .packs import reading as packs_reading

    variant = quant.product
    template = variant.template
    return StockQuantResponse(
        id=quant.id,
        product_id=variant.id,
        product_name=_variant_display_name(template, variant),
        product_default_code=variant.default_code,
        product_tmpl_id=template.id,
        location_id=quant.location_id,
        location_name=quant.location.complete_name if quant.location else None,
        lot_id=quant.lot_id,
        lot_name=quant.lot.name if quant.lot else None,
        lot_expiration_date=quant.lot.expiration_date if quant.lot else None,
        quantity=quant.quantity,
        reserved_quantity=quant.reserved_quantity,
        available_quantity=(quant.quantity or Decimal("0"))
        - (quant.reserved_quantity or Decimal("0")),
        # What the shelf reads as in batches, when the product comes in them
        # (NAP-211). Derived here and never stored — see packs.py.
        quantity_packs=packs_reading(variant, quant.quantity),
        in_date=quant.in_date,
    )


class QuantGrouping(str, enum.Enum):
    product = "product"
    location = "location"


def _filtered_quants(stmt, company_id: UUID, *, q, location_id, product_id):
    """The Physical Inventory filter, applied to any select over quants.

    Scoped on the quant's own company_id rather than the location's, so rows
    parked at a company-shared virtual location can't leak between tenants.
    The product, template and location are always joined: every caller orders
    or groups by one of them.
    """
    from api.v1.products.models import ProductTemplate, ProductVariant

    from .models import StockLot

    stmt = (
        stmt.join(StockLocation, StockQuant.location_id == StockLocation.id)
        .join(ProductVariant, StockQuant.product_id == ProductVariant.id)
        .join(ProductTemplate, ProductVariant.product_tmpl_id == ProductTemplate.id)
        .where(StockQuant.company_id == company_id)
    )
    if location_id is not None:
        stmt = stmt.where(StockQuant.location_id == location_id)
    if product_id is not None:
        stmt = stmt.where(StockQuant.product_id == product_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.outerjoin(StockLot, StockQuant.lot_id == StockLot.id).where(
            or_(
                ProductTemplate.name.ilike(like),
                ProductVariant.default_code.ilike(like),
                StockLocation.complete_name.ilike(like),
                StockLot.name.ilike(like),
            )
        )
    return stmt


def _with_row_relations(stmt):
    """Load what a row displays once per page, not once per row."""
    from sqlalchemy.orm import selectinload

    from api.v1.products.models import ProductVariant

    return stmt.options(
        selectinload(StockQuant.product).selectinload(ProductVariant.template),
        selectinload(StockQuant.location),
        selectinload(StockQuant.lot),
    )


def quants_query(
    company_id: UUID,
    *,
    q: str | None = None,
    location_id: UUID | None = None,
    product_id: UUID | None = None,
):
    """Physical Inventory rows as a Select, so the endpoint pages it in SQL.

    Every stocked product on every shelf and in every batch is one row — the
    list grows with the catalogue, the warehouse and time at once, which is why
    loading all of it to show fifty took over a minute on a real-sized tenant.
    """
    from sqlalchemy import select

    from api.v1.products.models import ProductTemplate

    stmt = _filtered_quants(
        select(StockQuant),
        company_id,
        q=q,
        location_id=location_id,
        product_id=product_id,
    )
    return _with_row_relations(stmt).order_by(
        StockLocation.complete_name, ProductTemplate.name, StockQuant.id
    )


def quant_rows(quants) -> list[StockQuantResponse]:
    """The page transformer for ``quants_query``."""
    return [build_quant_response(r) for r in quants]


def quant_summary(
    db: Session,
    company_id: UUID,
    *,
    q: str | None = None,
    location_id: UUID | None = None,
    product_id: UUID | None = None,
):
    """What the header says: the whole filtered set, summed in one query."""
    from sqlalchemy import func, select

    from .schemas import StockQuantSummary

    stmt = _filtered_quants(
        select(
            func.count(StockQuant.id),
            func.coalesce(func.sum(StockQuant.quantity), 0),
            func.coalesce(func.sum(StockQuant.reserved_quantity), 0),
        ).select_from(StockQuant),
        company_id,
        q=q,
        location_id=location_id,
        product_id=product_id,
    )
    rows, quantity, reserved = db.execute(stmt).one()
    return StockQuantSummary(
        rows=rows,
        quantity=quantity,
        reserved_quantity=reserved,
        available_quantity=quantity - reserved,
    )


def quant_groups_query(
    db: Session,
    company_id: UUID,
    by: QuantGrouping,
    *,
    q: str | None = None,
    location_id: UUID | None = None,
    product_id: UUID | None = None,
):
    """Physical Inventory grouped by product or by location, paged by group.

    Returns the grouped Select and the transformer that fills each group on the
    page with its rows — one more query per page, not one per group.
    """
    from sqlalchemy import func, select

    from api.v1.products.models import ProductTemplate

    from .schemas import StockQuantGroup

    key_col = (
        StockQuant.product_id if by == QuantGrouping.product else StockQuant.location_id
    )
    label_col = (
        ProductTemplate.name
        if by == QuantGrouping.product
        else StockLocation.complete_name
    )
    filters = {"q": q, "location_id": location_id, "product_id": product_id}

    groups = (
        _filtered_quants(
            select(
                key_col.label("key"),
                label_col.label("label"),
                func.coalesce(func.sum(StockQuant.quantity), 0).label("quantity"),
                func.coalesce(func.sum(StockQuant.reserved_quantity), 0).label(
                    "reserved"
                ),
            ).select_from(StockQuant),
            company_id,
            **filters,
        )
        .group_by(key_col, label_col)
        .order_by(label_col, key_col)
    )

    def fill(page_groups) -> list[StockQuantGroup]:
        keys = [g.key for g in page_groups]
        if not keys:
            return []
        rows_stmt = _filtered_quants(select(StockQuant), company_id, **filters).where(
            key_col.in_(keys)
        )
        rows_stmt = _with_row_relations(rows_stmt).order_by(
            StockLocation.complete_name, ProductTemplate.name, StockQuant.id
        )
        by_key: dict = {}
        for quant in db.execute(rows_stmt).scalars().unique():
            by_key.setdefault(getattr(quant, key_col.key), []).append(
                build_quant_response(quant)
            )
        out = []
        for g in page_groups:
            rows = by_key.get(g.key, [])
            out.append(
                StockQuantGroup(
                    key=g.key,
                    # The row's own display name, which carries a variant's
                    # attributes where the template name alone would not.
                    label=(
                        rows[0].product_name
                        if by == QuantGrouping.product and rows
                        else (g.label or "—")
                    ),
                    quantity=g.quantity,
                    reserved_quantity=g.reserved,
                    available_quantity=g.quantity - g.reserved,
                    rows=rows,
                )
            )
        return out

    return groups, fill


# ── Adjust & relocate (NAP-134) ───────────────────────────────────────────────
# The two ways stock changes without a transfer document: correcting a count
# against what's physically there, and carrying stock to another shelf.
#
# Both write an auditable move alongside the quant change. A silent overwrite
# would leave "it says 10 but there are 8" with no record of who decided what.


def _get_quant(db: Session, company_id: UUID, quant_id: UUID) -> StockQuant:
    """Fetch a quant the caller owns, under a row lock.

    Locked, because both callers READ the level and then write a change derived
    from it. `adjust_quant` is the sharp case: setting on-hand to a counted
    figure is an absolute operation, but it is implemented as a delta
    (`counted - current`). Computing that delta from an unlocked read let two
    counts of 8 and 12 against 10 apply -2 and +2 and leave the shelf at 10 —
    a number neither counter entered (NAP-179).

    With the lock the second caller waits, re-reads the first one's committed
    result, and its delta lands on top. Last write genuinely wins.
    """
    quant = (
        db.query(StockQuant)
        .filter_by(id=quant_id, company_id=company_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if quant is None:
        _not_found("Stock")
    return quant


def _adjustment_location(db: Session) -> StockLocation:
    """The shared virtual counterpart every correction is booked against."""
    location = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.inventory,
        )
        .first()
    )
    if location is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No inventory-adjustment location exists yet. Seed the warehouse first."
            ),
        )
    return location


def _record_move(
    db: Session,
    company_id: UUID,
    variant,
    source: StockLocation,
    destination: StockLocation,
    quantity: Decimal,
    kind,
    *,
    lot_id: UUID | None = None,
    acting_user_id: UUID | None = None,
):
    """Write the paper trail for a stock correction.

    A done move with no picking — there is no transfer document behind an
    adjustment, but there absolutely should be a record of it.

    Takes the product and company outright rather than a quant, because
    counting stock in at an empty shelf has no quant to read them off
    (NAP-182) — the row is created by the correction, not before it.

    ``acting_user_id`` is stamped here rather than at validate (NAP-180),
    because a correction has no draft stage: the move is born ``done``, so the
    instant it is written is the instant stock changes.

    Returns the move so the caller can stamp its journal entry on it (NAP-140).
    """
    from .models import PickingState, StockMove, StockMoveLine

    move = StockMove(
        company_id=company_id,
        picking_id=None,
        product_id=variant.id,
        origin_kind=kind,
        product_uom_qty=quantity,
        location_id=source.id,
        location_dest_id=destination.id,
        state=PickingState.done,
        user_id=acting_user_id,
        # A correction is valued at what the product is worth right now.
        unit_cost=Decimal(str(variant.standard_price or 0)),
    )
    db.add(move)
    db.flush()
    db.add(
        StockMoveLine(
            company_id=company_id,
            move_id=move.id,
            picking_id=None,
            product_id=variant.id,
            qty_done=quantity,
            location_id=source.id,
            location_dest_id=destination.id,
            lot_id=lot_id,
        )
    )
    db.flush()
    return move


def _assert_inventory_tracked(variant) -> None:
    """Refuse a product that keeps no quantity, rather than silently no-op'ing.

    ``update_available_quantity`` ignores untracked products by design, so
    counting one would write a movement, post an entry, and change no on-hand
    at all. A correction that corrects nothing is worse than an error message.

    Enforced in ``_apply_count`` rather than only at the point a caller names a
    product, so every route is covered by one check — including a count sheet
    whose line was added while the product still tracked inventory and applied
    after someone turned it off (NAP-181).
    """
    from api.v1.products.services import is_inventory_tracked

    if not is_inventory_tracked(variant.template):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This product does not track inventory, so there is no quantity "
                "to count. Turn on Track Inventory on the product first."
            ),
        )


def _resolve_countable_variant(db: Session, company_id: UUID, product_id: UUID):
    """A product this tenant may count, with inventory tracking actually on.

    Checks tracking here too so the refusal lands while the operator is still
    naming the product, rather than at apply time — but ``_apply_count`` is
    where the rule is actually enforced.

    The quant-id path cannot reach the untracked case: such a product never has
    a quant to address in the first place.
    """
    from api.v1.products.models import ProductVariant

    variant = (
        db.query(ProductVariant).filter_by(id=product_id, company_id=company_id).first()
    )
    if variant is None:
        _not_found("Product")
    _assert_inventory_tracked(variant)
    return variant


def _resolve_countable_location(
    db: Session, company_id: UUID, location_id: UUID
) -> StockLocation:
    """A shelf of this tenant's that can actually hold stock."""
    location = (
        db.query(StockLocation).filter_by(id=location_id, company_id=company_id).first()
    )
    if location is None:
        _not_found("Shelf")
    if location.usage != LocationUsage.internal:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"'{location.complete_name}' is not a shelf, "
                "so stock cannot be counted there."
            ),
        )
    return location


def _apply_count(
    db: Session,
    company_id: UUID,
    variant,
    location: StockLocation,
    counted_quantity: Decimal,
    *,
    lot_id: UUID | None = None,
    acting_user_id: UUID | None = None,
    commit: bool = True,
) -> tuple[StockQuant | None, Decimal]:
    """Set on-hand at one position to what was actually counted.

    The single implementation behind both adjustment endpoints. Addressed by
    (product, location, lot) rather than by quant id, because the position is
    what a counter actually counts — and at an empty shelf there is no quant to
    name (NAP-182). A row that does not exist simply counts as zero.

    Locked before the level is read, not after: the delta is derived from
    ``current``, so an unlocked read lets two counts of the same shelf each
    apply a difference against a figure the other has already changed (NAP-179).

    ``commit=False`` leaves the transaction open so a caller can apply several
    positions atomically — a count sheet does, because half an applied count is
    worse than none (NAP-181).
    """
    from .models import MoveOriginKind

    counted = Decimal(str(counted_quantity))
    if counted < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Counted quantity cannot be negative.",
        )
    _assert_inventory_tracked(variant)

    quant = _locked_quant(db, variant.id, location.id, lot_id)
    current = (quant.quantity or Decimal("0")) if quant is not None else Decimal("0")
    delta = counted - current
    if delta == 0:
        # Counting and finding what you expected isn't an event worth recording.
        # At an empty shelf counted in as zero that means no quant is created
        # either, which is the same "a zero row is noise" rule as everywhere else.
        return quant, delta

    adjustment = _adjustment_location(db)

    # Stock found appears to come FROM the adjustment location; stock lost goes
    # back to it. Either way the correction has a counterparty.
    source, destination = (
        (adjustment, location) if delta > 0 else (location, adjustment)
    )
    move = _record_move(
        db,
        company_id,
        variant,
        source,
        destination,
        abs(delta),
        MoveOriginKind.adjustment,
        lot_id=lot_id,
        acting_user_id=acting_user_id,
    )

    # Goes through the single writer, which creates the row when there isn't one
    # — including the SAVEPOINT retry that makes two simultaneous first counts
    # resolve to one quant instead of a unique-constraint 500.
    survivor = update_available_quantity(db, variant, location, delta, lot_id=lot_id)

    # Stock found is value appearing, stock written off is value disappearing;
    # both are booked against the expense account so the correction shows up in
    # the P&L rather than quietly changing the balance sheet (NAP-140).
    #
    # Inside the same transaction as the quant change, so an accounting failure
    # leaves on-hand exactly as it was.
    from .valuation_posting import (
        ADJUSTMENT_FOUND,
        ADJUSTMENT_LOST,
        is_valued,
        post_stock_entry,
        unit_cost_now,
        valuation_effect,
    )

    rule = ADJUSTMENT_FOUND if delta > 0 else ADJUSTMENT_LOST
    value = abs(delta) * unit_cost_now(variant)
    entry = post_stock_entry(
        db,
        company_id,
        entries=[(variant, rule, value, abs(delta))],
        ref=f"Adjustment · {location.complete_name}",
    )
    if entry is not None and move is not None and is_valued(variant):
        move.account_move_id = entry.id
        # Its share of the valuation account, so the report can filter the
        # ledger side by category (see StockMove.valuation_amount).
        move.valuation_amount = valuation_effect(rule, value)
        db.flush()

    if commit:
        safe_commit(db)
    return survivor, delta


def adjust_quant(
    db: Session,
    company_id: UUID,
    quant_id: UUID,
    counted_quantity: Decimal,
    *,
    acting_user_id: UUID | None = None,
) -> tuple[StockQuant | None, Decimal]:
    """Set on-hand to what was actually counted, for a row that already exists.

    What the Physical Inventory screen's Adjust button calls. Resolves the
    quant to the position it describes and hands off to :func:`_apply_count`,
    so correcting an existing row and counting one in at an empty shelf cannot
    drift apart.

    ``acting_user_id`` names whoever counted (NAP-180). Passed in by the caller
    rather than read from a request, so this stays callable from a script or a
    test without a token — the same reasoning as ``create_picking``'s
    ``created_by``.

    Returns (surviving quant, signed delta). The quant is None when the count
    was zero and the row was pruned; the delta is positive for stock found and
    negative for stock written off.
    """
    quant = _get_quant(db, company_id, quant_id)
    # Both read before the count runs: a row that counts to zero is pruned, so
    # `quant` is detached by the time there is anything to say about it.
    before = Decimal(str(quant.quantity or 0))
    variant, location = quant.product, quant.location
    lot_name = quant.lot.name if quant.lot is not None else None

    survivor, delta = _apply_count(
        db,
        company_id,
        variant,
        location,
        counted_quantity,
        lot_id=quant.lot_id,
        acting_user_id=acting_user_id,
    )

    from .chatter_log import log_adjustment

    log_adjustment(
        db,
        company_id,
        variant=variant,
        location=location,
        before=before,
        after=before + delta,
        lot_name=lot_name,
        actor_id=acting_user_id,
    )
    safe_commit(db)
    return survivor, delta


def count_stock_at(
    db: Session,
    company_id: UUID,
    product_id: UUID,
    location_id: UUID,
    counted_quantity: Decimal,
    *,
    lot_id: UUID | None = None,
    acting_user_id: UUID | None = None,
) -> tuple[StockQuant | None, Decimal]:
    """Count a product in at a shelf, whether or not the system knows of any.

    The gap this closes (NAP-182): a quant row is deleted the moment it reaches
    zero, so a product that ran down to nothing had no id to address and no way
    back up. Finding stock on a shelf the system calls empty is an ordinary
    warehouse event, and the only workaround was to invent a receipt from a
    vendor who supplied nothing — a false movement, and on a valued category a
    false journal entry too.

    This adds a caller, not a writer: the quant is still created by
    ``update_available_quantity`` and nothing writes a level directly.
    """
    variant = _resolve_countable_variant(db, company_id, product_id)
    location = _resolve_countable_location(db, company_id, location_id)
    return _apply_count(
        db,
        company_id,
        variant,
        location,
        counted_quantity,
        lot_id=lot_id,
        acting_user_id=acting_user_id,
    )


def relocate_quant(
    db: Session,
    company_id: UUID,
    quant_id: UUID,
    destination_id: UUID,
    quantity: Decimal | None = None,
    *,
    acting_user_id: UUID | None = None,
) -> tuple[StockQuant | None, StockQuant | None, Decimal]:
    """Carry stock from one internal location to another.

    ``quantity`` defaults to the whole quant. Returns (source, destination,
    quantity moved); the source is None when it emptied and was pruned.
    """
    from .models import MoveOriginKind

    quant = _get_quant(db, company_id, quant_id)
    source = quant.location
    lot_name = quant.lot.name if quant.lot is not None else None

    destination = (
        db.query(StockLocation)
        .filter_by(id=destination_id, company_id=company_id)
        .first()
    )
    if destination is None:
        _not_found("Destination shelf")
    if destination.usage != LocationUsage.internal:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"'{destination.complete_name}' is not a shelf, "
                "so stock cannot be moved there."
            ),
        )
    if destination.id == source.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This stock is already on that shelf.",
        )

    available = quant.quantity or Decimal("0")
    qty = available if quantity is None else Decimal(str(quantity))
    if qty <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Relocated quantity must be greater than zero.",
        )
    if qty > available:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Only {available} available at {source.complete_name}; "
                f"cannot relocate {qty}."
            ),
        )

    variant = quant.product
    # No journal entry here, and that is the rule rather than an omission
    # (NAP-140): a relocation is internal→internal, the same goods on a
    # different shelf. Total value is unchanged, so any entry would be noise.
    _record_move(
        db,
        quant.company_id,
        variant,
        source,
        destination,
        qty,
        MoveOriginKind.relocation,
        lot_id=quant.lot_id,
        acting_user_id=acting_user_id,
    )

    # The batch travels with the goods. Without `lot_id` these two wrote the
    # LOT-LESS quant at both ends, so a tracked shelf lost 4 under its batch on
    # paper and gained 4 under no batch at all. Location totals still balanced,
    # which is exactly why it went unseen — the move record already carried the
    # lot, so only the quants disagreed.
    remaining = update_available_quantity(
        db, variant, source, -qty, lot_id=quant.lot_id
    )
    moved = update_available_quantity(
        db, variant, destination, qty, lot_id=quant.lot_id
    )

    # A note on the product's thread, so the movement carries a "why" (NAP-210).
    # Read the batch name before the commit: the source quant is pruned when it
    # empties, and `quant.lot` is unreachable afterwards.
    from .chatter_log import log_relocation

    log_relocation(
        db,
        company_id,
        variant=variant,
        source=source,
        destination=destination,
        quantity=qty,
        lot_name=lot_name,
        actor_id=acting_user_id,
    )
    safe_commit(db)
    return remaining, moved, qty


# ── Warehouse + picking types (read-only in this cut) ─────────────────────────


def list_warehouses(db: Session, company_id: UUID) -> list[StockWarehouse]:
    return (
        db.query(StockWarehouse)
        .filter_by(company_id=company_id)
        .order_by(StockWarehouse.name)
        .all()
    )


def get_default_warehouse(db: Session, company_id: UUID) -> StockWarehouse | None:
    """The tenant's single default warehouse — every later story starts here."""
    return (
        db.query(StockWarehouse)
        .filter_by(company_id=company_id, is_default=True)
        .first()
    )


def list_picking_types(db: Session, company_id: UUID) -> list[StockPickingType]:
    return (
        db.query(StockPickingType)
        .filter_by(company_id=company_id)
        .order_by(StockPickingType.sequence, StockPickingType.name)
        .all()
    )


# ── Settings (per-tenant singleton) ───────────────────────────────────────────


def new_count_sequence(db: Session, company_id: UUID):
    """Provision the 1:1 Sequence count sheets are numbered from.

    ``inventory_settings.sequence_id`` is NOT NULL (migration 4c5d6e7f8a9b),
    which backfilled existing rows but left new-tenant creation without one,
    so this mirrors the shape that migration used: ``CNT/``, no_gap, padding 5.
    """
    from api.v1.sequences.models import SequenceImplementation
    from api.v1.sequences.schemas import SequenceCreate
    from api.v1.sequences.services import create_sequence

    return create_sequence(
        db,
        SequenceCreate(
            name="Inventory Count Sequence",
            implementation=SequenceImplementation.no_gap,
            prefix="CNT/",
            number_next=1,
            number_increment=1,
            padding=5,
            company_id=company_id,
        ),
    )


def get_or_create_settings(db: Session, company_id: UUID) -> InventorySettings:
    row = db.query(InventorySettings).filter_by(company_id=company_id).first()
    if row is None:
        row = InventorySettings(
            company_id=company_id,
            sequence_id=new_count_sequence(db, company_id).id,
        )
        db.add(row)
        safe_commit(db)
        db.refresh(row)
    return row


def get_settings(db: Session, company_id: UUID) -> InventorySettingsResponse:
    return InventorySettingsResponse.model_validate(
        get_or_create_settings(db, company_id)
    )


def update_settings(
    db: Session, company_id: UUID, data: InventorySettingsUpdate
) -> InventorySettingsResponse:
    settings = get_or_create_settings(db, company_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(settings, key, value)
    safe_commit(db)
    db.refresh(settings)
    return InventorySettingsResponse.model_validate(settings)
