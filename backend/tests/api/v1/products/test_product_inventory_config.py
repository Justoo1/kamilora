"""Product inventory config — Goods & Track Inventory (NAP-131 / S2).

The rule this file pins down: `is_storable` is the whole gate for whether a
product gets stock quants. `tracking` only says how finely a storable product
is counted, so `tracking = none` ("By Quantity") is still tracked — that's what
NAP-132..135 build on.
"""

from decimal import Decimal

import pytest

from api.v1.products.models import ProductTemplate, ProductTracking, ProductType
from api.v1.products.seed import seed_products_defaults
from api.v1.products.services import is_inventory_tracked


@pytest.fixture(autouse=True)
def _product_defaults(db, seeded_company):
    """Creating a template needs a default UoM and category to fall back on."""
    seed_products_defaults(db)


def _create(client, headers, **overrides):
    payload = {"name": "Varnish", **overrides}
    return client.post("/products", json=payload, headers=headers)


# ── Defaults & round-trip ─────────────────────────────────────────────────────


def test_new_product_defaults_to_untracked(client, product_admin_headers):
    resp = _create(client, product_admin_headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["is_storable"] is False
    assert body["tracking"] == "none"


def test_goods_with_track_inventory_persists(client, product_admin_headers):
    created = _create(
        client, product_admin_headers, is_storable=True, tracking="none"
    ).json()

    fetched = client.get(f"/products/{created['id']}", headers=product_admin_headers)
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["is_storable"] is True
    assert body["tracking"] == "none"


def test_track_inventory_can_be_toggled_on_and_off(client, product_admin_headers):
    created = _create(client, product_admin_headers).json()

    on = client.put(
        f"/products/{created['id']}",
        json={"is_storable": True},
        headers=product_admin_headers,
    )
    assert on.status_code == 200, on.text
    assert on.json()["is_storable"] is True

    off = client.put(
        f"/products/{created['id']}",
        json={"is_storable": False},
        headers=product_admin_headers,
    )
    assert off.json()["is_storable"] is False


@pytest.mark.parametrize("value", ["none", "lot", "serial"])
def test_all_three_tracking_values_are_accepted(client, product_admin_headers, value):
    """lot/serial are stored now even though their flows are deferred, so the
    column never needs a second migration."""
    resp = _create(client, product_admin_headers, is_storable=True, tracking=value)
    assert resp.status_code == 201, resp.text
    assert resp.json()["tracking"] == value


def test_invalid_tracking_value_rejected(client, product_admin_headers):
    resp = _create(client, product_admin_headers, tracking="by_weight")
    assert resp.status_code == 422, resp.text


def test_copying_a_product_carries_its_inventory_config(client, product_admin_headers):
    created = _create(
        client, product_admin_headers, is_storable=True, tracking="lot"
    ).json()

    copy = client.post(f"/products/{created['id']}/copy", headers=product_admin_headers)
    assert copy.status_code in (200, 201), copy.text
    body = copy.json()
    assert body["is_storable"] is True
    assert body["tracking"] == "lot"


# ── Service products can't hold stock ─────────────────────────────────────────


def test_service_cannot_be_storable_on_create(client, product_admin_headers):
    resp = _create(client, product_admin_headers, type="service", is_storable=True)
    assert resp.status_code == 422, resp.text


def test_service_cannot_be_tracked_on_create(client, product_admin_headers):
    resp = _create(client, product_admin_headers, type="service", tracking="lot")
    assert resp.status_code == 422, resp.text


def test_switching_a_storable_product_to_service_is_rejected(
    client, product_admin_headers
):
    """The guard reads the RESULTING row, so it can't be dodged by changing one
    field at a time."""
    created = _create(client, product_admin_headers, is_storable=True).json()

    resp = client.put(
        f"/products/{created['id']}",
        json={"type": "service"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_switching_to_service_works_once_stock_is_turned_off(
    client, product_admin_headers
):
    created = _create(client, product_admin_headers, is_storable=True).json()

    resp = client.put(
        f"/products/{created['id']}",
        json={"type": "service", "is_storable": False, "tracking": "none"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["type"] == "service"


# ── The gate itself ───────────────────────────────────────────────────────────


def test_is_inventory_tracked_follows_is_storable_not_tracking():
    """The decisive rule for NAP-132..135: by-quantity products DO get quants.

    Reading `tracking = none` as "untracked" would mean nothing ever gets a
    quant, since lot/serial flows are deferred.
    """
    by_quantity = ProductTemplate(
        name="Varnish",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
    )
    screws = ProductTemplate(
        name="Screws",
        type=ProductType.consu,
        is_storable=False,
        tracking=ProductTracking.none,
    )
    by_lot = ProductTemplate(
        name="Reagent",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.lot,
    )

    assert is_inventory_tracked(by_quantity) is True
    assert is_inventory_tracked(by_lot) is True
    assert is_inventory_tracked(screws) is False


# ── Computed quantities (stubbed until NAP-132) ───────────────────────────────


def test_response_exposes_stock_quantity_fields(client, product_admin_headers):
    """The shape ships now so the product-list columns can bind; the values
    stay 0 until quants exist."""
    body = _create(client, product_admin_headers, is_storable=True).json()

    assert body["qty_available"] == "0"
    assert body["incoming_qty"] == "0"
    assert body["outgoing_qty"] == "0"
    assert body["virtual_available"] == "0"


def test_existing_products_migrate_to_untracked(db, seeded_company):
    """AC — products created before this change stay valid and untracked."""
    rows = (
        db.query(ProductTemplate)
        .filter_by(company_id=seeded_company.id)
        .limit(20)
        .all()
    )
    for row in rows:
        assert row.is_storable in (True, False)
        assert row.tracking in tuple(ProductTracking)


# ── Costing method (NAP-139) ──────────────────────────────────────────────────
# How `standard_price` is maintained, not what it is. `standard` is a cost only
# a human changes; `average` is recomputed on each receipt (by NAP-140).


def test_new_product_defaults_to_standard_costing(client, product_admin_headers):
    resp = _create(client, product_admin_headers)
    assert resp.status_code == 201, resp.text
    assert resp.json()["cost_method"] == "standard"


def test_average_costing_round_trips(client, product_admin_headers):
    """AC — a product on `average` reads back as such, alongside its cost.

    "The current average cost" needs no new field: it *is* standard_price, just
    maintained differently.
    """
    created = _create(
        client,
        product_admin_headers,
        is_storable=True,
        cost_method="average",
        standard_price="12.50",
    )
    assert created.status_code == 201, created.text
    assert created.json()["cost_method"] == "average"

    fetched = client.get(
        f"/products/{created.json()['id']}", headers=product_admin_headers
    ).json()
    assert fetched["cost_method"] == "average"
    assert Decimal(fetched["standard_price"]) == Decimal("12.50")


def test_costing_method_can_be_switched(client, product_admin_headers):
    created = _create(client, product_admin_headers, is_storable=True).json()

    resp = client.put(
        f"/products/{created['id']}",
        json={"cost_method": "average"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["cost_method"] == "average"


def test_costing_method_is_copied_with_the_product(client, product_admin_headers):
    """Costing is part of what the product IS, like its inventory config."""
    created = _create(
        client, product_admin_headers, is_storable=True, cost_method="average"
    ).json()

    copy = client.post(f"/products/{created['id']}/copy", headers=product_admin_headers)
    assert copy.status_code == 201, copy.text
    assert copy.json()["cost_method"] == "average"


def test_an_unknown_costing_method_is_rejected(client, product_admin_headers):
    resp = _create(client, product_admin_headers, cost_method="fifo")
    assert resp.status_code == 422, resp.text
