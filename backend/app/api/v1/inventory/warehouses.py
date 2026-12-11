"""Warehouses and operation types, as things people create (NAP-142).

Both existed only as seed output before this: read-only lists, with no way to
make a second warehouse or rename the one you had. The seed stays — a new
company still gets a warehouse automatically, which is what Odoo does too —
but it is no longer the only way to get one.

**Creating a warehouse scaffolds its structure.** Odoo's model, and the reason
this is CRUD rather than a chore: a warehouse is not one row, it is a location
tree plus the operation types that move stock through it. Asking someone to
hand-build six correctly-wired rows before they can receive anything would be
a worse product than the seed it replaces.

Everything the scaffold makes is ordinary editable data. Nothing is locked, so
a tenant who wants a different shape can have one.

**What it deliberately does not touch:** the shared virtual locations (Vendors,
Customers, Inventory adjustment). Those carry ``company_id IS NULL`` — no
tenant owns them, every tenant reads them, and each new warehouse points its
operation types at the same ones.
"""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import (
    InventorySettings,
    LocationUsage,
    PickingState,
    PickingTypeCode,
    StockLocation,
    StockPicking,
    StockPickingType,
    StockWarehouse,
)
from .schemas import OperationTypeOverview
from .services import recompute_complete_name

STOCK_LOCATION_NAME = "Stock"
INPUT_LOCATION_NAME = "Input"


def _not_found(label: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


# ── Lookup ────────────────────────────────────────────────────────────────────


def get_warehouse(db: Session, company_id: UUID, warehouse_id: UUID) -> StockWarehouse:
    row = (
        db.query(StockWarehouse)
        .filter_by(id=warehouse_id, company_id=company_id)
        .first()
    )
    if row is None:
        _not_found("Warehouse")
    return row


def get_picking_type(db: Session, company_id: UUID, type_id: UUID) -> StockPickingType:
    row = (
        db.query(StockPickingType).filter_by(id=type_id, company_id=company_id).first()
    )
    if row is None:
        _not_found("Operation type")
    return row


def _shared_location(db: Session, usage: LocationUsage) -> StockLocation | None:
    """The global counterparty for this direction — Vendors in, Customers out."""
    return (
        db.query(StockLocation)
        .filter(StockLocation.company_id.is_(None), StockLocation.usage == usage)
        .first()
    )


def _assert_code_free(
    db: Session, company_id: UUID, code: str, *, exclude_id: UUID | None = None
) -> None:
    """A code is a namespace, not a label.

    Every transfer reference starts with it, so two warehouses sharing one
    would produce two different documents both called WH/IN/00001.
    """
    query = db.query(StockWarehouse).filter_by(company_id=company_id, code=code)
    if exclude_id is not None:
        query = query.filter(StockWarehouse.id != exclude_id)
    if query.first() is not None:
        _invalid(
            f"A warehouse with code '{code}' already exists. Codes must be unique "
            "— they prefix every transfer reference."
        )


# ── Create ────────────────────────────────────────────────────────────────────


def _add_location(
    db: Session, company_id: UUID, name: str, usage: LocationUsage, parent_id
) -> StockLocation:
    loc = StockLocation(
        company_id=company_id,
        name=name,
        usage=usage,
        location_id=parent_id,
        # Not is_seed: a warehouse someone created is theirs to reshape, and
        # is_seed is what marks a row undeletable.
        is_seed=False,
    )
    db.add(loc)
    db.flush()
    recompute_complete_name(db, loc)
    return loc


def create_warehouse(db: Session, company_id: UUID, data) -> StockWarehouse:
    """Create a warehouse and the structure it needs to be usable.

    The view location is named after the code so paths read ``LAB/Stock`` —
    the same shape the reference numbers use, which is what makes a transfer
    reference legible at a glance.
    """
    code = (data.code or "").strip().upper()
    name = (data.name or "").strip()
    if not code:
        _invalid("A warehouse needs a code — it prefixes every transfer reference.")
    if not name:
        _invalid("A warehouse needs a name.")
    _assert_code_free(db, company_id, code)

    view = _add_location(db, company_id, code, LocationUsage.view, None)
    stock = _add_location(
        db, company_id, STOCK_LOCATION_NAME, LocationUsage.internal, view.id
    )
    wh_input = _add_location(
        db, company_id, INPUT_LOCATION_NAME, LocationUsage.internal, view.id
    )

    # The first warehouse a company has is its default; later ones are not,
    # unless someone says so.
    is_first = db.query(StockWarehouse).filter_by(company_id=company_id).first() is None

    warehouse = StockWarehouse(
        company_id=company_id,
        name=name,
        code=code,
        is_default=is_first,
        view_location_id=view.id,
        lot_stock_id=stock.id,
        wh_input_stock_loc_id=wh_input.id,
    )
    db.add(warehouse)
    db.flush()

    vendors = _shared_location(db, LocationUsage.supplier)
    customers = _shared_location(db, LocationUsage.customer)

    in_type = StockPickingType(
        company_id=company_id,
        name="Receipts",
        code=PickingTypeCode.incoming,
        sequence=1,
        sequence_code="IN",
        warehouse_id=warehouse.id,
        default_location_src_id=vendors.id if vendors else None,
        default_location_dest_id=stock.id,
        sequence_id=_picking_type_sequence(db, company_id, code, "IN").id,
    )
    out_type = StockPickingType(
        company_id=company_id,
        name="Delivery Orders",
        code=PickingTypeCode.outgoing,
        sequence=2,
        sequence_code="OUT",
        warehouse_id=warehouse.id,
        default_location_src_id=stock.id,
        default_location_dest_id=customers.id if customers else None,
        sequence_id=_picking_type_sequence(db, company_id, code, "OUT").id,
    )
    db.add_all([in_type, out_type])
    db.flush()

    warehouse.in_type_id = in_type.id
    warehouse.out_type_id = out_type.id

    _enable_storage_locations(db, company_id)

    safe_commit(db)
    db.refresh(warehouse)
    return warehouse


def _picking_type_sequence(
    db: Session,
    company_id: UUID,
    warehouse_code: str,
    sequence_code: str,
):
    """Provision the 1:1 Sequence a picking type numbers its transfers from.

    ``stock_picking_types.sequence_id`` is NOT NULL (migration 4c5d6e7f8a9b),
    which backfilled existing rows but left new-warehouse creation without a
    sequence — so this mirrors the shape that migration used: ``WH/IN/`` style
    prefix, no_gap, padding 5.
    """
    from api.v1.sequences.models import SequenceImplementation
    from api.v1.sequences.schemas import SequenceCreate
    from api.v1.sequences.services import create_sequence

    return create_sequence(
        db,
        SequenceCreate(
            name=f"Picking {warehouse_code}/{sequence_code}",
            implementation=SequenceImplementation.no_gap,
            prefix=f"{warehouse_code}/{sequence_code}/",
            number_next=1,
            number_increment=1,
            padding=5,
            company_id=company_id,
        ),
    )


def _enable_storage_locations(db: Session, company_id: UUID) -> None:
    """Force ``storage_locations`` on, because this warehouse just created some.

    A second warehouse is meaningless without locations — the scaffold above
    has already laid down Stock and Input under the view location, so leaving
    the flag off would hide a tree we just built (NAP-153).

    Deliberately NOT ``services.get_or_create_settings``: that commits, which
    would split this into two transactions and let the warehouse land without
    the flag. The caller's ``safe_commit`` is the only commit, so the flip and
    the warehouse are atomic — neither can arrive alone.
    """
    from .services import new_count_sequence

    settings = db.query(InventorySettings).filter_by(company_id=company_id).first()
    if settings is None:
        # Column default is already True; spelled out because the point here is
        # the guarantee, not the default.
        db.add(
            InventorySettings(
                company_id=company_id,
                storage_locations=True,
                sequence_id=new_count_sequence(db, company_id).id,
            )
        )
    else:
        settings.storage_locations = True
    db.flush()


# ── Update ────────────────────────────────────────────────────────────────────


def update_warehouse(
    db: Session, company_id: UUID, warehouse_id: UUID, data
) -> StockWarehouse:
    """Rename a warehouse, or change its code.

    Changing the code renames the view location with it, so the tree keeps
    matching the references. Transfers already numbered keep the name they were
    given — a reference is a record of what happened, not a live formula.
    """
    warehouse = get_warehouse(db, company_id, warehouse_id)
    changes = data.model_dump(exclude_unset=True)

    if "code" in changes and changes["code"] is not None:
        code = changes["code"].strip().upper()
        if not code:
            _invalid("A warehouse needs a code.")
        _assert_code_free(db, company_id, code, exclude_id=warehouse.id)
        if warehouse.view_location_id and code != warehouse.code:
            view = (
                db.query(StockLocation).filter_by(id=warehouse.view_location_id).first()
            )
            if view is not None:
                view.name = code
                db.flush()
                recompute_complete_name(db, view)
        warehouse.code = code

    if "name" in changes and changes["name"] is not None:
        name = changes["name"].strip()
        if not name:
            _invalid("A warehouse needs a name.")
        warehouse.name = name

    if changes.get("is_default"):
        # One default per company, or "the default warehouse" means nothing.
        for other in (
            db.query(StockWarehouse)
            .filter(
                StockWarehouse.company_id == company_id,
                StockWarehouse.id != warehouse.id,
            )
            .all()
        ):
            other.is_default = False
        warehouse.is_default = True

    safe_commit(db)
    db.refresh(warehouse)
    return warehouse


# ── Delete ────────────────────────────────────────────────────────────────────


def delete_warehouse(db: Session, company_id: UUID, warehouse_id: UUID) -> None:
    """Remove a warehouse, but never one that is holding history.

    Deleting a warehouse with transfers against it would orphan documents whose
    references start with its code, and deleting one with stock on hand would
    make that stock unreachable. Both refuse, naming what is in the way, because
    "cannot delete" without a reason is not an answer anyone can act on.
    """
    from .models import StockPicking, StockQuant

    warehouse = get_warehouse(db, company_id, warehouse_id)

    picking_count = (
        db.query(StockPicking)
        .join(StockPickingType, StockPickingType.id == StockPicking.picking_type_id)
        .filter(StockPickingType.warehouse_id == warehouse.id)
        .count()
    )
    if picking_count:
        _conflict(
            f"{warehouse.name} has {picking_count} transfer(s) against it. "
            "Delete or cancel those first, or keep the warehouse for the record."
        )

    location_ids = [
        row.id
        for row in db.query(StockLocation.id).filter(
            StockLocation.company_id == company_id
        )
        if _belongs_to(db, row.id, warehouse)
    ]
    if location_ids:
        quant_count = (
            db.query(StockQuant)
            .filter(StockQuant.location_id.in_(location_ids))
            .count()
        )
        if quant_count:
            _conflict(
                f"{warehouse.name} still holds stock on {quant_count} "
                f"{'shelf' if quant_count == 1 else 'shelves'}. "
                "Move or write it off first."
            )

    # Break the warehouse ⇄ picking type cycle before deleting either side.
    warehouse.in_type_id = None
    warehouse.out_type_id = None
    db.flush()

    db.query(StockPickingType).filter_by(warehouse_id=warehouse.id).delete()
    db.flush()

    # Backstop, checked only now that this warehouse's own picking types
    # (which legitimately pointed into its own tree) are gone: any reference
    # still standing is an external one -- another warehouse's picking-type
    # default location, or a purchase order line's receive-to override --
    # that would otherwise be silently nulled out (SET NULL) with no error as
    # each location is torn down below.
    #
    # Checked directly against just those two FKs rather than through
    # delete_guard's generic metadata scan over every inbound FK on
    # stock_locations: that scan would also catch this *same* warehouse's own
    # StockLocation parent/child links and its own view_location_id/
    # lot_stock_id/... columns -- both about to disappear in this same
    # delete, not an external reference at all, which made the generic form
    # of this check reject every warehouse delete (including a brand-new,
    # empty one).
    other_picking_type = (
        db.query(StockPickingType)
        .filter(
            or_(
                StockPickingType.default_location_src_id.in_(location_ids),
                StockPickingType.default_location_dest_id.in_(location_ids),
            )
        )
        .first()
    )
    if other_picking_type:
        _conflict(
            f"{warehouse.name} still has a location set as operation type "
            f"'{other_picking_type.name}'s default location. Update that first."
        )

    # Imported locally: purchase is a peer module and this avoids an import
    # cycle (matches replenish.py's own pattern).
    from api.v1.purchase.models import PurchaseOrderLine

    po_line = (
        db.query(PurchaseOrderLine)
        .filter(PurchaseOrderLine.location_dest_id.in_(location_ids))
        .first()
    )
    if po_line:
        _conflict(
            f"{warehouse.name} still has a location set as a purchase order's "
            "receiving override. Update that purchase order first."
        )

    for location_id in location_ids:
        location = db.query(StockLocation).filter_by(id=location_id).first()
        if location is not None:
            db.delete(location)
    db.delete(warehouse)
    safe_commit(db)


def _belongs_to(db: Session, location_id: UUID, warehouse: StockWarehouse) -> bool:
    """Is this location inside the warehouse's own tree?"""
    seen = set()
    current = db.query(StockLocation).filter_by(id=location_id).first()
    while current is not None and current.id not in seen:
        if current.id == warehouse.view_location_id:
            return True
        seen.add(current.id)
        current = (
            db.query(StockLocation).filter_by(id=current.location_id).first()
            if current.location_id
            else None
        )
    return False


# ── Operation types ───────────────────────────────────────────────────────────


def _assert_sequence_code_free(
    db: Session,
    company_id: UUID,
    warehouse_id: UUID,
    sequence_code: str,
    *,
    exclude_id: UUID | None = None,
) -> None:
    """Two types in one warehouse cannot share a sequence code.

    Each keeps its own counter, so two coded ``IN`` would both issue
    WH/IN/00001 and the second would blow up on the picking-name constraint
    mid-transfer. Checked here so the answer is a sentence rather than an
    integrity error.
    """
    query = db.query(StockPickingType).filter_by(
        company_id=company_id,
        warehouse_id=warehouse_id,
        sequence_code=sequence_code,
    )
    if exclude_id is not None:
        query = query.filter(StockPickingType.id != exclude_id)
    clash = query.first()
    if clash is not None:
        _invalid(
            f"'{clash.name}' already uses the code {sequence_code} in this "
            "warehouse. Give this one a different code — it is what makes "
            "transfer references unique."
        )


def _default_endpoints(
    db: Session, warehouse: StockWarehouse, data
) -> tuple[UUID | None, UUID | None]:
    """Fill in whichever endpoint the caller left blank, per direction.

    * **incoming** — the shared Vendors location into the warehouse's stock.
    * **outgoing** — the warehouse's stock out to the shared Customers location.
    * **internal** — Input → Stock. Both ends are ours, which is the whole point
      of the direction; defaulting both to the same shelf would produce a type
      whose every transfer is a no-op, so the put-away pair is the useful guess.
      A warehouse with no Input location falls back to Stock on both ends and the
      operator picks a real source on the transfer itself.
    """
    src = data.default_location_src_id
    dest = data.default_location_dest_id

    if data.code == PickingTypeCode.internal:
        if src is None:
            src = warehouse.wh_input_stock_loc_id or warehouse.lot_stock_id
        if dest is None:
            dest = warehouse.lot_stock_id
        return src, dest

    incoming = data.code == PickingTypeCode.incoming
    if src is None:
        counterpart = _shared_location(db, LocationUsage.supplier)
        src = counterpart.id if incoming and counterpart else warehouse.lot_stock_id
    if dest is None:
        counterpart = _shared_location(db, LocationUsage.customer)
        dest = (
            warehouse.lot_stock_id
            if incoming
            else (counterpart.id if counterpart else None)
        )
    return src, dest


def create_picking_type(db: Session, company_id: UUID, data) -> StockPickingType:
    """Add an operation type to a warehouse.

    A warehouse can hold several in the same direction, the way Odoo does:
    "Receipts" and "Returns" are both incoming, each numbering its own
    documents. What they cannot share is a sequence code.

    Endpoints left blank are filled in the same way the scaffold fills them —
    an incoming type comes from the shared Vendors location into the
    warehouse's stock, an outgoing one goes the other way, and an internal one
    runs Input → Stock, the everyday put-away. Without that, it is possible to
    create a type that looks fine and then refuses every transfer made with it,
    because ``create_picking`` has no counterparty to use.
    """
    warehouse = get_warehouse(db, company_id, data.warehouse_id)
    sequence_code = (data.sequence_code or "").strip().upper() or "IN"
    _assert_sequence_code_free(db, company_id, warehouse.id, sequence_code)

    src, dest = _default_endpoints(db, warehouse, data)

    row = StockPickingType(
        company_id=company_id,
        name=(data.name or "").strip() or "Operation",
        code=data.code,
        sequence=data.sequence or 0,
        # Both schemas have carried this since transit shipped and neither
        # service read it, so a caller asking for a two-step type got a
        # one-step type back with no error — and the send/receive pair the flag
        # exists to unlock could not be reached through the API at all.
        #
        # Unstated now means two-step for an internal type, because that is
        # what the operation is: goods leave one shelf and arrive at another
        # some time later, and one-step asks you to pretend the journey took no
        # time. A receipt or delivery has a virtual counterparty at one end, so
        # there is nowhere for anything to wait and the answer stays False.
        # An explicit `false` is still honoured either way.
        two_step=(
            bool(data.two_step)
            if getattr(data, "two_step", None) is not None
            else data.code == PickingTypeCode.internal
        ),
        sequence_code=sequence_code,
        warehouse_id=warehouse.id,
        default_location_src_id=src,
        default_location_dest_id=dest,
        sequence_id=_picking_type_sequence(
            db, company_id, warehouse.code, sequence_code
        ).id,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_picking_type(
    db: Session, company_id: UUID, type_id: UUID, data
) -> StockPickingType:
    """Edit an operation type.

    Renaming a sequence code changes what *future* references look like; the
    transfers already numbered keep theirs, because a picking's name is a
    stored string fixed at creation rather than a formula.

    That same fact is why the counter can be moved **forward**: it is the
    migration case — references already ran to 4500 elsewhere, so the next one
    here should follow rather than restart. Moving it backward is the only
    genuinely unsafe direction, since it re-issues a number that exists and the
    collision lands on a failed transfer instead of a rejected edit.
    """
    row = get_picking_type(db, company_id, type_id)
    changes = data.model_dump(exclude_unset=True)

    if "sequence_number" in changes and changes["sequence_number"] is not None:
        from api.v1.sequences import services as sequences_services

        wanted = int(changes["sequence_number"])
        # References actually issued. Numbering moved onto the linked Sequence
        # (migration 4c5d6e7f8a9b), so `sequence_number` is a mirror that no
        # draw advances — reading it here reported 0 forever, which let a
        # backward move through and made a forward one do nothing.
        issued = max((row.number_sequence.number_next or 1) - 1, 0)
        if wanted < issued:
            _invalid(
                f"{row.name} has already issued {issued} reference(s). Setting "
                f"the counter to {wanted} would hand out numbers that exist, so "
                "the next transfer would fail. Choose a higher number."
            )
        # `wanted` is the last reference issued elsewhere, so the next draw is
        # the one after it.
        sequences_services.set_number_next(db, row.number_sequence, wanted + 1)
        row.sequence_number = wanted

    # `two_step` is a boolean, so it belongs in the loop below only because
    # `None` still means "not sent" — False is a real value here and must land.
    for field in (
        "name",
        "code",
        "sequence",
        "two_step",
        "default_location_src_id",
        "default_location_dest_id",
    ):
        if field in changes and changes[field] is not None:
            setattr(row, field, changes[field])

    if "sequence_code" in changes and changes["sequence_code"] is not None:
        code = changes["sequence_code"].strip().upper()
        if not code:
            _invalid("An operation type needs a sequence code.")
        if row.warehouse_id is not None:
            _assert_sequence_code_free(
                db, company_id, row.warehouse_id, code, exclude_id=row.id
            )
        row.sequence_code = code
        # Future references read the new code; the counter carries on rather
        # than restarting, and transfers already numbered keep their stored
        # names. The prefix lives on the Sequence, so rename it there too or
        # the next draw still spells the old code.
        warehouse = (
            db.query(StockWarehouse).filter_by(id=row.warehouse_id).first()
            if row.warehouse_id is not None
            else None
        )
        row.number_sequence.prefix = f"{warehouse.code if warehouse else 'WH'}/{code}/"

    safe_commit(db)
    db.refresh(row)
    return row


def delete_picking_type(db: Session, company_id: UUID, type_id: UUID) -> None:
    row = get_picking_type(db, company_id, type_id)
    count = db.query(StockPicking).filter_by(picking_type_id=row.id).count()
    if count:
        _conflict(
            f"{row.name} has {count} transfer(s) using it. Delete those first, or "
            "keep the operation type so their references still resolve."
        )

    # A warehouse pointing at this as its default in/out type must let go first.
    for warehouse in db.query(StockWarehouse).filter_by(company_id=company_id).all():
        if warehouse.in_type_id == row.id:
            warehouse.in_type_id = None
        if warehouse.out_type_id == row.id:
            warehouse.out_type_id = None
    db.flush()

    db.delete(row)
    safe_commit(db)


# ── Overview (NAP-157) ────────────────────────────────────────────────────────


def _start_of_today() -> datetime:
    """Midnight UTC today, as the cutoff for "late".

    Deliberately a calendar day rather than ``now()``. ``scheduled_date``
    defaults to ``now()`` on create, so comparing against the clock would mark
    every transfer late the moment it was made, and the card would never read
    zero on a working system.
    """
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def operation_type_overview(
    db: Session, company_id: UUID
) -> list[OperationTypeOverview]:
    """The three counts for every operation type, in ONE grouped query.

    One row per operation type the tenant owns, including types with no
    transfers at all — hence the LEFT OUTER JOIN. A tenant that has never
    received anything gets a full set of cards reading zero, which is the
    correct empty state for a landing page; an inner join would give it a blank
    screen instead.

    The overview IS the landing page, so this is deliberately not
    "fetch the pickings and count them client-side", and not one request per
    card either.

    ``company_id`` is filtered on both sides of the join. The type side alone
    would be enough today (types are tenant-owned), but the join condition is
    where a cross-tenant count would silently appear if that ever changed.
    """
    open_states = (PickingState.draft, PickingState.confirmed)
    is_open = StockPicking.state.in_(open_states)

    rows = (
        db.query(
            StockPickingType.id.label("picking_type_id"),
            StockPickingType.name.label("name"),
            StockPickingType.code.label("code"),
            StockWarehouse.name.label("warehouse_name"),
            func.count(StockPicking.id).filter(is_open).label("process_count"),
            func.count(StockPicking.id)
            .filter(is_open, StockPicking.scheduled_date < _start_of_today())
            .label("late_count"),
            func.count(StockPicking.id)
            .filter(is_open, StockPicking.backorder_id.isnot(None))
            .label("backorder_count"),
        )
        .outerjoin(
            StockPicking,
            and_(
                StockPicking.picking_type_id == StockPickingType.id,
                StockPicking.company_id == company_id,
            ),
        )
        .outerjoin(StockWarehouse, StockWarehouse.id == StockPickingType.warehouse_id)
        .filter(StockPickingType.company_id == company_id)
        .group_by(
            StockPickingType.id,
            StockPickingType.name,
            StockPickingType.code,
            StockPickingType.sequence,
            StockWarehouse.name,
        )
        .order_by(StockPickingType.sequence, StockPickingType.name)
        .all()
    )

    return [
        OperationTypeOverview(
            picking_type_id=row.picking_type_id,
            name=row.name,
            code=row.code,
            warehouse_name=row.warehouse_name,
            process_count=row.process_count or 0,
            late_count=row.late_count or 0,
            backorder_count=row.backorder_count or 0,
        )
        for row in rows
    ]
