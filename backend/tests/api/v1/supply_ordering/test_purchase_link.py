"""The purchase link: approved requests become RFQ lines, and the request's
state then follows the order through confirm, receipt, cancel and deletion.

Purchase and inventory are driven through their own public services and
routes — nothing here reaches into their tables — which is also how the
screens will do it.
"""

from decimal import Decimal

import pytest

from api.v1.purchase import services as purchase_services
from api.v1.purchase.models import PurchaseOrder, PurchaseOrderLine

from .conftest import BASE, _login, _make_role_user, create_request, make_product


@pytest.fixture
def approved(client, approver, requester, gloves):
    body = create_request(client, requester["headers"], gloves)
    response = client.post(
        f"{BASE}/item-requests/{body['id']}/approve", headers=approver["headers"]
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def receiver(client, db, so_company):
    """An approver who places the order and can also confirm it and receive
    the goods — the rights that job needs across the three apps."""
    creds = _make_role_user(
        client,
        db,
        so_company,
        groups=[
            ("supply_ordering", "Supply Ordering Approver"),
            ("purchase", "Purchase Manager"),
            ("inventory", "Inventory User"),
        ],
    )
    from api.v1.inventory.seed import seed_inventory_defaults

    seed_inventory_defaults(db)
    db.commit()
    return {"headers": _login(client, creds), **creds}


def _get(client, headers, request_id):
    response = client.get(f"{BASE}/item-requests/{request_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _approve_new(client, requester, approver, product, **overrides):
    body = create_request(client, requester["headers"], product, **overrides)
    client.post(
        f"{BASE}/item-requests/{body['id']}/approve", headers=approver["headers"]
    )
    return body


# ── Creating RFQs ────────────────────────────────────────────────────────────


def test_create_rfq_puts_the_request_on_a_draft_order_to_its_vendor(
    client, db, buyer, approved, vendor
):
    response = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=buyer["headers"]
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["skipped"] == []
    assert len(result["orders"]) == 1
    rfq = result["orders"][0]
    assert rfq["vendor_name"] == "VWR International"
    assert rfq["request_names"] == [approved["name"]]

    body = _get(client, buyer["headers"], approved["id"])
    assert body["state"] == "on_po"
    assert body["purchase_order_id"] == rfq["id"]
    assert body["purchase_order_name"] == rfq["name"]
    assert body["purchase_order_state"] == "draft"
    assert body["can_detach"] is True
    assert body["can_order"] is False

    order = db.get(PurchaseOrder, __import__("uuid").UUID(rfq["id"]))
    assert order.vendor_id == vendor.id
    line = db.get(
        PurchaseOrderLine, __import__("uuid").UUID(body["purchase_order_line_id"])
    )
    assert line.order_id == order.id
    assert Decimal(str(line.product_qty)) == Decimal("4")
    assert Decimal(str(line.price_unit)) == Decimal("12.50")
    assert approved["name"] in line.description


def test_bulk_rfq_groups_by_vendor_and_reports_the_rest(
    client, db, so_company, buyer, approver, requester, gloves, vendor, other_vendor
):
    divider = make_product(
        db,
        so_company.id,
        name="Cage divider",
        supplier=(other_vendor, "3.00", "FS-DIV"),
    )
    a = _approve_new(client, requester, approver, gloves)
    b = _approve_new(client, requester, approver, gloves, quantity="2")
    c = _approve_new(client, requester, approver, divider)
    unapproved = create_request(client, requester["headers"], gloves)
    unpriced = _approve_new(
        client,
        requester,
        approver,
        divider,
        vendor_id=str(other_vendor.id),
        unit_price="0",
    )

    response = client.post(
        f"{BASE}/item-requests/bulk/create-rfq",
        headers=buyer["headers"],
        json={"ids": [a["id"], b["id"], c["id"], unapproved["id"], unpriced["id"]]},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result["orders"]) == 2, "one RFQ per vendor"
    by_vendor = {o["vendor_name"]: o for o in result["orders"]}
    assert by_vendor["VWR International"]["request_names"] == [a["name"], b["name"]]
    assert by_vendor["Fisher Scientific"]["request_names"] == [c["name"]]

    skipped = {s["name"]: s["reason"] for s in result["skipped"]}
    assert "only an approved request" in skipped[unapproved["name"]]
    assert "no unit price" in skipped[unpriced["name"]]

    vwr = db.get(
        PurchaseOrder, __import__("uuid").UUID(by_vendor["VWR International"]["id"])
    )
    assert len(vwr.lines) == 2
    assert vwr.vendor_id == vendor.id


def test_rfq_needs_the_order_verb(client, manager, requester, approved):
    """Odoo drew "Create PO" for Approvers only; a Manager does not order."""
    response = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=manager["headers"]
    )
    assert response.status_code == 403, response.text
    response = client.post(
        f"{BASE}/item-requests/bulk/create-rfq",
        headers=requester["headers"],
        json={"ids": [approved["id"]]},
    )
    assert response.status_code == 403, response.text


def test_a_request_already_on_an_order_is_not_ordered_twice(client, buyer, approved):
    url = f"{BASE}/item-requests/{approved['id']}/create-rfq"
    assert client.post(url, headers=buyer["headers"]).status_code == 200
    result = client.post(url, headers=buyer["headers"]).json()
    assert result["orders"] == []
    assert "already on a purchase order" in result["skipped"][0]["reason"]


def _status_changes(client, headers, request_id):
    """The Status entries on the request's Audit Trail, as (old, new)."""
    response = client.get(
        f"/chatter/so.item_request/{request_id}/messages", headers=headers
    )
    assert response.status_code == 200, response.text
    return [
        (tv["old_value"], tv["new_value"])
        for message in response.json()
        for tv in message.get("tracking_values") or []
        if tv["field_name"] == "state"
    ]


def test_the_audit_trail_names_the_status_a_request_leaves_for_an_rfq(
    client, buyer, approver, manager, approved, gloves
):
    """The move to On Purchase Order happens after a commit, when the
    request's loaded values are dropped; its old status must still be read,
    not shown as "—" (found on the guides' dry run, 2026-10-20)."""
    client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=buyer["headers"]
    )
    assert ("Approved", "On Purchase Order") in _status_changes(
        client, buyer["headers"], approved["id"]
    )

    # Approval that places the order at once, in the same request.
    body = create_request(client, manager["headers"], gloves, auto_create_po=True)
    client.post(
        f"{BASE}/item-requests/{body['id']}/approve", headers=approver["headers"]
    )
    assert _status_changes(client, approver["headers"], body["id"]) == [
        ("Submitted", "Approved"),
        ("Approved", "On Purchase Order"),
    ]


def test_auto_create_po_raises_the_rfq_on_approval(client, approver, manager, gloves):
    """Odoo's flow: a Manager (often the Animal Orderer) raises the request
    with the switch on, and the approval itself places the order."""
    body = create_request(client, manager["headers"], gloves, auto_create_po=True)
    response = client.post(
        f"{BASE}/item-requests/{body['id']}/approve", headers=approver["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "on_po"
    assert response.json()["purchase_order_name"] is not None


# ── Adding to and leaving an existing RFQ ────────────────────────────────────


def test_add_to_an_open_order_of_the_same_vendor_only(
    client, db, so_company, buyer, approver, requester, gloves, other_vendor
):
    first = _approve_new(client, requester, approver, gloves)
    second = _approve_new(client, requester, approver, gloves, quantity="1")
    rfq = client.post(
        f"{BASE}/item-requests/{first['id']}/create-rfq", headers=buyer["headers"]
    ).json()["orders"][0]

    listed = client.get(
        f"{BASE}/item-requests/{second['id']}/open-orders", headers=buyer["headers"]
    )
    assert listed.status_code == 200, listed.text
    assert [o["id"] for o in listed.json()] == [rfq["id"]]
    assert listed.json()[0]["line_count"] == 1

    response = client.post(
        f"{BASE}/item-requests/{second['id']}/add-to-order",
        headers=buyer["headers"],
        json={"order_id": rfq["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["purchase_order_id"] == rfq["id"]
    order = db.get(PurchaseOrder, __import__("uuid").UUID(rfq["id"]))
    assert len(order.lines) == 2

    # A request to another vendor cannot join this RFQ.
    divider = make_product(
        db, so_company.id, name="Cage divider", supplier=(other_vendor, "3.00", None)
    )
    third = _approve_new(client, requester, approver, divider)
    response = client.post(
        f"{BASE}/item-requests/{third['id']}/add-to-order",
        headers=buyer["headers"],
        json={"order_id": rfq["id"]},
    )
    assert response.status_code == 409, response.text
    assert "same vendor" in response.json()["message"]


def test_detach_deletes_the_line_and_reapproves_the_request(
    client, db, buyer, approved
):
    rfq = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=buyer["headers"]
    ).json()["orders"][0]
    response = client.post(
        f"{BASE}/item-requests/{approved['id']}/detach", headers=buyer["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "approved"
    assert body["purchase_order_id"] is None
    assert body["can_order"] is True
    order = db.get(PurchaseOrder, __import__("uuid").UUID(rfq["id"]))
    db.refresh(order)
    assert order.lines == []


# ── The state follows the order ──────────────────────────────────────────────


def test_confirming_the_order_marks_the_request_ordered(
    client, db, so_company, buyer, approved
):
    rfq = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=buyer["headers"]
    ).json()["orders"][0]
    purchase_services.confirm_purchase_order(
        db, so_company.id, __import__("uuid").UUID(rfq["id"])
    )

    body = _get(client, buyer["headers"], approved["id"])
    assert body["state"] == "ordered"
    assert body["purchase_order_state"] == "purchase"
    assert body["can_detach"] is False
    assert body["can_edit"] is False

    thread = client.get(
        f"/chatter/so.item_request/{approved['id']}/messages", headers=buyer["headers"]
    ).json()
    assert any("ordered on" in (m["body"] or "") for m in thread)


def test_cancelling_the_order_reapproves_the_request_without_a_link(
    client, db, so_company, buyer, approved
):
    rfq = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=buyer["headers"]
    ).json()["orders"][0]
    purchase_services.cancel_purchase_order(
        db, so_company.id, __import__("uuid").UUID(rfq["id"])
    )
    body = _get(client, buyer["headers"], approved["id"])
    assert body["state"] == "approved"
    assert body["purchase_order_id"] is None
    assert body["can_order"] is True


def test_deleting_the_line_in_purchase_reapproves_the_request(
    client, db, so_company, buyer, approved
):
    rfq = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=buyer["headers"]
    ).json()["orders"][0]
    before = _get(client, buyer["headers"], approved["id"])
    purchase_services.delete_purchase_order_line(
        db,
        so_company.id,
        __import__("uuid").UUID(rfq["id"]),
        __import__("uuid").UUID(before["purchase_order_line_id"]),
    )
    db.expire_all()
    body = _get(client, buyer["headers"], approved["id"])
    assert body["state"] == "approved"
    assert body["purchase_order_line_id"] is None


def test_receiving_the_goods_marks_the_request_delivered(
    client, db, so_company, receiver, approved
):
    """The whole chain through the real routes: RFQ → confirm → receipt →
    validate → the request reads delivered with the quantity received."""
    rfq = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=receiver["headers"]
    ).json()["orders"][0]
    confirmed = client.post(
        f"/purchase/orders/{rfq['id']}/confirm", headers=receiver["headers"]
    )
    assert confirmed.status_code == 200, confirmed.text
    assert _get(client, receiver["headers"], approved["id"])["state"] == "ordered"

    receipt = client.post(
        f"/purchase/orders/{rfq['id']}/create-receipt",
        headers=receiver["headers"],
        json={},
    )
    assert receipt.status_code in (200, 201), receipt.text
    picking_id = receipt.json()["id"]
    validated = client.post(
        f"/inventory/receipts/{picking_id}/validate",
        headers=receiver["headers"],
        json={},
    )
    assert validated.status_code == 200, validated.text

    body = _get(client, receiver["headers"], approved["id"])
    assert body["state"] == "delivered"
    assert Decimal(body["qty_received"]) == Decimal("4")
    assert body["purchase_order_state"] == "purchase"


# ── Part deliveries ──────────────────────────────────────────────────────────


def _ordered_and_received(client, receiver, request_id, qty_done, *, backorder):
    """RFQ → confirm → receipt → receive `qty_done` of the request's quantity,
    answering Inventory's "Receive less than ordered?" with `backorder`."""
    rfq = client.post(
        f"{BASE}/item-requests/{request_id}/create-rfq", headers=receiver["headers"]
    ).json()["orders"][0]
    assert (
        client.post(
            f"/purchase/orders/{rfq['id']}/confirm", headers=receiver["headers"]
        ).status_code
        == 200
    )
    receipt = client.post(
        f"/purchase/orders/{rfq['id']}/create-receipt",
        headers=receiver["headers"],
        json={},
    )
    assert receipt.status_code in (200, 201), receipt.text
    picking = client.get(
        f"/inventory/receipts/{receipt.json()['id']}", headers=receiver["headers"]
    ).json()
    line = picking["moves"][0]["move_lines"][0]
    edited = client.patch(
        f"/inventory/receipts/{picking['id']}/lines/{line['id']}",
        headers=receiver["headers"],
        json={"qty_done": qty_done},
    )
    assert edited.status_code == 200, edited.text
    validated = client.post(
        f"/inventory/receipts/{picking['id']}/validate",
        headers=receiver["headers"],
        json={"create_backorder": backorder},
    )
    assert validated.status_code == 200, validated.text
    return rfq, validated.json()


def test_a_part_receipt_with_a_backorder_stays_ordered_until_the_rest_arrives(
    client, receiver, approved
):
    _, result = _ordered_and_received(
        client, receiver, approved["id"], "3", backorder=True
    )
    body = _get(client, receiver["headers"], approved["id"])
    assert body["state"] == "ordered"
    assert Decimal(body["qty_received"]) == Decimal("3")

    backorder = result["backorder"]
    assert backorder is not None, "the shortfall should open a backorder"
    rest = client.post(
        f"/inventory/receipts/{backorder['id']}/validate",
        headers=receiver["headers"],
        json={},
    )
    assert rest.status_code == 200, rest.text
    body = _get(client, receiver["headers"], approved["id"])
    assert Decimal(body["qty_received"]) == Decimal("4")
    assert body["state"] == "delivered"


def test_a_part_receipt_with_the_rest_cancelled_closes_the_request_short(
    client, receiver, approved
):
    """Odoo left these Ordered for good (`qty_received >= product_qty` never
    holds once the rest is written off). Nothing more is coming, so the request
    is closed, and the thread says it closed short."""
    _ordered_and_received(client, receiver, approved["id"], "3", backorder=False)
    body = _get(client, receiver["headers"], approved["id"])
    assert body["state"] == "delivered"
    assert Decimal(body["qty_received"]) == Decimal("3")

    thread = client.get(
        f"/chatter/so.item_request/{approved['id']}/messages",
        headers=receiver["headers"],
    ).json()
    assert any("closed short" in (m["body"] or "") for m in thread)


def test_two_lines_of_one_product_each_follow_their_own_backorder(
    client, receiver, approver, requester, gloves
):
    """Two glove requests on one RFQ, both received short with a backorder.
    Inventory's backorder moves carry no PO line, so each must be matched to
    its own line by its shortfall — and only then is each request delivered."""
    six = _approve_new(client, requester, approver, gloves, quantity="6")
    five = _approve_new(client, requester, approver, gloves, quantity="5")
    rfq = client.post(
        f"{BASE}/item-requests/bulk/create-rfq",
        headers=receiver["headers"],
        json={"ids": [six["id"], five["id"]]},
    ).json()["orders"][0]
    assert (
        client.post(
            f"/purchase/orders/{rfq['id']}/confirm", headers=receiver["headers"]
        ).status_code
        == 200
    )
    receipt = client.post(
        f"/purchase/orders/{rfq['id']}/create-receipt",
        headers=receiver["headers"],
        json={},
    ).json()
    picking = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=receiver["headers"]
    ).json()
    assert len(picking["moves"]) == 2
    for move in picking["moves"]:
        line = move["move_lines"][0]
        # 6 → 4 arrive (2 short), 5 → 4 arrive (1 short)
        edited = client.patch(
            f"/inventory/receipts/{picking['id']}/lines/{line['id']}",
            headers=receiver["headers"],
            json={"qty_done": "4"},
        )
        assert edited.status_code == 200, edited.text
    validated = client.post(
        f"/inventory/receipts/{picking['id']}/validate",
        headers=receiver["headers"],
        json={"create_backorder": True},
    ).json()
    for request in (six, five):
        body = _get(client, receiver["headers"], request["id"])
        assert body["state"] == "ordered"
        assert Decimal(body["qty_received"]) == Decimal("4")

    rest = client.post(
        f"/inventory/receipts/{validated['backorder']['id']}/validate",
        headers=receiver["headers"],
        json={},
    )
    assert rest.status_code == 200, rest.text
    six_body = _get(client, receiver["headers"], six["id"])
    five_body = _get(client, receiver["headers"], five["id"])
    assert (six_body["state"], Decimal(six_body["qty_received"])) == (
        "delivered",
        Decimal("6"),
    )
    assert (five_body["state"], Decimal(five_body["qty_received"])) == (
        "delivered",
        Decimal("5"),
    )


def test_the_list_filters_to_the_requests_behind_one_order(
    client, buyer, approver, requester, gloves, other_vendor
):
    """What the panel on the purchase order page reads: this order's requests
    and nobody else's."""
    on_it = _approve_new(client, requester, approver, gloves)
    elsewhere = _approve_new(
        client,
        requester,
        approver,
        gloves,
        vendor_id=str(other_vendor.id),
        unit_price="11",
    )
    rfqs = client.post(
        f"{BASE}/item-requests/bulk/create-rfq",
        headers=buyer["headers"],
        json={"ids": [on_it["id"], elsewhere["id"]]},
    ).json()["orders"]
    assert len(rfqs) == 2
    order = next(o for o in rfqs if on_it["name"] in o["request_names"])

    response = client.get(
        f"{BASE}/item-requests",
        headers=buyer["headers"],
        params={"purchase_order_id": order["id"], "all": "true"},
    )
    assert response.status_code == 200, response.text
    names = [row["name"] for row in response.json()["items"]]
    assert names == [on_it["name"]]


def test_goods_sent_back_to_the_vendor_no_longer_count_for_the_request(
    client, receiver, approved
):
    """3 of 4 in, the rest on a backorder; 1 of the 3 goes back. The request
    reads 2 received and stays Ordered: the return line carries the PO line
    and counts against it (2026-10-20)."""
    _, result = _ordered_and_received(
        client, receiver, approved["id"], "3", backorder=True
    )
    receipt_id = result["picking"]["id"]
    made = client.post(
        f"/inventory/receipts/{receipt_id}/return",
        headers=receiver["headers"],
        json={},
    )
    assert made.status_code == 201, made.text
    back = made.json()
    line = back["moves"][0]["move_lines"][0]
    assert (
        client.patch(
            f"/inventory/deliveries/{back['id']}/lines/{line['id']}",
            headers=receiver["headers"],
            json={"qty_done": "1"},
        ).status_code
        == 200
    )
    done = client.post(
        f"/inventory/deliveries/{back['id']}/validate",
        headers=receiver["headers"],
        json={"create_backorder": False},
    )
    assert done.status_code == 200, done.text

    body = _get(client, receiver["headers"], approved["id"])
    assert Decimal(body["qty_received"]) == Decimal("2")
    assert body["state"] == "ordered"
