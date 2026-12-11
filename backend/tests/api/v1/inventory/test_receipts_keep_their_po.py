"""A receipt raised from a purchase order stays that order's (2026-10-19).

Nii: "receipts raised from purchase orders dont have their purchase order
number as part of it". The link (`purchase_order_id`) was there on the first
receipt but the screens never saw it, nothing stopped the number being typed
over, a part delivery's backorder dropped it — so the order never counted what
the backorder brought — and a receipt typed by hand could name an order it
would never count against.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.v1.inventory.models import StockMove, StockPicking
from api.v1.partners.models import Partner
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from api.v1.purchase import services as purchase_services
from api.v1.purchase.schemas import (
    PurchaseOrderCreate,
    PurchaseOrderLineCreate,
    PurchaseReceiptCreate,
)


@pytest.fixture
def vendor(db, seeded_company):
    partner = Partner(
        company_id=seeded_company.id,
        name=f"Vendor {uuid.uuid4().hex[:6]}",
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


@pytest.fixture
def pipettes(db, seeded_company, seeded_inventory):
    uom = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if uom is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(uom)
        db.flush()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Pipette tips {uuid.uuid4().hex[:4]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
        purchase_ok=True,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def receipt(db, seeded_company, vendor, pipettes):
    """A confirmed order for 6 and the receipt raised from it."""
    order = purchase_services.create_purchase_order(
        db,
        seeded_company.id,
        PurchaseOrderCreate(
            vendor_id=vendor.id,
            date_order=date.today().isoformat(),
            lines=[
                PurchaseOrderLineCreate(
                    product_id=pipettes.id,
                    product_qty=Decimal("6"),
                    price_unit=Decimal("3"),
                )
            ],
        ),
    )
    purchase_services.confirm_purchase_order(db, seeded_company.id, order.id)
    made = purchase_services.create_receipt_from_po(
        db, seeded_company.id, order.id, PurchaseReceiptCreate()
    )
    return {"order_id": order.id, "id": made.id}


def _order(db, seeded_company, order_id):
    return purchase_services.get_purchase_order(db, seeded_company.id, order_id)


def _receive(client, headers, picking_id, qty, *, backorder):
    picking = client.get(f"/inventory/receipts/{picking_id}", headers=headers).json()
    line = picking["moves"][0]["move_lines"][0]
    edited = client.patch(
        f"/inventory/receipts/{picking_id}/lines/{line['id']}",
        headers=headers,
        json={"qty_done": str(qty)},
    )
    assert edited.status_code == 200, edited.text
    done = client.post(
        f"/inventory/receipts/{picking_id}/validate",
        headers=headers,
        json={"create_backorder": backorder},
    )
    assert done.status_code == 200, done.text
    return done.json()


def test_a_receipt_names_its_purchase_order(
    client, db, seeded_company, receipt, inventory_admin_headers
):
    order = _order(db, seeded_company, receipt["order_id"])
    body = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_admin_headers
    ).json()
    assert body["purchase_order_id"] == str(receipt["order_id"])
    assert body["purchase_order_name"] == order.name
    assert body["origin"] == order.name

    row = next(
        r
        for r in client.get(
            f"/inventory/receipts?q={order.name}", headers=inventory_admin_headers
        ).json()["items"]
        if r["id"] == str(receipt["id"])
    )
    assert row["purchase_order_name"] == order.name


def test_a_backorder_stays_on_the_order_and_counts_against_it(
    client, db, seeded_company, receipt, inventory_admin_headers
):
    """Receive 4 of 6, keep the rest coming: the backorder carries the order
    and its line, so the order lists it and counts it when it lands."""
    headers = inventory_admin_headers
    first = _receive(client, headers, receipt["id"], 4, backorder=True)
    backorder_id = first["backorder"]["id"]

    backorder = db.get(StockPicking, uuid.UUID(backorder_id))
    assert backorder.purchase_order_id == receipt["order_id"]
    parent_line = (
        db.query(StockMove.purchase_order_line_id)
        .filter(StockMove.picking_id == receipt["id"])
        .scalar()
    )
    assert parent_line is not None
    assert [m.purchase_order_line_id for m in backorder.moves] == [parent_line]

    order = _order(db, seeded_company, receipt["order_id"])
    assert {r.id for r in order.receipts} == {receipt["id"], backorder.id}
    assert order.lines[0].qty_received == Decimal("4")
    # The rest is already on its way, so the order cannot raise another.
    assert order.can_receive is False

    _receive(client, headers, backorder_id, 2, backorder=False)
    db.expire_all()
    order = _order(db, seeded_company, receipt["order_id"])
    assert order.lines[0].qty_received == Decimal("6")


def test_the_receipts_board_finds_a_backorder_by_its_order_number(
    client, db, seeded_company, receipt, inventory_admin_headers
):
    headers = inventory_admin_headers
    first = _receive(client, headers, receipt["id"], 4, backorder=True)
    order = _order(db, seeded_company, receipt["order_id"])
    # Even with the copied text gone, the link still finds it.
    db.query(StockPicking).filter(
        StockPicking.id == uuid.UUID(first["backorder"]["id"])
    ).update({StockPicking.origin: None})
    db.commit()

    found = client.get(f"/inventory/receipts?q={order.name}", headers=headers).json()
    assert first["backorder"]["id"] in {r["id"] for r in found["items"]}


def test_a_percent_sign_in_the_search_is_a_literal(
    client, receipt, inventory_admin_headers
):
    found = client.get(
        "/inventory/receipts?q=%25%25%25", headers=inventory_admin_headers
    ).json()
    assert str(receipt["id"]) not in {r["id"] for r in found["items"]}


def test_a_receipt_from_an_order_keeps_its_source_and_vendor(
    client, db, seeded_company, receipt, counterparty, inventory_admin_headers
):
    headers = inventory_admin_headers
    order = _order(db, seeded_company, receipt["order_id"])

    retyped = client.patch(
        f"/inventory/receipts/{receipt['id']}", headers=headers, json={"origin": "X1"}
    )
    assert retyped.status_code == 422, retyped.text
    assert retyped.json()["details"]["fields"]["origin"] == (
        f"This receipt comes from {order.name}; its source can't be changed."
    )

    other_vendor = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        headers=headers,
        json={"partner_id": str(counterparty.id)},
    )
    assert other_vendor.status_code == 422, other_vendor.text
    assert "partner_id" in other_vendor.json()["details"]["fields"]

    # Saving what is already there is not a change, and the date still moves.
    same = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        headers=headers,
        json={"origin": order.name, "scheduled_date": "2026-12-01T09:00:00Z"},
    )
    assert same.status_code == 200, same.text


def test_a_receipt_typed_by_hand_cannot_name_a_purchase_order(
    client, db, seeded_company, receipt, pipettes, inventory_admin_headers
):
    """It would never count against the order, and the order's Receive button
    would take the same goods in a second time."""
    from tests.api.v1.inventory.conftest import with_counterparty

    order = _order(db, seeded_company, receipt["order_id"])
    made = client.post(
        "/inventory/receipts",
        headers=inventory_admin_headers,
        json=with_counterparty(
            {
                "origin": f" {order.name.lower()} ",
                "moves": [{"product_id": str(pipettes.id), "product_uom_qty": "2"}],
            }
        ),
    )
    assert made.status_code == 422, made.text
    assert made.json()["details"]["fields"]["origin"] == (
        f"{order.name} is a purchase order. Receive it from the order so it "
        "counts as received."
    )

    plain = client.post(
        "/inventory/receipts",
        headers=inventory_admin_headers,
        json=with_counterparty(
            {
                "origin": "Delivery note 4471",
                "moves": [{"product_id": str(pipettes.id), "product_uom_qty": "2"}],
            }
        ),
    )
    assert plain.status_code == 201, plain.text
    renamed = client.patch(
        f"/inventory/receipts/{plain.json()['id']}",
        headers=inventory_admin_headers,
        json={"origin": order.name},
    )
    assert renamed.status_code == 422, renamed.text


def _return(client, headers, receipt_id, qty):
    """Send `qty` of a validated receipt back to the vendor."""
    made = client.post(
        f"/inventory/receipts/{receipt_id}/return", headers=headers, json={}
    )
    assert made.status_code == 201, made.text
    back = made.json()
    line = back["moves"][0]["move_lines"][0]
    edited = client.patch(
        f"/inventory/deliveries/{back['id']}/lines/{line['id']}",
        headers=headers,
        json={"qty_done": str(qty)},
    )
    assert edited.status_code == 200, edited.text
    done = client.post(
        f"/inventory/deliveries/{back['id']}/validate",
        headers=headers,
        json={"create_backorder": False},
    )
    assert done.status_code == 200, done.text
    return back


def test_goods_sent_back_stop_counting_and_the_replacement_is_received(
    client, db, seeded_company, receipt, inventory_admin_headers
):
    """Received 6, two sent back: the order reads 4, lists the return, and
    receives the replacement on a new receipt from the order."""
    headers = inventory_admin_headers
    _receive(client, headers, receipt["id"], 6, backorder=False)
    order = _order(db, seeded_company, receipt["order_id"])
    assert order.lines[0].qty_received == Decimal("6")
    assert order.can_receive is False

    back = _return(client, headers, receipt["id"], 2)
    # A second return still being packed is not goods on their way in, so it
    # must not use up what Receive may bring.
    packing = client.post(
        f"/inventory/receipts/{receipt['id']}/return", headers=headers, json={}
    )
    assert packing.status_code == 201, packing.text
    db.expire_all()
    order = _order(db, seeded_company, receipt["order_id"])
    assert order.lines[0].qty_received == Decimal("4")
    returned = [r for r in order.receipts if r.id == uuid.UUID(back["id"])]
    assert [r.is_return for r in returned] == [True]
    assert order.can_receive is True

    again = purchase_services.create_receipt_from_po(
        db, seeded_company.id, receipt["order_id"], PurchaseReceiptCreate()
    )
    picking = client.get(f"/inventory/receipts/{again.id}", headers=headers).json()
    assert Decimal(picking["moves"][0]["product_uom_qty"]) == Decimal("2")
    assert picking["purchase_order_name"] == order.name
    _receive(client, headers, again.id, 2, backorder=False)
    db.expire_all()
    order = _order(db, seeded_company, receipt["order_id"])
    assert order.lines[0].qty_received == Decimal("6")
    assert order.can_receive is False


def test_receive_waits_while_a_receipt_is_still_open(
    client, db, seeded_company, receipt, inventory_admin_headers
):
    from fastapi import HTTPException

    first = _receive(client, inventory_admin_headers, receipt["id"], 4, backorder=True)
    with pytest.raises(HTTPException) as refused:
        purchase_services.create_receipt_from_po(
            db, seeded_company.id, receipt["order_id"], PurchaseReceiptCreate()
        )
    assert refused.value.status_code == 409
    assert first["backorder"]["name"] in str(refused.value.detail)
