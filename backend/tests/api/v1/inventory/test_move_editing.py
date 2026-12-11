"""Editing a transfer's Operations tab: demand, and taking a product off.

The screen offered neither. A draft receipt for 200 that should have been 300
had to be deleted and retyped, and a product added by mistake stayed on the
document for good.

What this suite pins:

* **Demand is editable while the document is.** Validated, cancelled and
  in-transit documents still refuse, through the same guard as everything else.
* **The done figure follows the prefill, and only the prefill.** They start
  equal because "all of it arrived" is the common case; once the operator has
  said otherwise, that figure is theirs.
* **Removing a product gives its hold back.** Deleting a move cascades its lines
  away, and each line's stored ``reserved_qty`` is the only record of what it
  took — so the release has to happen first or the quant keeps a reservation
  with no document behind it.
* **Adding one to a delivery that is already holding takes its share too**, or
  the new line is short at validate with nothing having said so.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    StockLocation,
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


# Every test in the file shares one company with every other suite. Tracked so
# the teardown below can put the tenant back the way it found it.
_CREATED: list = []


@pytest.fixture(autouse=True)
def _tidy(db):
    """Leave no stock and no holds behind.

    Two suites downstream depend on this and neither says so. `/inventory/quants`
    is capped at a page of 100, so quants left here push *other* products off
    the first page and `test_physical_inventory` stops finding its own rows; and
    one of its tests asserts that nothing anywhere in the tenant reserves
    anything, which a delivery left confirmed quietly breaks.

    Both failures land in a different file and pass when that file is run alone,
    which is what makes them expensive to find.
    """
    _CREATED.clear()
    yield

    from api.v1.inventory.models import StockMove, StockMoveLine, StockPicking

    if not _CREATED:
        return
    picking_ids = {
        m.picking_id
        for m in db.query(StockMove).filter(StockMove.product_id.in_(_CREATED)).all()
        if m.picking_id
    }
    for model in (StockMoveLine, StockMove, StockQuant):
        db.query(model).filter(model.product_id.in_(_CREATED)).delete(
            synchronize_session=False
        )
    if picking_ids:
        db.query(StockPicking).filter(StockPicking.id.in_(picking_ids)).delete(
            synchronize_session=False
        )
    db.commit()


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


def _make_variant(db, company_id, uom, tracking=ProductTracking.none):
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
    _CREATED.append(variant.id)
    return variant


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def gadget(db, seeded_company, uom, seeded_inventory):
    """A second product, for the add-to-a-holding-delivery case."""
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def shelf(db, seeded_company, seeded_inventory):
    row = StockLocation(
        company_id=seeded_company.id,
        name=f"Bay {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=(
            db.query(StockLocation)
            .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
            .first()
            .id
        ),
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def customer(db, seeded_company):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=seeded_company.id,
        name=f"C {uuid.uuid4().hex[:6]}",
        is_customer=True,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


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


def _receipt(client, headers, product_id, qty, shelf, vendor):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "location_dest_id": str(shelf.id),
                "partner_id": str(vendor.id),
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
            }
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _delivery(client, headers, product_id, qty, shelf, customer):
    resp = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "location_id": str(shelf.id),
                "partner_id": str(customer.id),
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
            }
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _patch_move(client, headers, kind, picking_id, move_id, **body):
    return client.patch(
        f"/inventory/{kind}/{picking_id}/moves/{move_id}",
        json=body,
        headers=headers,
    )


def _reserved(db, product_id, location_id):
    db.expire_all()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=product_id, location_id=location_id)
        .first()
    )
    return (quant.reserved_quantity or Decimal("0")) if quant else Decimal("0")


def _only_move(picking):
    return picking["moves"][0]


# ── Demand is editable ────────────────────────────────────────────────────────


def test_demand_can_be_corrected_on_a_draft(
    client, widget, shelf, customer, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 200, shelf, customer)

    resp = _patch_move(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        _only_move(receipt)["id"],
        product_uom_qty="300",
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(_only_move(resp.json())["product_uom_qty"]) == Decimal("300")


def test_the_untouched_prefill_follows_the_correction(
    client, widget, shelf, customer, inventory_admin_headers
):
    """The whole reason this is not just a column write.

    Received starts equal to demand. Leaving it at 200 after the order was
    corrected to 300 would mean validating short and nobody knowing why.
    """
    receipt = _receipt(client, inventory_admin_headers, widget.id, 200, shelf, customer)

    resp = _patch_move(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        _only_move(receipt)["id"],
        product_uom_qty="300",
    )
    assert Decimal(_only_move(resp.json())["quantity_done"]) == Decimal("300")


def test_a_done_figure_the_operator_set_is_not_overwritten(
    client, widget, shelf, customer, inventory_admin_headers
):
    """140 of the 200 turned up. Correcting the order to 300 does not claim 300
    arrived — that figure is the operator's, and it is the only record of what
    actually came through the door."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 200, shelf, customer)
    move = _only_move(receipt)
    line = move["move_lines"][0]

    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "140"},
        headers=inventory_admin_headers,
    )
    resp = _patch_move(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        move["id"],
        product_uom_qty="300",
    )

    body = _only_move(resp.json())
    assert Decimal(body["product_uom_qty"]) == Decimal("300")
    assert Decimal(body["quantity_done"]) == Decimal("140")


def test_demand_cannot_go_negative(
    client, widget, shelf, customer, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 200, shelf, customer)

    resp = _patch_move(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        _only_move(receipt)["id"],
        product_uom_qty="-5",
    )
    assert resp.status_code == 422, resp.text


def test_a_validated_receipt_refuses_the_edit(
    client, widget, shelf, customer, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5, shelf, customer)
    done = client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert done.status_code == 200, done.text

    resp = _patch_move(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        _only_move(receipt)["id"],
        product_uom_qty="9",
    )
    assert resp.status_code == 409, resp.text
    assert "already validated" in resp.text


def test_a_move_on_someone_else_s_picking_is_a_404(
    client, widget, shelf, customer, inventory_admin_headers
):
    first = _receipt(client, inventory_admin_headers, widget.id, 5, shelf, customer)
    second = _receipt(client, inventory_admin_headers, widget.id, 5, shelf, customer)

    resp = _patch_move(
        client,
        inventory_admin_headers,
        "receipts",
        first["id"],
        _only_move(second)["id"],
        product_uom_qty="9",
    )
    assert resp.status_code == 404, resp.text


# ── Removing a product ────────────────────────────────────────────────────────


def test_removing_a_product_gives_its_hold_back(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The bug this closes: `db.delete(move)` cascades the lines away, and each
    line's `reserved_qty` is the only record of what it took. Delete first and
    the quant keeps a reservation no document is behind — invisible, permanent,
    and only findable by counting the shelf."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    client.post(
        f"/inventory/deliveries/{delivery['id']}/confirm",
        json={},
        headers=inventory_admin_headers,
    )
    assert _reserved(db, widget.id, shelf.id) == Decimal("10")

    resp = client.delete(
        f"/inventory/deliveries/{delivery['id']}/moves/{_only_move(delivery)['id']}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert _reserved(db, widget.id, shelf.id) == Decimal("0")


def test_the_product_is_gone_from_the_document(
    client, widget, shelf, customer, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5, shelf, customer)

    resp = client.delete(
        f"/inventory/receipts/{receipt['id']}/moves/{_only_move(receipt)['id']}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["moves"] == []


def test_a_validated_receipt_refuses_the_removal(
    client, widget, shelf, customer, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5, shelf, customer)
    client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    resp = client.delete(
        f"/inventory/receipts/{receipt['id']}/moves/{_only_move(receipt)['id']}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


# ── Adding to a delivery that is already holding ──────────────────────────────


def test_a_product_added_to_a_holding_delivery_is_held_too(
    client, db, widget, gadget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    _stock_in(client, inventory_admin_headers, gadget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    client.post(
        f"/inventory/deliveries/{delivery['id']}/confirm",
        json={},
        headers=inventory_admin_headers,
    )

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/moves",
        json={"product_id": str(gadget.id), "product_uom_qty": "6"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text

    # Without this the new line holds nothing and the delivery is quietly short.
    assert _reserved(db, gadget.id, shelf.id) == Decimal("6")
    assert _reserved(db, widget.id, shelf.id) == Decimal("10")


def test_correcting_demand_on_a_confirmed_delivery_moves_the_hold(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    client.post(
        f"/inventory/deliveries/{delivery['id']}/confirm",
        json={},
        headers=inventory_admin_headers,
    )

    _patch_move(
        client,
        inventory_admin_headers,
        "deliveries",
        delivery["id"],
        _only_move(delivery)["id"],
        product_uom_qty="4",
    )

    # The prefill followed demand down, so the hold follows it too — 6 back on
    # the shelf rather than promised to nobody.
    assert _reserved(db, widget.id, shelf.id) == Decimal("4")
