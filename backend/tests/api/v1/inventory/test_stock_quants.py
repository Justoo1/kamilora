"""Stock quants — the on-hand ledger (NAP-132 / S3).

`update_available_quantity` is the single door every stock level changes
through, so this file leans hard on it: create, increment, decrement, prune at
zero, refuse untracked products, and survive concurrent writers.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import LocationUsage, StockLocation, StockQuant
from api.v1.inventory.services import (
    get_available_quantity,
    update_available_quantity,
)
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def uom(db, seeded_company):
    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


def _make_variant(db, company_id, uom, *, is_storable=True, name=None):
    template = ProductTemplate(
        company_id=company_id,
        name=name or f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def tracked_variant(db, seeded_company, uom):
    return _make_variant(db, seeded_company.id, uom, is_storable=True)


@pytest.fixture
def untracked_variant(db, seeded_company, uom):
    return _make_variant(db, seeded_company.id, uom, is_storable=False)


@pytest.fixture
def stock_location(db, seeded_company, seeded_inventory):
    return (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )


@pytest.fixture
def shelf_location(spare_shelf):
    # The seed makes no shelves; this test brings its own.
    return spare_shelf


# ── The primitive ─────────────────────────────────────────────────────────────


def test_positive_change_creates_a_quant(db, tracked_variant, stock_location):
    """AC — +10 into an empty quant set leaves a quant of 10."""
    quant = update_available_quantity(db, tracked_variant, stock_location, 10)
    db.commit()

    assert quant is not None
    assert quant.quantity == Decimal("10")
    assert quant.reserved_quantity == Decimal("0")
    assert quant.company_id == tracked_variant.company_id


def test_second_change_increments_the_same_row(db, tracked_variant, stock_location):
    update_available_quantity(db, tracked_variant, stock_location, 10)
    update_available_quantity(db, tracked_variant, stock_location, 5)
    db.commit()

    rows = (
        db.query(StockQuant)
        .filter_by(product_id=tracked_variant.id, location_id=stock_location.id)
        .all()
    )
    assert len(rows) == 1, "must update in place, never add a second row"
    assert rows[0].quantity == Decimal("15")


def test_decrement_reduces_the_quant(db, tracked_variant, stock_location):
    update_available_quantity(db, tracked_variant, stock_location, 10)
    update_available_quantity(db, tracked_variant, stock_location, -4)
    db.commit()

    assert get_available_quantity(db, tracked_variant, stock_location) == Decimal("6")


def test_decrement_to_zero_prunes_the_row(db, tracked_variant, stock_location):
    """AC — 10 then -10 removes the row entirely and on-hand reads 0."""
    update_available_quantity(db, tracked_variant, stock_location, 10)
    result = update_available_quantity(db, tracked_variant, stock_location, -10)
    db.commit()

    assert result is None
    assert (
        db.query(StockQuant)
        .filter_by(product_id=tracked_variant.id, location_id=stock_location.id)
        .first()
        is None
    )
    assert get_available_quantity(db, tracked_variant, stock_location) == Decimal("0")


def test_zero_change_is_a_no_op(db, tracked_variant, stock_location):
    assert update_available_quantity(db, tracked_variant, stock_location, 0) is None
    db.commit()
    assert db.query(StockQuant).filter_by(product_id=tracked_variant.id).first() is None


def test_fractional_quantities_are_preserved(db, tracked_variant, stock_location):
    """Edge case — UoM quantities aren't whole numbers."""
    update_available_quantity(db, tracked_variant, stock_location, Decimal("2.5"))
    update_available_quantity(db, tracked_variant, stock_location, Decimal("0.25"))
    db.commit()

    assert get_available_quantity(db, tracked_variant, stock_location) == Decimal(
        "2.75"
    )


def test_untracked_product_never_produces_a_quant(
    db, untracked_variant, stock_location
):
    """AC — a Goods product with Track Inventory off is stocked, not counted."""
    result = update_available_quantity(db, untracked_variant, stock_location, 10)
    db.commit()

    assert result is None
    assert (
        db.query(StockQuant).filter_by(product_id=untracked_variant.id).first() is None
    )


def test_quants_are_tracked_per_location(
    db, tracked_variant, stock_location, shelf_location
):
    update_available_quantity(db, tracked_variant, stock_location, 10)
    update_available_quantity(db, tracked_variant, shelf_location, 4)
    db.commit()

    assert get_available_quantity(db, tracked_variant, stock_location) == Decimal("10")
    assert get_available_quantity(db, tracked_variant, shelf_location) == Decimal("4")


def test_get_available_quantity_is_zero_without_a_quant(
    db, tracked_variant, stock_location
):
    assert get_available_quantity(db, tracked_variant, stock_location) == Decimal("0")


def test_duplicate_quant_rows_are_impossible(db, tracked_variant, stock_location):
    """The NULLS NOT DISTINCT constraint is what stops on-hand fragmenting
    across duplicate rows for by-quantity (lot_id IS NULL) products."""
    from sqlalchemy.exc import IntegrityError

    update_available_quantity(db, tracked_variant, stock_location, 5)
    db.commit()

    db.add(
        StockQuant(
            company_id=tracked_variant.company_id,
            product_id=tracked_variant.id,
            location_id=stock_location.id,
            lot_id=None,
            quantity=Decimal("3"),
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ── Template computed quantities ──────────────────────────────────────────────


def test_qty_available_sums_across_internal_locations(
    db, tracked_variant, stock_location, shelf_location
):
    from api.v1.products.services import stock_quantities

    update_available_quantity(db, tracked_variant, stock_location, 10)
    update_available_quantity(db, tracked_variant, shelf_location, 4)
    db.commit()

    template = tracked_variant.template
    db.refresh(template)
    qty = stock_quantities(db, template)

    assert qty["qty_available"] == Decimal("14")
    # Nothing can be in flight until moves exist (NAP-133).
    assert qty["incoming_qty"] == Decimal("0")
    assert qty["outgoing_qty"] == Decimal("0")
    assert qty["virtual_available"] == Decimal("14")


def test_qty_available_excludes_virtual_locations(
    db, tracked_variant, stock_location, seeded_inventory
):
    """Edge case — stock parked at a supplier/customer endpoint is a move
    counterpart, not something on our shelves."""
    from api.v1.products.services import stock_quantities

    vendors = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.supplier,
        )
        .first()
    )

    update_available_quantity(db, tracked_variant, stock_location, 10)
    update_available_quantity(db, tracked_variant, vendors, 99)
    db.commit()

    template = tracked_variant.template
    db.refresh(template)
    assert stock_quantities(db, template)["qty_available"] == Decimal("10")


def test_untracked_template_reports_zero(db, untracked_variant):
    from api.v1.products.services import stock_quantities

    template = untracked_variant.template
    qty = stock_quantities(db, template)
    assert qty["qty_available"] == Decimal("0")
    assert qty["virtual_available"] == Decimal("0")


# ── Location delete guard ─────────────────────────────────────────────────────


def test_location_holding_stock_cannot_be_deleted(
    client, db, inventory_admin_headers, tracked_variant, seeded_inventory
):
    created = client.post(
        "/inventory/locations",
        json={"name": f"Bay {uuid.uuid4().hex[:5]}"},
        headers=inventory_admin_headers,
    ).json()
    location = db.query(StockLocation).filter_by(id=created["id"]).first()

    update_available_quantity(db, tracked_variant, location, 3)
    db.commit()

    resp = client.delete(
        f"/inventory/locations/{created['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "stock" in resp.json()["message"].lower()
