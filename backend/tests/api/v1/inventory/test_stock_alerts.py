"""Running low (Nii, 2026-10-20: "a toast for the inventory when a particular
stock has reached a minimum or a stock is running out").

A screen asks straight after it moved stock out which of the products it moved
are now short, and toasts the answer. Two answers: below a reordering rule's
minimum, or nothing left on any shelf.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import LocationUsage, StockLocation
from api.v1.inventory.services import recompute_complete_name
from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)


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


def _variant(db, company_id, uom, *, storable=True):
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
        name=f"Gloves {uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=storable,
        tracking=ProductTracking.none,
        categ_id=category.id,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(company_id=company_id, product_tmpl_id=template.id)
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def shelf(db, seeded_company, seeded_inventory):
    stock = (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .one()
    )
    row = StockLocation(
        company_id=seeded_company.id,
        name=f"Shelf {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=stock.id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


def _rule(client, headers, product_id, location_id, min_qty):
    resp = client.post(
        "/inventory/reorder-rules",
        json={
            "product_id": str(product_id),
            "location_id": str(location_id),
            "min_qty": str(min_qty),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _stock_in(client, headers, product_id, location_id, qty):
    resp = client.post(
        "/inventory/quants/adjust",
        json={
            "product_id": str(product_id),
            "location_id": str(location_id),
            "counted_quantity": str(qty),
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


def _alerts(client, headers, *products):
    query = "&".join(f"product_id={p.id}" for p in products)
    resp = client.get(f"/inventory/stock-alerts?{query}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_product_below_its_minimum_is_named_with_its_shelf_and_figures(
    client, db, seeded_company, uom, shelf, inventory_admin_headers
):
    gloves = _variant(db, seeded_company.id, uom)
    rule = _rule(client, inventory_admin_headers, gloves.id, shelf.id, 50)
    _stock_in(client, inventory_admin_headers, gloves.id, shelf.id, 40)

    [alert] = _alerts(client, inventory_admin_headers, gloves)
    assert alert["kind"] == "below_minimum"
    assert alert["product_name"] == rule["product_name"]
    assert alert["location_name"] == shelf.complete_name
    assert Decimal(alert["on_hand"]) == Decimal("40")
    assert Decimal(alert["min_qty"]) == Decimal("50")


def test_a_product_with_nothing_left_is_out_of_stock_once(
    client, db, seeded_company, uom, shelf, inventory_admin_headers
):
    """Out everywhere is said once, not once per rule."""
    gloves = _variant(db, seeded_company.id, uom)
    _rule(client, inventory_admin_headers, gloves.id, shelf.id, 50)
    _stock_in(client, inventory_admin_headers, gloves.id, shelf.id, 5)
    _stock_in(client, inventory_admin_headers, gloves.id, shelf.id, 0)

    [alert] = _alerts(client, inventory_admin_headers, gloves)
    assert alert["kind"] == "out_of_stock"
    assert alert["location_name"] is None
    assert Decimal(alert["on_hand"]) == Decimal("0")


def test_stock_off_the_shelves_does_not_count(
    client, db, seeded_company, uom, inventory_admin_headers
):
    """Goods in transit, or sitting in a virtual location, are on no shelf."""
    from api.v1.inventory.models import StockQuant

    gloves = _variant(db, seeded_company.id, uom)
    transit = StockLocation(
        company_id=seeded_company.id,
        name=f"Transit {uuid.uuid4().hex[:6]}",
        usage=LocationUsage.transit,
    )
    db.add(transit)
    db.flush()
    db.add(
        StockQuant(
            company_id=seeded_company.id,
            product_id=gloves.id,
            location_id=transit.id,
            quantity=Decimal("20"),
        )
    )
    db.commit()

    [alert] = _alerts(client, inventory_admin_headers, gloves)
    assert alert["kind"] == "out_of_stock"


def test_a_product_with_enough_says_nothing(
    client, db, seeded_company, uom, shelf, inventory_admin_headers
):
    gloves = _variant(db, seeded_company.id, uom)
    _rule(client, inventory_admin_headers, gloves.id, shelf.id, 10)
    _stock_in(client, inventory_admin_headers, gloves.id, shelf.id, 40)
    # A product with stock and no rule has no minimum to fall below.
    tips = _variant(db, seeded_company.id, uom)
    _stock_in(client, inventory_admin_headers, tips.id, shelf.id, 3)

    assert _alerts(client, inventory_admin_headers, gloves, tips) == []


def test_only_products_inventory_counts(
    client, db, seeded_company, uom, inventory_admin_headers
):
    """An uncounted product has no stock figure to be out of."""
    tape = _variant(db, seeded_company.id, uom, storable=False)
    assert _alerts(client, inventory_admin_headers, tape) == []


def test_another_companys_product_says_nothing(
    client, db, seeded_company, uom, inventory_admin_headers, other_tenant_headers
):
    gloves = _variant(db, seeded_company.id, uom)
    assert _alerts(client, other_tenant_headers, gloves) == []
    assert _alerts(client, inventory_admin_headers, gloves)[0]["kind"] == "out_of_stock"


def test_anyone_in_inventory_may_ask(
    client, db, seeded_company, uom, inventory_user_headers
):
    gloves = _variant(db, seeded_company.id, uom)
    assert _alerts(client, inventory_user_headers, gloves)[0]["kind"] == "out_of_stock"
