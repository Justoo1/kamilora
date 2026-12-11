"""Inventory seed (NAP-130 / S1) — every tenant gets a working warehouse.

Covers AC-1 ("a new company gets a default warehouse with View/Stock/Input
locations and incoming & outgoing picking types") plus the reseed regression
("exactly one default warehouse per company after reseed").
"""

from api.v1.inventory.models import (
    InventorySettings,
    LocationUsage,
    PickingTypeCode,
    StockLocation,
    StockPickingType,
    StockWarehouse,
)
from api.v1.inventory.seed import (
    DEFAULT_WAREHOUSE_CODE,
    seed_inventory_defaults,
)


def test_seed_creates_one_default_warehouse(db, fresh_company):
    seed_inventory_defaults(db)

    warehouses = db.query(StockWarehouse).filter_by(company_id=fresh_company.id).all()
    assert len(warehouses) == 1
    assert warehouses[0].is_default is True
    assert warehouses[0].code == DEFAULT_WAREHOUSE_CODE


def test_seed_creates_view_stock_and_input_locations(db, fresh_company):
    seed_inventory_defaults(db)
    wh = db.query(StockWarehouse).filter_by(company_id=fresh_company.id).first()

    view = db.query(StockLocation).filter_by(id=wh.view_location_id).first()
    stock = db.query(StockLocation).filter_by(id=wh.lot_stock_id).first()
    wh_input = db.query(StockLocation).filter_by(id=wh.wh_input_stock_loc_id).first()

    assert view.usage == LocationUsage.view
    assert view.complete_name == "WH"
    assert stock.usage == LocationUsage.internal
    assert stock.complete_name == "WH/Stock"
    assert wh_input.complete_name == "WH/Input"


def test_seed_creates_only_stock_and_input(db, fresh_company):
    """Two internal locations and nothing else. Shelves are the tenant's own to
    add — a demo "Shelf 1" was one more row to explain or delete."""
    seed_inventory_defaults(db)

    internal = {
        loc.complete_name
        for loc in db.query(StockLocation).filter_by(
            company_id=fresh_company.id, usage=LocationUsage.internal
        )
    }
    assert internal == {"WH/Stock", "WH/Input"}


def test_seed_creates_incoming_and_outgoing_picking_types(db, fresh_company):
    seed_inventory_defaults(db)
    wh = db.query(StockWarehouse).filter_by(company_id=fresh_company.id).first()

    types = db.query(StockPickingType).filter_by(company_id=fresh_company.id).all()
    assert {t.code for t in types} == {
        PickingTypeCode.incoming,
        PickingTypeCode.outgoing,
    }

    in_type = next(t for t in types if t.code == PickingTypeCode.incoming)
    out_type = next(t for t in types if t.code == PickingTypeCode.outgoing)

    # The warehouse points back at both — S4/S6 resolve their defaults this way.
    assert wh.in_type_id == in_type.id
    assert wh.out_type_id == out_type.id

    # Receipts land in stock; deliveries leave from it.
    assert in_type.default_location_dest_id == wh.lot_stock_id
    assert out_type.default_location_src_id == wh.lot_stock_id


def test_seed_wires_picking_types_to_shared_virtual_locations(db, fresh_company):
    seed_inventory_defaults(db)
    types = db.query(StockPickingType).filter_by(company_id=fresh_company.id).all()
    in_type = next(t for t in types if t.code == PickingTypeCode.incoming)
    out_type = next(t for t in types if t.code == PickingTypeCode.outgoing)

    src = db.query(StockLocation).filter_by(id=in_type.default_location_src_id).first()
    dest = (
        db.query(StockLocation).filter_by(id=out_type.default_location_dest_id).first()
    )

    assert src.usage == LocationUsage.supplier
    assert dest.usage == LocationUsage.customer
    # Shared, not tenant-owned — that's what makes a move balance.
    assert src.company_id is None
    assert dest.company_id is None


def test_shared_virtual_locations_are_global_singletons(db, fresh_company):
    seed_inventory_defaults(db)

    for usage in (
        LocationUsage.supplier,
        LocationUsage.customer,
        LocationUsage.inventory,
    ):
        rows = (
            db.query(StockLocation)
            .filter(StockLocation.company_id.is_(None), StockLocation.usage == usage)
            .all()
        )
        assert len(rows) == 1, f"{usage} virtual location must be a single global row"


def test_seed_creates_settings_row(db, fresh_company):
    seed_inventory_defaults(db)

    settings = (
        db.query(InventorySettings).filter_by(company_id=fresh_company.id).first()
    )
    assert settings is not None
    assert settings.storage_locations is True


def test_seed_is_idempotent(db, fresh_company):
    seed_inventory_defaults(db)
    seed_inventory_defaults(db)  # second run must not duplicate anything

    assert db.query(StockWarehouse).filter_by(company_id=fresh_company.id).count() == 1
    assert (
        db.query(StockPickingType).filter_by(company_id=fresh_company.id).count() == 2
    )
    assert (
        db.query(InventorySettings).filter_by(company_id=fresh_company.id).count() == 1
    )
    # Structure only -- WH, Stock, Input -- counted once.
    assert db.query(StockLocation).filter_by(company_id=fresh_company.id).count() == 3


def test_reseed_keeps_exactly_one_default_warehouse_per_company(db, fresh_company):
    seed_inventory_defaults(db)
    seed_inventory_defaults(db)

    defaults = (
        db.query(StockWarehouse)
        .filter_by(company_id=fresh_company.id, is_default=True)
        .count()
    )
    assert defaults == 1
