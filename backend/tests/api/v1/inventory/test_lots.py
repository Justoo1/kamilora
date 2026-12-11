"""NAP-186 — lots, serials and expiry.

The columns were reserved from the start; this is what fills them in. So the
first thing worth pinning is that **nothing changed for by-quantity products** —
a tenant that never uses lots must not notice this shipped.

After that, four properties:

* **The rules are enforced at Validate, not as lines are typed.** A product's
  tracking can change and a quantity can be edited after its lot was set, so
  the gate has to be the thing that moves stock.
* **On-hand is keyed by lot.** Two batches of one product on one shelf are two
  rows, and the existing on-hand guard already refuses to ship a batch that is
  not there — it was written against `(product, location, lot)` from the start.
* **A serial is one item.** It cannot arrive twice and its line is always 1.
* **Traceability answers forwards.** "Which customers got batch 4471?"
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    StockLocation,
    StockLot,
    StockQuant,
)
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
from tests.api.v1.inventory.conftest import with_counterparty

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


def _make_variant(db, company_id, uom, *, tracking=ProductTracking.none):
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=tracking,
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
def plain(db, seeded_company, uom, seeded_inventory):
    """By quantity — the "nothing changed" control."""
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def batched(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom, tracking=ProductTracking.lot)


@pytest.fixture
def serialised(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom, tracking=ProductTracking.serial)


def _loc(db, company_id, name):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=name)
        .first()
    )


@pytest.fixture
def shelf(db, seeded_company, seeded_inventory):
    """A per-test shelf: the tenant is shared and never rolled back."""
    row = StockLocation(
        company_id=seeded_company.id,
        name=f"Bay {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=_loc(db, seeded_company.id, "WH/Stock").id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def vendor(db, seeded_company):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=seeded_company.id,
        name=f"V {uuid.uuid4().hex[:6]}",
        is_vendor=True,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


# ── Helpers ───────────────────────────────────────────────────────────────────


def _move(product_id, qty, **over):
    body = {"product_id": str(product_id), "product_uom_qty": str(qty)}
    body.update(over)
    return body


def _receipt(client, headers, moves, **over):
    body = {"moves": moves, **over}
    resp = client.post(
        "/inventory/receipts", json=with_counterparty(body), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _delivery(client, headers, moves, **over):
    body = {"moves": moves, **over}
    resp = client.post(
        "/inventory/deliveries", json=with_counterparty(body), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _validate(client, headers, kind, picking_id, **body):
    return client.post(
        f"/inventory/{kind}/{picking_id}/validate", json=body, headers=headers
    )


def _add_line(client, headers, kind, picking_id, move_id, **body):
    return client.post(
        f"/inventory/{kind}/{picking_id}/moves/{move_id}/lines",
        json=body,
        headers=headers,
    )


def _patch_line(client, headers, kind, picking_id, line_id, **body):
    return client.patch(
        f"/inventory/{kind}/{picking_id}/lines/{line_id}", json=body, headers=headers
    )


def _quants(db, product_id):
    db.expire_all()
    return db.query(StockQuant).filter_by(product_id=product_id).all()


def _lot(db, company_id, name, product_id):
    """Scoped by product on purpose.

    Batch names are unique per product, not per tenant, and this file
    deliberately proves that. Looking one up by name alone finds a neighbouring
    test's identically-named batch for a different product — which the service
    then correctly refuses.
    """
    return (
        db.query(StockLot)
        .filter_by(company_id=company_id, name=name, product_id=product_id)
        .first()
    )


# ── Nothing changed for by-quantity products ──────────────────────────────────


def test_a_by_quantity_receipt_is_untouched(
    client, db, plain, shelf, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(plain.id, 10)],
        location_dest_id=str(shelf.id),
    )
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", picking["id"]
        ).status_code
        == 200
    )

    quants = _quants(db, plain.id)
    assert len(quants) == 1
    assert quants[0].quantity == Decimal("10")
    assert quants[0].lot_id is None


def test_a_lot_cannot_be_put_on_an_untracked_product(
    client, db, plain, shelf, inventory_admin_headers
):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [_move(plain.id, 5, lot_name="A-100")],
                "location_dest_id": str(shelf.id),
            }
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "not tracked by batch or serial" in resp.json()["message"]


# ── Receiving a batch ─────────────────────────────────────────────────────────


def test_receiving_names_the_batch_and_creates_it(
    client, db, batched, shelf, seeded_company, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 30, lot_name="A-100")],
        location_dest_id=str(shelf.id),
    )
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", picking["id"]
        ).status_code
        == 200
    )

    lot = _lot(db, seeded_company.id, "A-100", batched.id)
    assert lot is not None and lot.product_id == batched.id

    quants = _quants(db, batched.id)
    assert len(quants) == 1
    assert quants[0].lot_id == lot.id
    assert quants[0].quantity == Decimal("30")


def test_a_batch_tracked_product_cannot_be_received_without_one(
    client, db, batched, shelf, inventory_admin_headers
):
    """Enforced at Validate, so it cannot be dodged by editing afterwards."""
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 30)],
        location_dest_id=str(shelf.id),
    )
    resp = _validate(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 422, resp.text
    assert "batch number" in resp.json()["message"]
    assert _quants(db, batched.id) == []


def test_one_hundred_arriving_as_three_batches(
    client, db, batched, shelf, seeded_company, inventory_admin_headers
):
    """The shape the one-line-per-move design was reserved for."""
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 100, lot_name="A-100")],
        location_dest_id=str(shelf.id),
    )
    move_id = picking["moves"][0]["id"]
    line_id = picking["moves"][0]["move_lines"][0]["id"]

    # First line becomes 50, then two more batches.
    _patch_line(
        client,
        inventory_admin_headers,
        "receipts",
        picking["id"],
        line_id,
        qty_done="50",
    )
    assert (
        _add_line(
            client,
            inventory_admin_headers,
            "receipts",
            picking["id"],
            move_id,
            qty_done="30",
            lot_name="B-200",
        ).status_code
        == 201
    )
    assert (
        _add_line(
            client,
            inventory_admin_headers,
            "receipts",
            picking["id"],
            move_id,
            qty_done="20",
            lot_name="C-300",
        ).status_code
        == 201
    )

    assert (
        _validate(
            client, inventory_admin_headers, "receipts", picking["id"]
        ).status_code
        == 200
    )

    quants = {
        q.lot.name: q.quantity for q in _quants(db, batched.id) if q.lot is not None
    }
    assert quants == {
        "A-100": Decimal("50"),
        "B-200": Decimal("30"),
        "C-300": Decimal("20"),
    }


def _split(client, headers, picking, qty, name, expires=None):
    move = picking["moves"][0]
    body = {
        "qty_done": str(qty),
        "lot_name": name,
        "split_from_line_id": move["move_lines"][0]["id"],
    }
    if expires is not None:
        body["lot_expiration_date"] = expires.isoformat()
    return _add_line(client, headers, "receipts", picking["id"], move["id"], **body)


def test_a_second_batch_comes_out_of_the_prefilled_line(
    client, db, batched, shelf, inventory_admin_headers
):
    """20 arrived as 12 of A and 8 of B. The line starts at 20, so the 8 has to
    come off it — otherwise the receipt books 28."""
    expires = date.today() + timedelta(days=365)
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 20, lot_name="SPL-A")],
        location_dest_id=str(shelf.id),
    )

    resp = _split(client, inventory_admin_headers, picking, 8, "SPL-B", expires)
    assert resp.status_code == 201, resp.text
    lines = {ln["lot_name"]: ln for ln in resp.json()["moves"][0]["move_lines"]}
    assert Decimal(lines["SPL-A"]["qty_done"]) == Decimal("12")
    assert Decimal(lines["SPL-B"]["qty_done"]) == Decimal("8")
    assert lines["SPL-B"]["lot_expiration_date"] == expires.isoformat()

    assert (
        _validate(
            client, inventory_admin_headers, "receipts", picking["id"]
        ).status_code
        == 200
    )
    held = {
        q.lot.name: q.quantity for q in _quants(db, batched.id) if q.lot is not None
    }
    assert held == {"SPL-A": Decimal("12"), "SPL-B": Decimal("8")}


def test_a_split_on_a_short_delivery_keeps_the_typed_figure(
    client, db, batched, shelf, inventory_admin_headers
):
    """Only 15 of 20 turned up: 10 of A, typed first, then 5 of B. The 10 was
    the operator's own figure and nothing needs to come off it."""
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 20, lot_name="SHT-A")],
        location_dest_id=str(shelf.id),
    )
    line_id = picking["moves"][0]["move_lines"][0]["id"]
    picking = _patch_line(
        client,
        inventory_admin_headers,
        "receipts",
        picking["id"],
        line_id,
        qty_done="10",
    ).json()

    resp = _split(client, inventory_admin_headers, picking, 5, "SHT-B")
    assert resp.status_code == 201, resp.text
    done = {
        ln["lot_name"]: Decimal(ln["qty_done"])
        for ln in resp.json()["moves"][0]["move_lines"]
    }
    assert done == {"SHT-A": Decimal("10"), "SHT-B": Decimal("5")}


def test_a_split_cannot_empty_the_line_it_comes_from(
    client, db, batched, shelf, inventory_admin_headers
):
    """Splitting all 20 off leaves a line of nothing — more likely a mistyped
    figure than a real receipt, and the batch must not be created by it."""
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 20, lot_name="ALL-A")],
        location_dest_id=str(shelf.id),
    )

    resp = _split(client, inventory_admin_headers, picking, 20, "ALL-B")
    assert resp.status_code == 422, resp.text
    assert "only has 20 to split" in resp.json()["message"]

    db.expire_all()
    assert _lot(db, batched.company_id, "ALL-B", batched.id) is None
    lines = client.get(
        f"/inventory/receipts/{picking['id']}", headers=inventory_admin_headers
    ).json()["moves"][0]["move_lines"]
    assert [Decimal(ln["qty_done"]) for ln in lines] == [Decimal("20")]


def test_the_same_batch_name_reuses_one_lot(
    client, db, batched, shelf, seeded_company, inventory_admin_headers
):
    for _ in range(2):
        picking = _receipt(
            client,
            inventory_admin_headers,
            [_move(batched.id, 5, lot_name="A-100")],
            location_dest_id=str(shelf.id),
        )
        _validate(client, inventory_admin_headers, "receipts", picking["id"])

    lots = (
        db.query(StockLot)
        .filter_by(company_id=seeded_company.id, product_id=batched.id)
        .all()
    )
    assert len(lots) == 1
    # Both receipts landed on one quant, because the key includes the lot.
    quants = _quants(db, batched.id)
    assert len(quants) == 1 and quants[0].quantity == Decimal("10")


def test_two_products_may_share_a_batch_number(
    client, db, uom, seeded_company, shelf, inventory_admin_headers
):
    """Odoo's rule: unique per product, not globally."""
    first = _make_variant(db, seeded_company.id, uom, tracking=ProductTracking.lot)
    second = _make_variant(db, seeded_company.id, uom, tracking=ProductTracking.lot)

    for variant in (first, second):
        picking = _receipt(
            client,
            inventory_admin_headers,
            [_move(variant.id, 5, lot_name="SHARED-1")],
            location_dest_id=str(shelf.id),
        )
        assert (
            _validate(
                client, inventory_admin_headers, "receipts", picking["id"]
            ).status_code
            == 200
        )

    lots = (
        db.query(StockLot)
        .filter_by(company_id=seeded_company.id, name="SHARED-1")
        .all()
    )
    assert len(lots) == 2


# ── Shipping a batch ──────────────────────────────────────────────────────────


def test_delivering_a_batch_takes_it_from_that_batch(
    client, db, batched, shelf, vendor, seeded_company, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 40, lot_name="A-100")],
        location_dest_id=str(shelf.id),
    )
    move_id = picking["moves"][0]["id"]
    _add_line(
        client,
        inventory_admin_headers,
        "receipts",
        picking["id"],
        move_id,
        qty_done="60",
        lot_name="B-200",
    )
    _validate(client, inventory_admin_headers, "receipts", picking["id"])

    lot_b = _lot(db, seeded_company.id, "B-200", batched.id)
    delivery = _delivery(
        client,
        inventory_admin_headers,
        [_move(batched.id, 25, lot_id=str(lot_b.id))],
        location_id=str(shelf.id),
        partner_id=str(vendor.id),
    )
    assert (
        _validate(
            client, inventory_admin_headers, "deliveries", delivery["id"]
        ).status_code
        == 200
    )

    held = {q.lot.name: q.quantity for q in _quants(db, batched.id)}
    assert held == {"A-100": Decimal("40"), "B-200": Decimal("35")}


def test_shipping_a_batch_that_is_not_on_that_shelf_is_refused(
    client, db, batched, shelf, vendor, seeded_company, inventory_admin_headers
):
    """The existing on-hand guard was already keyed by lot — this proves it."""
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 40, lot_name="A-100")],
        location_dest_id=str(shelf.id),
    )
    _validate(client, inventory_admin_headers, "receipts", picking["id"])

    # A batch that exists for the product but has never been on this shelf.
    ghost = StockLot(
        company_id=seeded_company.id, name="GHOST-9", product_id=batched.id
    )
    db.add(ghost)
    db.commit()

    delivery = _delivery(
        client,
        inventory_admin_headers,
        [_move(batched.id, 1, lot_id=str(ghost.id))],
        location_id=str(shelf.id),
        partner_id=str(vendor.id),
    )
    resp = _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert resp.status_code == 422, resp.text
    assert "on hand at" in resp.json()["message"]


# ── Serials ───────────────────────────────────────────────────────────────────


def test_a_serial_line_must_be_exactly_one(
    client, db, serialised, shelf, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 3, lot_name="SN-001")],
        location_dest_id=str(shelf.id),
    )
    line_id = picking["moves"][0]["move_lines"][0]["id"]
    # The pre-filled line is 1 however much was ordered.
    assert Decimal(picking["moves"][0]["move_lines"][0]["qty_done"]) == Decimal("1")

    _patch_line(
        client,
        inventory_admin_headers,
        "receipts",
        picking["id"],
        line_id,
        qty_done="3",
    )
    resp = _validate(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 422, resp.text
    assert "exactly 1" in resp.json()["message"]


def test_three_serials_are_three_lines(
    client, db, serialised, shelf, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 3, lot_name="SN-001")],
        location_dest_id=str(shelf.id),
    )
    move_id = picking["moves"][0]["id"]
    for name in ("SN-002", "SN-003"):
        assert (
            _add_line(
                client,
                inventory_admin_headers,
                "receipts",
                picking["id"],
                move_id,
                qty_done="1",
                lot_name=name,
            ).status_code
            == 201
        )

    assert (
        _validate(
            client, inventory_admin_headers, "receipts", picking["id"]
        ).status_code
        == 200
    )

    held = {q.lot.name: q.quantity for q in _quants(db, serialised.id)}
    assert held == {
        "SN-001": Decimal("1"),
        "SN-002": Decimal("1"),
        "SN-003": Decimal("1"),
    }


def test_a_serial_cannot_arrive_twice(
    client, db, serialised, shelf, inventory_admin_headers
):
    """A serial number identifies one physical item."""
    first = _receipt(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 1, lot_name="SN-777")],
        location_dest_id=str(shelf.id),
    )
    _validate(client, inventory_admin_headers, "receipts", first["id"])

    second = _receipt(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 1, lot_name="SN-777")],
        location_dest_id=str(shelf.id),
    )
    resp = _validate(client, inventory_admin_headers, "receipts", second["id"])
    assert resp.status_code == 422, resp.text
    assert "already on hand" in resp.json()["message"]


def test_a_serial_can_be_received_again_once_it_has_gone(
    client, db, serialised, shelf, vendor, seeded_company, inventory_admin_headers
):
    """A returned item genuinely can come back — the guard is on-hand, not history."""
    first = _receipt(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 1, lot_name="SN-888")],
        location_dest_id=str(shelf.id),
    )
    _validate(client, inventory_admin_headers, "receipts", first["id"])

    lot = _lot(db, seeded_company.id, "SN-888", serialised.id)
    delivery = _delivery(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 1, lot_id=str(lot.id))],
        location_id=str(shelf.id),
        partner_id=str(vendor.id),
    )
    _validate(client, inventory_admin_headers, "deliveries", delivery["id"])

    again = _receipt(
        client,
        inventory_admin_headers,
        [_move(serialised.id, 1, lot_id=str(lot.id))],
        location_dest_id=str(shelf.id),
    )
    assert (
        _validate(client, inventory_admin_headers, "receipts", again["id"]).status_code
        == 200
    )


# ── Expiry: flags, never blocks ───────────────────────────────────────────────


def test_expiry_is_reported_but_does_not_stop_anything(
    client, db, batched, shelf, vendor, seeded_company, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 10, lot_name="OLD-1")],
        location_dest_id=str(shelf.id),
    )
    _validate(client, inventory_admin_headers, "receipts", picking["id"])

    lot = _lot(db, seeded_company.id, "OLD-1", batched.id)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    resp = client.patch(
        f"/inventory/lots/{lot.id}",
        json={"expiration_date": yesterday},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["expired"] is True
    assert resp.json()["days_to_expiry"] == -1

    # Still shippable. Deciding what to do with expired stock is a human call.
    delivery = _delivery(
        client,
        inventory_admin_headers,
        [_move(batched.id, 4, lot_id=str(lot.id))],
        location_id=str(shelf.id),
        partner_id=str(vendor.id),
    )
    assert (
        _validate(
            client, inventory_admin_headers, "deliveries", delivery["id"]
        ).status_code
        == 200
    )


def test_expiring_soon_filters_the_list(
    client, db, batched, seeded_company, inventory_admin_headers
):
    soon = client.post(
        "/inventory/lots",
        json={
            "product_id": str(batched.id),
            "name": "SOON-1",
            "expiration_date": (date.today() + timedelta(days=5)).isoformat(),
        },
        headers=inventory_admin_headers,
    )
    assert soon.status_code == 201, soon.text
    later = client.post(
        "/inventory/lots",
        json={
            "product_id": str(batched.id),
            "name": "LATER-1",
            "expiration_date": (date.today() + timedelta(days=400)).isoformat(),
        },
        headers=inventory_admin_headers,
    )
    assert later.status_code == 201, later.text

    resp = client.get(
        f"/inventory/lots?product_id={batched.id}&expiring_within_days=30",
        headers=inventory_admin_headers,
    )
    names = [row["name"] for row in resp.json()["items"]]
    assert "SOON-1" in names
    assert "LATER-1" not in names


# ── The lot record ────────────────────────────────────────────────────────────


def test_a_lot_cannot_be_made_for_a_by_quantity_product(
    client, db, plain, inventory_admin_headers
):
    resp = client.post(
        "/inventory/lots",
        json={"product_id": str(plain.id), "name": "NOPE-1"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "Track By" in resp.json()["message"]


def test_a_lot_holding_stock_cannot_be_deleted(
    client, db, batched, shelf, seeded_company, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 5, lot_name="KEEP-1")],
        location_dest_id=str(shelf.id),
    )
    _validate(client, inventory_admin_headers, "receipts", picking["id"])

    lot = _lot(db, seeded_company.id, "KEEP-1", batched.id)
    resp = client.delete(f"/inventory/lots/{lot.id}", headers=inventory_admin_headers)
    assert resp.status_code == 409, resp.text
    assert "still holds stock" in resp.json()["message"]


def test_an_unused_lot_can_be_deleted(
    client, db, batched, seeded_company, inventory_admin_headers
):
    created = client.post(
        "/inventory/lots",
        json={"product_id": str(batched.id), "name": "UNUSED-1"},
        headers=inventory_admin_headers,
    )
    assert created.status_code == 201, created.text
    assert (
        client.delete(
            f"/inventory/lots/{created.json()['id']}", headers=inventory_admin_headers
        ).status_code
        == 204
    )


def test_a_lot_reports_what_is_on_hand(
    client, db, batched, shelf, seeded_company, inventory_admin_headers
):
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 7, lot_name="COUNT-1")],
        location_dest_id=str(shelf.id),
    )
    _validate(client, inventory_admin_headers, "receipts", picking["id"])

    lot = _lot(db, seeded_company.id, "COUNT-1", batched.id)
    body = client.get(
        f"/inventory/lots/{lot.id}", headers=inventory_admin_headers
    ).json()
    assert Decimal(body["on_hand"]) == Decimal("7")
    assert body["tracking"] == "lot"


# ── Traceability ──────────────────────────────────────────────────────────────


def test_traceability_answers_who_got_this_batch(
    client, db, batched, shelf, vendor, seeded_company, inventory_admin_headers
):
    """The question the feature exists for, read forwards through time."""
    picking = _receipt(
        client,
        inventory_admin_headers,
        [_move(batched.id, 20, lot_name="TRACE-1")],
        location_dest_id=str(shelf.id),
        partner_id=str(vendor.id),
    )
    _validate(client, inventory_admin_headers, "receipts", picking["id"])

    lot = _lot(db, seeded_company.id, "TRACE-1", batched.id)
    delivery = _delivery(
        client,
        inventory_admin_headers,
        [_move(batched.id, 6, lot_id=str(lot.id))],
        location_id=str(shelf.id),
        partner_id=str(vendor.id),
    )
    _validate(client, inventory_admin_headers, "deliveries", delivery["id"])

    rows = client.get(
        f"/inventory/lots/{lot.id}/traceability", headers=inventory_admin_headers
    ).json()
    assert len(rows) == 2
    # Oldest first: the receipt, then the delivery.
    assert rows[0]["reference"] == picking["name"]
    assert rows[1]["reference"] == delivery["name"]
    assert rows[1]["partner_name"] == vendor.name
    assert rows[1]["user_name"] is not None


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenant_sees_no_lots(
    client, db, batched, seeded_company, inventory_admin_headers, other_tenant_headers
):
    created = client.post(
        "/inventory/lots",
        json={"product_id": str(batched.id), "name": "PRIVATE-1"},
        headers=inventory_admin_headers,
    ).json()

    assert (
        client.get(
            f"/inventory/lots/{created['id']}", headers=other_tenant_headers
        ).status_code
        == 404
    )
    listed = client.get("/inventory/lots", headers=other_tenant_headers)
    assert all(row["id"] != created["id"] for row in listed.json()["items"])


# ── "Nearing expiry" means each batch's own window (NAP-208) ─────────────────
#
# The register, the overview card and the digest email all have to show the
# same set. The card links here, so a filter that disagreed would make the card
# look wrong rather than the filter.


def _category_of(db, variant):
    from api.v1.products.models import ProductCategory, ProductTemplate

    template = db.query(ProductTemplate).get(variant.product_tmpl_id)
    return db.query(ProductCategory).get(template.categ_id)


def _make_lot(client, headers, product_id, name, days):
    resp = client.post(
        "/inventory/lots",
        json={
            "product_id": str(product_id),
            "name": name,
            "expiration_date": (date.today() + timedelta(days=days)).isoformat(),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_expiring_only_uses_the_categorys_own_window(
    client, db, batched, inventory_admin_headers
):
    """A category set to 180 days has to surface a batch three months out — the
    whole point of the setting is that 30 is wrong for some products."""
    category = _category_of(db, batched)
    category.expiry_horizon_days = 180
    db.commit()
    _make_lot(client, inventory_admin_headers, batched.id, "WIDE-1", 90)
    # The control. Without it "is in the list" passes for a filter that never
    # ran at all, which is the shape of test that agrees with whatever the code
    # happens to do.
    _make_lot(client, inventory_admin_headers, batched.id, "WAYOUT-1", 300)

    resp = client.get(
        f"/inventory/lots?product_id={batched.id}&expiring_only=true",
        headers=inventory_admin_headers,
    )

    names = [row["name"] for row in resp.json()["items"]]
    assert "WIDE-1" in names
    assert "WAYOUT-1" not in names


def test_expiring_only_respects_a_tighter_window_too(
    client, db, batched, inventory_admin_headers
):
    category = _category_of(db, batched)
    category.expiry_horizon_days = 7
    db.commit()
    _make_lot(client, inventory_admin_headers, batched.id, "TIGHT-1", 20)

    resp = client.get(
        f"/inventory/lots?product_id={batched.id}&expiring_only=true",
        headers=inventory_admin_headers,
    )

    assert "TIGHT-1" not in [row["name"] for row in resp.json()["items"]]


def test_an_explicit_window_still_overrides_the_category(
    client, db, batched, inventory_admin_headers
):
    """ "Show me everything inside 200 days" has to mean that, whatever the
    category says, or the query parameter is a lie."""
    category = _category_of(db, batched)
    category.expiry_horizon_days = 7
    db.commit()
    _make_lot(client, inventory_admin_headers, batched.id, "OVERRIDE-1", 120)
    _make_lot(client, inventory_admin_headers, batched.id, "OVERRIDE-2", 300)

    resp = client.get(
        f"/inventory/lots?product_id={batched.id}"
        "&expiring_only=true&expiring_within_days=200",
        headers=inventory_admin_headers,
    )

    names = [row["name"] for row in resp.json()["items"]]
    # Inside the forced window despite the category saying 7 …
    assert "OVERRIDE-1" in names
    # … and the forced window is still a window.
    assert "OVERRIDE-2" not in names


def test_a_batch_with_no_expiry_is_never_nearing_one(
    client, db, batched, inventory_admin_headers
):
    """A null is not a very old date. This is the case a naive date comparison
    gets wrong in the most alarming direction."""
    category = _category_of(db, batched)
    category.expiry_horizon_days = 180
    db.commit()
    resp = client.post(
        "/inventory/lots",
        json={"product_id": str(batched.id), "name": "NODATE-1"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text

    listed = client.get(
        f"/inventory/lots?product_id={batched.id}&expiring_only=true",
        headers=inventory_admin_headers,
    )

    assert "NODATE-1" not in [row["name"] for row in listed.json()["items"]]


# ── The date is typed where the batch is (NAP-209) ───────────────────────────
#
# The v1.0 complaint this closes, in the reporter's words: "when our supply gets
# low and I need to order more, they will 95% of the time come with a different
# expiration date. Currently the only way around this is to create another
# product of the exact same thing."
#
# Holding expiry per batch is what makes a second delivery just another batch.
# But that only helps if the date can be entered on the receipt — sending
# somebody to the register afterwards to fill it in is how it ends up blank, and
# a blank date warns nobody about anything.


def _receipt_with_batch(client, headers, product_id, qty, name, expires=None):
    line = {
        "product_id": str(product_id),
        "product_uom_qty": str(qty),
        "lot_name": name,
    }
    if expires is not None:
        line["lot_expiration_date"] = expires.isoformat()
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty({"moves": [line]}),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _lot_named(db, product_id, name):
    return db.query(StockLot).filter_by(product_id=product_id, name=name).one_or_none()


def test_a_receipt_creates_the_batch_and_dates_it_in_one_go(
    client, db, batched, inventory_admin_headers
):
    """One screen, one row. No second trip to the register."""
    expires = date.today() + timedelta(days=200)

    _receipt_with_batch(
        client, inventory_admin_headers, batched.id, 40, "PT-A1", expires
    )

    lot = _lot_named(db, batched.id, "PT-A1")
    assert lot is not None
    assert lot.expiration_date == expires


def test_the_next_delivery_is_another_batch_not_another_product(
    client, db, batched, inventory_admin_headers
):
    """The whole point. Same product, two receipts, two dates, one product
    record — where v1.0 forced a second product to hold the second date."""
    first = date.today() + timedelta(days=200)
    second = date.today() + timedelta(days=380)

    _receipt_with_batch(client, inventory_admin_headers, batched.id, 40, "PT-A1", first)
    _receipt_with_batch(
        client, inventory_admin_headers, batched.id, 40, "PT-A2", second
    )

    lots = db.query(StockLot).filter_by(product_id=batched.id).all()
    dated = {lot.name: lot.expiration_date for lot in lots}

    assert dated["PT-A1"] == first
    assert dated["PT-A2"] == second
    # One product carrying both.
    assert len({lot.product_id for lot in lots}) == 1


def test_a_date_read_off_the_carton_later_still_lands(
    client, db, batched, inventory_admin_headers
):
    """The batch was booked in without a date — goods first, paperwork after.
    Supplying it on a later line fills it in rather than being ignored."""
    _receipt_with_batch(client, inventory_admin_headers, batched.id, 10, "PT-B1")
    assert _lot_named(db, batched.id, "PT-B1").expiration_date is None

    expires = date.today() + timedelta(days=90)
    _receipt_with_batch(
        client, inventory_admin_headers, batched.id, 10, "PT-B1", expires
    )

    db.expire_all()
    assert _lot_named(db, batched.id, "PT-B1").expiration_date == expires


def test_one_batch_number_cannot_hold_two_dates(
    client, db, batched, inventory_admin_headers
):
    """Either a typo or two genuinely different batches wearing one number.
    Both are worth stopping at the keyboard rather than finding out from a
    digest six weeks later."""
    first = date.today() + timedelta(days=200)
    _receipt_with_batch(client, inventory_admin_headers, batched.id, 10, "PT-C1", first)

    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(batched.id),
                        "product_uom_qty": "10",
                        "lot_name": "PT-C1",
                        "lot_expiration_date": (
                            date.today() + timedelta(days=380)
                        ).isoformat(),
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    )

    assert resp.status_code == 422, resp.text
    assert "cannot also expire" in resp.json()["message"]
    # And the original is untouched rather than half-written.
    db.expire_all()
    assert _lot_named(db, batched.id, "PT-C1").expiration_date == first


def test_re_typing_the_same_date_is_not_a_conflict(
    client, db, batched, inventory_admin_headers
):
    """Receiving more of a batch you already have is routine, and the operator
    reading the same date off the same carton must not be an error."""
    expires = date.today() + timedelta(days=200)
    _receipt_with_batch(
        client, inventory_admin_headers, batched.id, 10, "PT-D1", expires
    )

    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(batched.id),
                        "product_uom_qty": "10",
                        "lot_name": "PT-D1",
                        "lot_expiration_date": expires.isoformat(),
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    )

    assert resp.status_code == 201, resp.text


# ── Received in batches, read back in batches (NAP-211) ──────────────────────
#
# A product that comes 500 to a batch: ten batches arrive, three tips come out,
# and the shelf has to say "9 batches + 497" — not 4997 with the batches
# forgotten, and not 9.994 batches.


def _set_batch_size(client, headers, template_id, size):
    resp = client.put(
        f"/products/{template_id}",
        json={"units_per_batch": str(size)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _lot_row(client, headers, product_id, name):
    rows = client.get(
        f"/inventory/lots?product_id={product_id}&size=100", headers=headers
    ).json()["items"]
    return next(r for r in rows if r["name"] == name)


def test_the_batch_size_is_set_on_the_product(
    client, db, batched, inventory_admin_headers
):
    """One number, on the product. A product tracked by batches comes one way
    — that is what tracking by batch means."""
    saved = _set_batch_size(
        client, inventory_admin_headers, batched.product_tmpl_id, 500
    )

    assert Decimal(saved["units_per_batch"]) == Decimal("500")


def test_the_shelf_reads_back_in_batches_and_loose_units(
    client, db, batched, shelf, inventory_admin_headers
):
    """The reported case, end to end."""
    _set_batch_size(client, inventory_admin_headers, batched.product_tmpl_id, 500)
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(batched.id),
                        "product_uom_qty": "5000",
                        "lot_name": "PK-2",
                        "location_dest_id": str(shelf.id),
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    full = _lot_row(client, inventory_admin_headers, batched.id, "PK-2")
    assert full["on_hand_packs"] == "10 batches"

    # Three tips come out of one box.
    quant = next(
        q
        for q in client.get(
            f"/inventory/quants?product_id={batched.id}&size=100",
            headers=inventory_admin_headers,
        ).json()["items"]
        if q["location_id"] == str(shelf.id)
    )
    client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": "4997"},
        headers=inventory_admin_headers,
    )

    opened = _lot_row(client, inventory_admin_headers, batched.id, "PK-2")
    assert Decimal(opened["on_hand"]) == Decimal("4997")
    assert opened["on_hand_packs"] == "9 batches + 497"


def test_a_product_with_no_batch_size_says_nothing_about_batches(
    client, db, batched, inventory_admin_headers
):
    """Most products have no size set and keep reading as a plain quantity."""
    client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(batched.id),
                        "product_uom_qty": "40",
                        "lot_name": "PK-3",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    )

    row = _lot_row(client, inventory_admin_headers, batched.id, "PK-3")
    assert row["units_per_batch"] is None
    assert row["on_hand_packs"] is None


def test_every_batch_of_a_product_shares_its_size(
    client, db, batched, shelf, inventory_admin_headers
):
    """The disagreement the single number avoids: two deliveries of the same
    product cannot describe themselves differently."""
    _set_batch_size(client, inventory_admin_headers, batched.product_tmpl_id, 500)
    for name in ("PK-5", "PK-6"):
        receipt = client.post(
            "/inventory/receipts",
            json=with_counterparty(
                {
                    "moves": [
                        {
                            "product_id": str(batched.id),
                            "product_uom_qty": "1000",
                            "lot_name": name,
                            "location_dest_id": str(shelf.id),
                        }
                    ]
                }
            ),
            headers=inventory_admin_headers,
        ).json()
        _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    for name in ("PK-5", "PK-6"):
        row = _lot_row(client, inventory_admin_headers, batched.id, name)
        assert Decimal(row["units_per_batch"]) == Decimal("500")
        assert row["on_hand_packs"] == "2 batches"
