"""Deliveries — outgoing pickings (NAP-135 / S6).

The mirror of receipts: same document, same moves, same backorder machinery,
opposite direction. What's worth testing here is precisely what differs — stock
leaves from OUR source rather than landing at our destination, and you can't
ship what isn't on the shelf.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    PickingState,
    StockLocation,
    StockPicking,
)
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
from tests.api.v1.inventory.conftest import with_counterparty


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


def _variant(db, company_id, uom, *, name, is_storable=True):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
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


def _loc(db, company_id, path):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=path)
        .first()
    )


@pytest.fixture
def stock_loc(db, seeded_company, seeded_inventory):
    return _loc(db, seeded_company.id, "WH/Stock")


@pytest.fixture
def shelf1(spare_shelf):
    # The seed makes no shelves; this test brings its own.
    return spare_shelf


@pytest.fixture
def varnish(db, seeded_company, uom, seeded_inventory, stock_loc):
    """A tracked product with 10 on hand at WH/Stock."""
    variant = _variant(
        db, seeded_company.id, uom, name=f"Varnish {uuid.uuid4().hex[:4]}"
    )
    update_available_quantity(db, variant, stock_loc, 10)
    db.commit()
    return variant


@pytest.fixture
def screws(db, seeded_company, uom, seeded_inventory):
    return _variant(
        db,
        seeded_company.id,
        uom,
        name=f"Screws {uuid.uuid4().hex[:4]}",
        is_storable=False,
    )


def _create_delivery(client, headers, product_id, qty, **extra):
    payload = {
        "origin": "SO-TEST",
        "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
        **extra,
    }
    resp = client.post(
        "/inventory/deliveries", json=with_counterparty(payload), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _validate(client, headers, picking_id, **body):
    return client.post(
        f"/inventory/deliveries/{picking_id}/validate", json=body, headers=headers
    )


def _set_line(client, headers, picking, **changes):
    line = picking["moves"][0]["move_lines"][0]
    resp = client.patch(
        f"/inventory/deliveries/{picking['id']}/lines/{line['id']}",
        json=changes,
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ── Creating ──────────────────────────────────────────────────────────────────


def test_delivery_gets_its_own_reference_series(
    client, inventory_admin_headers, varnish
):
    """Deliveries number separately from receipts — WH/OUT, not WH/IN."""
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    assert delivery["name"].startswith("WH/OUT/")
    assert delivery["picking_type_code"] == "outgoing"
    assert delivery["state"] == "draft"


def test_delivery_runs_stock_to_customers(
    client, inventory_admin_headers, varnish, stock_loc
):
    """The endpoints are the receipt's, reversed."""
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    assert delivery["location_id"] == str(stock_loc.id)
    assert delivery["location_name"] == "WH/Stock"
    assert delivery["moves"][0]["move_lines"][0]["location_dest_name"] == "Customers"


def test_move_line_is_prefilled_with_the_demand(
    client, inventory_admin_headers, varnish
):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    move = delivery["moves"][0]
    assert Decimal(move["product_uom_qty"]) == Decimal("5")
    assert Decimal(move["quantity_done"]) == Decimal("5")


# ── Validate: the happy path ──────────────────────────────────────────────────


def test_validate_takes_stock_off_the_shelf(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """AC — 10 on hand, deliver 5, on-hand drops to 5."""
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)

    resp = _validate(client, inventory_admin_headers, delivery["id"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "done"
    assert body["picking"]["state"] == "done"
    assert body["picking"]["date_done"] is not None

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("5")


def test_delivering_everything_prunes_the_quant(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """Edge case — shipping exactly what's there empties the row."""
    from api.v1.inventory.models import StockQuant

    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 10)
    _validate(client, inventory_admin_headers, delivery["id"])

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("0")
    assert (
        db.query(StockQuant)
        .filter_by(product_id=varnish.id, location_id=stock_loc.id)
        .first()
        is None
    )


def test_delivery_picks_from_the_chosen_shelf(
    client, db, inventory_admin_headers, varnish, stock_loc, shelf1
):
    """The editable location on a delivery is the SOURCE — which shelf it comes
    off — not the destination."""
    update_available_quantity(db, varnish, shelf1, 4)
    db.commit()

    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 3)
    _set_line(client, inventory_admin_headers, delivery, location_id=str(shelf1.id))
    _validate(client, inventory_admin_headers, delivery["id"])

    db.expire_all()
    assert get_available_quantity(db, varnish, shelf1) == Decimal("1")
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("10")


def test_untracked_product_ships_without_a_quant_change(
    client, db, inventory_admin_headers, screws, stock_loc
):
    """AC — a delivery of screws completes but changes no on-hand."""
    delivery = _create_delivery(client, inventory_admin_headers, screws.id, 50)

    resp = _validate(client, inventory_admin_headers, delivery["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["picking"]["state"] == "done"

    db.expire_all()
    assert get_available_quantity(db, screws, stock_loc) == Decimal("0")


# ── Validate: backorders ──────────────────────────────────────────────────────


def test_short_delivery_asks_before_shipping(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, delivery, qty_done="4")

    resp = _validate(client, inventory_admin_headers, delivery["id"])
    assert resp.json()["status"] == "backorder_required"

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("10")


def test_short_delivery_with_backorder(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """AC — 5 ordered, 4 shipped, Create Backorder → new draft for 1."""
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, delivery, qty_done="4")

    body = _validate(
        client, inventory_admin_headers, delivery["id"], create_backorder=True
    ).json()

    assert body["status"] == "done"
    assert body["backorder"]["backorder_id"] == delivery["id"]
    assert body["backorder"]["picking_type_code"] == "outgoing"

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("6")

    backorder = db.query(StockPicking).filter_by(id=body["backorder"]["id"]).first()
    assert backorder.moves[0].product_uom_qty == Decimal("1")


def test_short_delivery_without_backorder(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, delivery, qty_done="4")

    body = _validate(
        client, inventory_admin_headers, delivery["id"], create_backorder=False
    ).json()

    assert body["backorder"] is None
    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("6")


def test_demand_beyond_on_hand_ships_what_there_is(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """Edge case — ordered 15, only 10 on the shelf. Ship the 10, backorder 5.

    Demand exceeding stock is ordinary business; it's *shipping* more than you
    have that's impossible.
    """
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 15)
    _set_line(client, inventory_admin_headers, delivery, qty_done="10")

    body = _validate(
        client, inventory_admin_headers, delivery["id"], create_backorder=True
    ).json()

    assert body["status"] == "done"
    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("0")

    backorder = db.query(StockPicking).filter_by(id=body["backorder"]["id"]).first()
    assert backorder.moves[0].product_uom_qty == Decimal("5")


# ── Guards ────────────────────────────────────────────────────────────────────


def test_shipping_more_than_on_hand_is_blocked(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """We guard rather than letting on-hand go negative, and the message points
    at the fix — adjust the count first."""
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 20)
    _set_line(client, inventory_admin_headers, delivery, qty_done="20")

    resp = _validate(client, inventory_admin_headers, delivery["id"])
    assert resp.status_code == 422, resp.text
    assert "on hand" in resp.json()["message"].lower()

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("10")


def test_overdraw_across_two_lines_on_one_shelf_is_caught(
    client, db, inventory_admin_headers, uom, seeded_company, stock_loc
):
    """Two lines can each look fine yet overdraw the same shelf together, so the
    guard tallies the whole picking before comparing."""
    variant = _variant(db, seeded_company.id, uom, name=f"Paint {uuid.uuid4().hex[:4]}")
    update_available_quantity(db, variant, stock_loc, 10)
    db.commit()

    delivery = _create_delivery(client, inventory_admin_headers, variant.id, 6)
    client.post(
        f"/inventory/deliveries/{delivery['id']}/moves",
        json={"product_id": str(variant.id), "product_uom_qty": "6"},
        headers=inventory_admin_headers,
    )

    resp = _validate(client, inventory_admin_headers, delivery["id"])
    assert resp.status_code == 422, resp.text

    db.expire_all()
    assert get_available_quantity(db, variant, stock_loc) == Decimal("10")


def test_validating_twice_is_rejected(client, inventory_admin_headers, varnish):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    _validate(client, inventory_admin_headers, delivery["id"])

    again = _validate(client, inventory_admin_headers, delivery["id"])
    assert again.status_code == 409, again.text


def test_nothing_shipped_is_blocked(client, inventory_admin_headers, varnish):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, delivery, qty_done="0")

    resp = _validate(client, inventory_admin_headers, delivery["id"])
    assert resp.status_code == 422, resp.text
    assert "Nothing has been delivered yet" in resp.json()["message"]


@pytest.mark.parametrize(
    ("return_of_id", "study_id", "room_id", "words"),
    [
        (None, None, None, ("deliver", "delivered")),
        (None, uuid.uuid4(), None, ("issue", "issued")),
        (None, None, uuid.uuid4(), ("issue", "issued")),
        (uuid.uuid4(), None, None, ("send back", "sent back")),
    ],
)
def test_a_delivery_is_worded_by_where_its_goods_go(
    return_of_id, study_id, room_id, words
):
    """A study or a room uses the stock up, a return goes back to whoever sent
    it, and only the rest is delivered — the same words the screen uses."""
    from types import SimpleNamespace

    from api.v1.inventory.pickings import _outgoing_words

    picking = SimpleNamespace(
        return_of_id=return_of_id,
        moves=[
            SimpleNamespace(
                study_id=study_id, room_id=room_id, location=None, location_dest=None
            )
        ],
    )
    assert _outgoing_words(picking) == words


def test_a_line_sent_to_consumption_for_nobody_is_issued_too():
    """An item request with no study is issued to the Consumption location
    naming nobody (supply_ordering/stock_link.py); it is still used up."""
    from types import SimpleNamespace

    from api.v1.inventory.models import LocationUsage
    from api.v1.inventory.pickings import _outgoing_words

    consumption = SimpleNamespace(usage=LocationUsage.consumption)
    picking = SimpleNamespace(
        return_of_id=None,
        moves=[
            SimpleNamespace(
                study_id=None, room_id=None, location=None, location_dest=consumption
            )
        ],
    )
    assert _outgoing_words(picking) == ("issue", "issued")


def test_virtual_source_is_rejected(
    client, db, inventory_admin_headers, varnish, seeded_inventory
):
    """Stock can't be picked from a customer endpoint."""
    customers = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.customer,
        )
        .first()
    )
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    line = delivery["moves"][0]["move_lines"][0]

    resp = client.patch(
        f"/inventory/deliveries/{delivery['id']}/lines/{line['id']}",
        json={"location_id": str(customers.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code in (404, 422), resp.text


# ── The two boards stay separate ──────────────────────────────────────────────


def test_deliveries_board_excludes_receipts(client, inventory_admin_headers, varnish):
    from api.v1.inventory.models import PickingTypeCode  # noqa: F401

    _create_delivery(client, inventory_admin_headers, varnish.id, 1)
    client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(varnish.id), "product_uom_qty": "1"}]}
        ),
        headers=inventory_admin_headers,
    )

    resp = client.get("/inventory/deliveries?size=100", headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text
    codes = {r["picking_type_code"] for r in resp.json()["items"]}
    assert codes == {"outgoing"}


def test_a_receipt_id_is_not_found_on_the_deliveries_endpoint(
    client, inventory_admin_headers, varnish
):
    """Pinning each endpoint to its direction stops one board quietly editing
    the other's documents."""
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(varnish.id), "product_uom_qty": "1"}]}
        ),
        headers=inventory_admin_headers,
    ).json()

    resp = client.get(
        f"/inventory/deliveries/{receipt['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 404, resp.text


def test_cross_tenant_delivery_is_404(
    client, inventory_admin_headers, other_tenant_headers, varnish
):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 5)
    resp = client.get(
        f"/inventory/deliveries/{delivery['id']}", headers=other_tenant_headers
    )
    assert resp.status_code == 404, resp.text


def test_operator_tier_can_ship(client, inventory_user_headers, varnish):
    delivery = _create_delivery(client, inventory_user_headers, varnish.id, 2)
    resp = _validate(client, inventory_user_headers, delivery["id"])
    assert resp.status_code == 200, resp.text


# ── Forecast integration ──────────────────────────────────────────────────────


def test_open_delivery_shows_as_outgoing_on_the_product(
    client, db, inventory_admin_headers, varnish
):
    """A draft delivery is stock already spoken for: forecast drops, on-hand
    doesn't."""
    from api.v1.products.services import stock_quantities

    _create_delivery(client, inventory_admin_headers, varnish.id, 4)

    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=varnish.product_tmpl_id).first()
    qty = stock_quantities(db, template)

    assert qty["qty_available"] == Decimal("10")
    assert qty["outgoing_qty"] == Decimal("4")
    assert qty["virtual_available"] == Decimal("6")


def test_outgoing_clears_once_the_delivery_is_validated(
    client, db, inventory_admin_headers, varnish
):
    from api.v1.products.services import stock_quantities

    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 4)
    _validate(client, inventory_admin_headers, delivery["id"])

    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=varnish.product_tmpl_id).first()
    qty = stock_quantities(db, template)

    assert qty["qty_available"] == Decimal("6")
    assert qty["outgoing_qty"] == Decimal("0")
    assert qty["virtual_available"] == Decimal("6")


def test_states_stay_derived_from_moves(client, inventory_admin_headers, varnish):
    delivery = _create_delivery(client, inventory_admin_headers, varnish.id, 3)
    body = _validate(client, inventory_admin_headers, delivery["id"]).json()

    assert body["picking"]["state"] == PickingState.done.value
    assert all(m["state"] == "done" for m in body["picking"]["moves"])
