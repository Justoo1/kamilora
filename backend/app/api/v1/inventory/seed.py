"""Seed the inventory skeleton every tenant needs before stock can move.

Two layers:

* **Shared virtual locations** — Vendors / Customers / Inventory adjustment.
  Created once globally (``company_id IS NULL``) and read by every tenant. They
  are the counterparts that make a move balance: goods arrive *from* Vendors and
  ship *to* Customers rather than materialising out of nothing.
* **Per-company warehouse** — one default warehouse, its View/Stock/Input
  location tree, and the incoming + outgoing picking types that receipts and
  deliveries hang off. Two internal locations, Stock and Input, and nothing
  else: shelves are the tenant's own to add, not demo furniture to delete.

Idempotent at both layers: safe to run on every boot and on every reseed.
"""

import logging

from sqlalchemy.orm import Session

from api.v1.company.models import Company

from .models import (
    InventorySettings,
    LocationUsage,
    PickingTypeCode,
    StockLocation,
    StockPickingType,
    StockWarehouse,
)
from .services import recompute_complete_name

logger = logging.getLogger(__name__)

DEFAULT_WAREHOUSE_NAME = "ATTS Warehouse"
DEFAULT_WAREHOUSE_CODE = "WH"

STOCK_LOCATION_NAME = "Stock"
INPUT_LOCATION_NAME = "Input"

# (name, usage) — the company-shared endpoints.
SHARED_VIRTUAL_LOCATIONS = [
    ("Vendors", LocationUsage.supplier),
    ("Customers", LocationUsage.customer),
    ("Inventory adjustment", LocationUsage.inventory),
    # Where goods sit while they are on the van (NAP-188). Shared like the
    # others, and the one virtual location that holds stock we still own —
    # which is why valuation counts it and the reorder roll-up does not.
    ("In transit", LocationUsage.transit),
    # Where stock goes when it is issued to a study or a facility room
    # (NAP-213). It is consumed on arrival — nothing comes back on its own and
    # no invoice is coming, so settlement leaves it alone.
    #
    # Seeded here rather than in the migration on purpose. PostgreSQL will not
    # let a newly added enum value be USED in the transaction that added it,
    # and alembic runs a revision as one transaction — so a migration that
    # added `consumption` and inserted this row would fail on the insert.
    # Seeding runs at startup, after migrations, in its own transaction, and it
    # is fetch-or-create, so existing tenants pick this up on the next boot
    # without a backfill.
    ("Consumption", LocationUsage.consumption),
]


def seed_inventory_defaults(db: Session) -> None:
    """Entry point — shared virtuals once, then the warehouse for each tenant."""
    _seed_shared_locations(db)
    for company in db.query(Company).all():
        _seed_for_company(db, company.id)
    db.commit()


def seed_inventory_for_company(db: Session, company_id) -> None:
    """The shared virtual locations (if missing) and one company's warehouse."""
    _seed_shared_locations(db)
    _seed_for_company(db, company_id)
    db.commit()


# ── Shared virtual locations ──────────────────────────────────────────────────


def _seed_shared_locations(db: Session) -> dict[LocationUsage, StockLocation]:
    """Create (or fetch) the global virtual endpoints, keyed by usage."""
    result: dict[LocationUsage, StockLocation] = {}
    for name, usage in SHARED_VIRTUAL_LOCATIONS:
        existing = (
            db.query(StockLocation)
            .filter(
                StockLocation.company_id.is_(None),
                StockLocation.usage == usage,
            )
            .first()
        )
        if existing is None:
            existing = StockLocation(
                company_id=None,
                name=name,
                complete_name=name,
                usage=usage,
                location_id=None,
                is_seed=True,
            )
            db.add(existing)
            db.flush()
        result[usage] = existing
    return result


# ── Per-company warehouse ─────────────────────────────────────────────────────


def _seed_for_company(db: Session, company_id) -> None:
    # One default warehouse per company — the guard that makes this idempotent.
    if db.query(StockWarehouse).filter_by(company_id=company_id).first():
        _ensure_settings(db, company_id)
        return

    logger.info("Seeding inventory defaults for company %s", company_id)
    shared = _seed_shared_locations(db)

    # The location tree. The view root is named after the warehouse code, so
    # paths read "WH/Stock/Shelf 3" exactly as the walkthrough shows.
    view_loc = _add_location(
        db, company_id, DEFAULT_WAREHOUSE_CODE, LocationUsage.view, None
    )
    stock_loc = _add_location(
        db, company_id, STOCK_LOCATION_NAME, LocationUsage.internal, view_loc.id
    )
    input_loc = _add_location(
        db, company_id, INPUT_LOCATION_NAME, LocationUsage.internal, view_loc.id
    )

    warehouse = StockWarehouse(
        company_id=company_id,
        name=DEFAULT_WAREHOUSE_NAME,
        code=DEFAULT_WAREHOUSE_CODE,
        is_default=True,
        view_location_id=view_loc.id,
        lot_stock_id=stock_loc.id,
        wh_input_stock_loc_id=input_loc.id,
    )
    db.add(warehouse)
    db.flush()

    # sequence_code is the middle segment of a picking reference — receipts
    # read "WH/IN/00001", deliveries "WH/OUT/00001" (NAP-133).
    from .warehouses import _picking_type_sequence

    in_type = StockPickingType(
        company_id=company_id,
        name="Receipts",
        code=PickingTypeCode.incoming,
        sequence=1,
        sequence_code="IN",
        warehouse_id=warehouse.id,
        default_location_src_id=shared[LocationUsage.supplier].id,
        default_location_dest_id=stock_loc.id,
        sequence_id=_picking_type_sequence(
            db, company_id, DEFAULT_WAREHOUSE_CODE, "IN"
        ).id,
    )
    out_type = StockPickingType(
        company_id=company_id,
        name="Delivery Orders",
        code=PickingTypeCode.outgoing,
        sequence=2,
        sequence_code="OUT",
        warehouse_id=warehouse.id,
        default_location_src_id=stock_loc.id,
        default_location_dest_id=shared[LocationUsage.customer].id,
        sequence_id=_picking_type_sequence(
            db, company_id, DEFAULT_WAREHOUSE_CODE, "OUT"
        ).id,
    )
    db.add_all([in_type, out_type])
    db.flush()

    warehouse.in_type_id = in_type.id
    warehouse.out_type_id = out_type.id

    _ensure_settings(db, company_id)
    db.flush()


def _add_location(
    db: Session,
    company_id,
    name: str,
    usage: LocationUsage,
    parent_id,
    *,
    is_seed: bool = True,
) -> StockLocation:
    loc = StockLocation(
        company_id=company_id,
        name=name,
        usage=usage,
        location_id=parent_id,
        is_seed=is_seed,
    )
    db.add(loc)
    db.flush()
    recompute_complete_name(db, loc)
    return loc


def _ensure_settings(db: Session, company_id) -> None:
    """Settings gets its own guard so pre-existing tenants pick up the row too."""
    from .services import new_count_sequence

    if db.query(InventorySettings).filter_by(company_id=company_id).first() is None:
        db.add(
            InventorySettings(
                company_id=company_id,
                sequence_id=new_count_sequence(db, company_id).id,
            )
        )
        db.flush()
