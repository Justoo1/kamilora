"""NAP-158 — reordering rules, flag-only, per location.

A minimum stock level per product per location. Below it, the product is
flagged. Nothing is created — there is no purchasing module for a rule to raise
an order into.

Three things this suite is really pinning:

* **On-hand rolls up the location tree.** A rule on `WH/Stock` counts what sits
  on `WH/Stock/Shelf 1`. Stock lives on the leaves, so a rule on a parent that
  ignored its children would read zero forever and flag permanently — the single
  most likely way to get this feature wrong.
* **Nothing is cached.** The flag answers "is it below *now*", so moving stock
  changes the answer with no write to the rule.
* **A product with none at all still appears**, flagged. Omitting it would hide
  exactly the case the screen exists for.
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


def _make_variant(db, company_id, uom, *, is_storable=True):
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        categ_id=category.id,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id,
        product_tmpl_id=template.id,
        active=True,
        standard_price=Decimal("0"),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def untracked(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom, is_storable=False)


def _loc(db, company_id, name):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=name)
        .first()
    )


def _child_of(db, company_id, parent, label="Bay"):
    """A fresh location under `parent`.

    Per-test, because this module's tenant is shared and never rolled back — a
    seeded shelf would carry a neighbouring test's stock into these totals.
    """
    row = StockLocation(
        company_id=company_id,
        name=f"{label} {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=parent.id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def area(db, seeded_company, seeded_inventory):
    """A parent location, empty itself."""
    return _child_of(
        db, seeded_company.id, _loc(db, seeded_company.id, "WH/Stock"), "Area"
    )


@pytest.fixture
def shelf(db, seeded_company, area):
    """A shelf beneath it — where stock actually sits."""
    return _child_of(db, seeded_company.id, area, "Shelf")


# ── Helpers ───────────────────────────────────────────────────────────────────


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


def _create(client, headers, product_id, location_id, min_qty, max_qty=None):
    body = {
        "product_id": str(product_id),
        "location_id": str(location_id),
        "min_qty": str(min_qty),
    }
    if max_qty is not None:
        body["max_qty"] = str(max_qty)
    return client.post("/inventory/reorder-rules", json=body, headers=headers)


def _rules(client, headers, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    resp = client.get(
        f"/inventory/reorder-rules{'?' + query if query else ''}", headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def _find(rows, rule_id):
    return next(r for r in rows if r["id"] == rule_id)


# ── Setting a rule ────────────────────────────────────────────────────────────


def test_a_rule_reports_current_stock_against_its_minimum(
    client, db, widget, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 3)

    resp = _create(client, inventory_admin_headers, widget.id, shelf.id, 10)
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert Decimal(body["on_hand"]) == Decimal("3")
    assert Decimal(body["min_qty"]) == Decimal("10")
    assert body["below_minimum"] is True
    assert Decimal(body["suggested_order_qty"]) == Decimal("7")


def test_a_rule_that_is_met_is_not_flagged(
    client, db, widget, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 20)
    body = _create(client, inventory_admin_headers, widget.id, shelf.id, 10).json()

    assert body["below_minimum"] is False
    assert Decimal(body["suggested_order_qty"]) == Decimal("0")


def test_a_product_with_none_at_all_still_appears_and_flags(
    client, db, widget, shelf, inventory_admin_headers
):
    """Omitting it would hide the case the screen exists for."""
    body = _create(client, inventory_admin_headers, widget.id, shelf.id, 5).json()

    assert Decimal(body["on_hand"]) == Decimal("0")
    assert body["below_minimum"] is True
    assert Decimal(body["suggested_order_qty"]) == Decimal("5")


def test_max_qty_tops_back_up_rather_than_just_clearing_the_shortfall(
    client, db, widget, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 2)
    body = _create(
        client, inventory_admin_headers, widget.id, shelf.id, 5, max_qty=30
    ).json()

    assert body["below_minimum"] is True
    assert Decimal(body["suggested_order_qty"]) == Decimal("28")


# ── The roll-up ───────────────────────────────────────────────────────────────


def test_a_rule_on_a_parent_counts_stock_on_its_shelves(
    client, db, widget, area, shelf, inventory_admin_headers
):
    """The one most likely to be got wrong.

    Nothing sits on `area` itself; it is all on `shelf` beneath it. A rule that
    read only its own node would report zero and flag forever.
    """
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 12)

    body = _create(client, inventory_admin_headers, widget.id, area.id, 10).json()
    assert Decimal(body["on_hand"]) == Decimal("12")
    assert body["below_minimum"] is False


def test_a_rule_on_a_shelf_does_not_count_a_sibling(
    client, db, widget, area, shelf, seeded_company, inventory_admin_headers
):
    """The roll-up goes down, never sideways or up."""
    sibling = _child_of(db, seeded_company.id, area, "Shelf")
    _stock_in(client, inventory_admin_headers, widget.id, sibling.id, 50)

    body = _create(client, inventory_admin_headers, widget.id, shelf.id, 10).json()
    assert Decimal(body["on_hand"]) == Decimal("0")
    assert body["below_minimum"] is True


def test_the_roll_up_reaches_grandchildren(
    client, db, widget, area, shelf, seeded_company, inventory_admin_headers
):
    bin_ = _child_of(db, seeded_company.id, shelf, "Bin")
    _stock_in(client, inventory_admin_headers, widget.id, bin_.id, 4)

    body = _create(client, inventory_admin_headers, widget.id, area.id, 3).json()
    assert Decimal(body["on_hand"]) == Decimal("4")
    assert body["below_minimum"] is False


def test_a_rule_counts_only_its_own_product(
    client, db, uom, seeded_company, widget, shelf, inventory_admin_headers
):
    """A rule reads its product's stock, not the shelf's total.

    Regression: the on-hand roll-up first grouped by location alone, so a rule
    for something the shelf held none of reported a neighbouring product's
    stock and never flagged. It looked right — the number was real, just for
    the wrong product.
    """
    neighbour = _make_variant(db, seeded_company.id, uom)
    _stock_in(client, inventory_admin_headers, neighbour.id, shelf.id, 99)

    body = _create(client, inventory_admin_headers, widget.id, shelf.id, 5).json()
    assert Decimal(body["on_hand"]) == Decimal("0"), "99 belongs to the neighbour"
    assert body["below_minimum"] is True


# ── Nothing is cached ─────────────────────────────────────────────────────────


def test_the_flag_follows_stock_without_touching_the_rule(
    client, db, widget, shelf, inventory_admin_headers
):
    """ "Checked when the page opens" — the answer is computed, never stored."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 20)
    rule_id = _create(client, inventory_admin_headers, widget.id, shelf.id, 10).json()[
        "id"
    ]
    assert (
        _find(_rules(client, inventory_admin_headers), rule_id)["below_minimum"]
        is False
    )

    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 2)

    row = _find(_rules(client, inventory_admin_headers), rule_id)
    assert row["below_minimum"] is True
    assert Decimal(row["on_hand"]) == Decimal("2")


def test_below_only_returns_just_the_flagged_rules(
    client, db, uom, seeded_company, shelf, inventory_admin_headers
):
    short = _make_variant(db, seeded_company.id, uom)
    stocked = _make_variant(db, seeded_company.id, uom)
    _stock_in(client, inventory_admin_headers, stocked.id, shelf.id, 99)

    short_id = _create(client, inventory_admin_headers, short.id, shelf.id, 5).json()[
        "id"
    ]
    ok_id = _create(client, inventory_admin_headers, stocked.id, shelf.id, 5).json()[
        "id"
    ]

    flagged = _rules(
        client, inventory_admin_headers, below_only="true", location_id=shelf.id
    )
    ids = [r["id"] for r in flagged]
    assert short_id in ids
    assert ok_id not in ids


def test_the_shortest_come_first(
    client, db, uom, seeded_company, shelf, inventory_admin_headers
):
    short = _make_variant(db, seeded_company.id, uom)
    stocked = _make_variant(db, seeded_company.id, uom)
    _stock_in(client, inventory_admin_headers, stocked.id, shelf.id, 99)
    _create(client, inventory_admin_headers, stocked.id, shelf.id, 5)
    _create(client, inventory_admin_headers, short.id, shelf.id, 5)

    rows = _rules(client, inventory_admin_headers, location_id=shelf.id)
    assert rows[0]["below_minimum"] is True


# ── Guards ────────────────────────────────────────────────────────────────────


def test_one_rule_per_product_per_location(
    client, db, widget, shelf, inventory_admin_headers
):
    assert (
        _create(client, inventory_admin_headers, widget.id, shelf.id, 5).status_code
        == 201
    )
    resp = _create(client, inventory_admin_headers, widget.id, shelf.id, 9)
    assert resp.status_code == 409, resp.text
    assert "already has a reordering rule" in resp.json()["message"]


def test_the_same_product_can_have_a_rule_at_another_location(
    client, db, widget, area, shelf, seeded_company, inventory_admin_headers
):
    other = _child_of(db, seeded_company.id, area, "Shelf")
    assert (
        _create(client, inventory_admin_headers, widget.id, shelf.id, 5).status_code
        == 201
    )
    assert (
        _create(client, inventory_admin_headers, widget.id, other.id, 5).status_code
        == 201
    )


def test_an_untracked_product_cannot_have_a_rule(
    client, db, untracked, shelf, inventory_admin_headers
):
    resp = _create(client, inventory_admin_headers, untracked.id, shelf.id, 5)
    assert resp.status_code == 422, resp.text
    assert "Track Inventory" in resp.json()["message"]


def test_a_non_internal_location_is_refused(
    client, db, widget, seeded_company, inventory_admin_headers
):
    view = _loc(db, seeded_company.id, "WH")
    resp = _create(client, inventory_admin_headers, widget.id, view.id, 5)
    assert resp.status_code == 422, resp.text
    assert "nothing is stored there" in resp.json()["message"]


def test_a_maximum_below_the_minimum_is_refused(
    client, db, widget, shelf, inventory_admin_headers
):
    """Topping up to it would leave the product short again immediately."""
    resp = _create(client, inventory_admin_headers, widget.id, shelf.id, 10, max_qty=4)
    assert resp.status_code == 422, resp.text
    assert "below the minimum" in resp.json()["message"]


def test_a_negative_minimum_is_refused(
    client, db, widget, shelf, inventory_admin_headers
):
    resp = _create(client, inventory_admin_headers, widget.id, shelf.id, -1)
    assert resp.status_code == 422, resp.text


# ── Editing ───────────────────────────────────────────────────────────────────


def test_raising_the_minimum_flags_stock_that_was_fine(
    client, db, widget, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 8)
    rule_id = _create(client, inventory_admin_headers, widget.id, shelf.id, 5).json()[
        "id"
    ]

    resp = client.patch(
        f"/inventory/reorder-rules/{rule_id}",
        json={"min_qty": "12"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["below_minimum"] is True


def test_the_maximum_can_be_cleared(client, db, widget, shelf, inventory_admin_headers):
    """An explicit null clears it — distinct from not sending the field."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 1)
    rule_id = _create(
        client, inventory_admin_headers, widget.id, shelf.id, 5, max_qty=20
    ).json()["id"]

    resp = client.patch(
        f"/inventory/reorder-rules/{rule_id}",
        json={"max_qty": None},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["max_qty"] is None
    # Back to just clearing the shortfall.
    assert Decimal(resp.json()["suggested_order_qty"]) == Decimal("4")


def test_a_rule_can_be_deleted(client, db, widget, shelf, inventory_admin_headers):
    rule_id = _create(client, inventory_admin_headers, widget.id, shelf.id, 5).json()[
        "id"
    ]
    assert (
        client.delete(
            f"/inventory/reorder-rules/{rule_id}", headers=inventory_admin_headers
        ).status_code
        == 204
    )
    assert (
        client.get(
            f"/inventory/reorder-rules/{rule_id}", headers=inventory_admin_headers
        ).status_code
        == 404
    )


# ── Permissions & tenancy ─────────────────────────────────────────────────────


def test_setting_a_minimum_needs_configure(
    client, db, widget, shelf, inventory_admin_headers, inventory_user_headers
):
    """An operator receives and ships; reshaping how the warehouse is run is
    Manager and up, the same tier as locations and valuation."""
    assert (
        _create(client, inventory_user_headers, widget.id, shelf.id, 5).status_code
        == 403
    )
    assert (
        _create(client, inventory_admin_headers, widget.id, shelf.id, 5).status_code
        == 201
    )


def test_an_operator_can_still_see_what_has_run_low(
    client, db, widget, shelf, inventory_admin_headers, inventory_user_headers
):
    """Reads need only `read` — the module-wide rule. Someone who cannot set a
    minimum still has to know what to go and pick."""
    _create(client, inventory_admin_headers, widget.id, shelf.id, 5)
    resp = client.get("/inventory/reorder-rules", headers=inventory_user_headers)
    assert resp.status_code == 200, resp.text


def test_another_tenant_sees_nothing(
    client, db, widget, shelf, inventory_admin_headers, other_tenant_headers
):
    rule_id = _create(client, inventory_admin_headers, widget.id, shelf.id, 5).json()[
        "id"
    ]

    assert (
        client.get(
            f"/inventory/reorder-rules/{rule_id}", headers=other_tenant_headers
        ).status_code
        == 404
    )
    listed = client.get("/inventory/reorder-rules", headers=other_tenant_headers)
    assert all(r["id"] != rule_id for r in listed.json()["items"])


def test_another_tenants_product_cannot_be_ruled(
    client, db, widget, shelf, other_tenant_headers
):
    resp = _create(client, other_tenant_headers, widget.id, shelf.id, 5)
    assert resp.status_code == 404, resp.text
