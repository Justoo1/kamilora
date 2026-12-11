"""Stock first: an item request is issued from Inventory, and only what the
shelves cannot cover is bought (stock_link.py, Nii 2026-10-19).

Driven through the real routes of all three apps — Supply Ordering approves
and orders, Purchase confirms and receives, Inventory hands over — because
the point is that the three agree: what the request reads, what the shelf
holds and what the purchase order buys.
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
from api.v1.inventory.services import get_available_quantity, get_default_warehouse
from api.v1.purchase.models import PurchaseOrder, PurchaseOrderLine
from api.v1.supply_ordering.models import ItemRequest

from .conftest import (
    BASE,
    MANAGER,
    _login,
    _make_role_user,
    create_request,
    make_product,
)


@pytest.fixture
def warehouse(db, so_company):
    from api.v1.inventory.seed import _seed_for_company, _seed_shared_locations

    _seed_shared_locations(db)
    _seed_for_company(db, so_company.id)
    db.commit()
    return get_default_warehouse(db, so_company.id)


@pytest.fixture
def shelf(db, warehouse):
    return db.get(StockLocation, warehouse.lot_stock_id)


@pytest.fixture
def stocked(db, so_company, vendor, warehouse):
    """Gloves the warehouse keeps, with VWR's price on file."""
    variant = make_product(
        db,
        so_company.id,
        name=f"Nitrile gloves, stocked {uuid.uuid4().hex[:4]}",
        supplier=(vendor, "12.50", "VWR-GLV-S"),
    )
    variant.template.is_storable = True
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def hand(client, db, so_company, warehouse):
    """Approves, orders, confirms, receives and hands over: the rights the
    whole chain needs across the three apps."""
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
    return {"headers": _login(client, creds), **creds}


def _on_shelf(db, product, shelf, qty):
    from api.v1.inventory.services import update_available_quantity

    update_available_quantity(db, product, shelf, Decimal(str(qty)))
    db.commit()


def _free(db, product, shelf) -> Decimal:
    db.expire_all()
    return get_available_quantity(db, product, shelf)


def _get(client, headers, request_id):
    response = client.get(f"{BASE}/item-requests/{request_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _approve(client, headers, request_id, rest=None):
    """Approve; `rest` is the approver's choice when the shelf is short."""
    response = client.post(
        f"{BASE}/item-requests/{request_id}/approve",
        headers=headers,
        json={"rest": rest} if rest else None,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _raised_and_approved(client, requester, hand, product, qty, rest=None, **overrides):
    body = create_request(
        client, requester["headers"], product, quantity=str(qty), **overrides
    )
    return _approve(client, hand["headers"], body["id"], rest)


def _state_in_db(db, request_id) -> str:
    """Read straight from the table, so no Supply Ordering read has synced it:
    proves Inventory's callback moved the request."""
    db.expire_all()
    return db.get(ItemRequest, uuid.UUID(request_id)).state.value


def _thread(client, headers, request_id):
    response = client.get(
        f"/chatter/so.item_request/{request_id}/messages", headers=headers
    )
    assert response.status_code == 200, response.text
    return " | ".join(m.get("body") or "" for m in response.json())


def _ordered_and_received(client, hand, request_id):
    """Confirm the request's RFQ and receive it in full — raising the RFQ
    first if the approval did not."""
    current = _get(client, hand["headers"], request_id)
    if current["purchase_order_id"]:
        order = {
            "id": current["purchase_order_id"],
            "name": current["purchase_order_name"],
        }
    else:
        rfq = client.post(
            f"{BASE}/item-requests/{request_id}/create-rfq", headers=hand["headers"]
        )
        assert rfq.status_code == 200, rfq.text
        order = rfq.json()["orders"][0]
    confirmed = client.post(
        f"/purchase/orders/{order['id']}/confirm", headers=hand["headers"]
    )
    assert confirmed.status_code == 200, confirmed.text
    receipt = client.post(
        f"/purchase/orders/{order['id']}/create-receipt",
        headers=hand["headers"],
        json={},
    )
    assert receipt.status_code in (200, 201), receipt.text
    validated = client.post(
        f"/inventory/receipts/{receipt.json()['id']}/validate",
        headers=hand["headers"],
        json={},
    )
    assert validated.status_code == 200, validated.text
    return order


def _hand_over(client, hand, picking_id, **body):
    response = client.post(
        f"/inventory/deliveries/{picking_id}/validate",
        headers=hand["headers"],
        json=body,
    )
    assert response.status_code == 200, response.text
    return response.json()


# ── The shelf covers it ───────────────────────────────────────────────────────


def test_a_request_the_shelf_covers_is_held_and_ready_to_issue(
    client, db, so_company, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 4)

    assert approved["state"] == "to_issue"
    assert approved["state_label"] == "Ready to Issue"
    assert Decimal(approved["qty_from_stock"]) == Decimal("4")
    assert Decimal(approved["qty_to_order"]) == Decimal("0")
    assert Decimal(approved["qty_held"]) == Decimal("4")
    assert approved["issue_picking_name"].startswith("WH/OUT/")
    assert approved["can_order"] is False
    assert _free(db, stocked, shelf) == Decimal("6")

    issue = db.get(StockPicking, uuid.UUID(approved["issue_picking_id"]))
    assert issue.origin == approved["name"]
    assert issue.partner_id is None
    assert issue.location_dest.usage == LocationUsage.consumption
    assert issue.state == PickingState.confirmed

    assert (
        f"All 4 held in stock on {approved['issue_picking_name']}; ready to issue."
        in _thread(client, hand["headers"], approved["id"])
    )


def test_po_on_approval_buys_nothing_the_shelf_covers(
    client, db, so_company, hand, stocked, shelf
):
    from .conftest import _role

    manager = _role(client, db, so_company, MANAGER)
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(
        client, manager, hand, stocked, 4, auto_create_po=True
    )

    assert approved["state"] == "to_issue"
    assert approved["purchase_order_id"] is None
    assert (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.company_id == so_company.id)
        .count()
        == 0
    )


def test_handing_the_goods_over_closes_the_request(
    client, db, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 4)

    _hand_over(client, hand, approved["issue_picking_id"])

    assert _state_in_db(db, approved["id"]) == "delivered"
    body = _get(client, hand["headers"], approved["id"])
    assert Decimal(body["qty_issued"]) == Decimal("4")
    db.expire_all()
    assert get_available_quantity(db, stocked, shelf) == Decimal("6")


def test_an_issue_written_off_in_part_closes_the_request_short(
    client, db, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 4)
    picking_id = approved["issue_picking_id"]
    picking = client.get(
        f"/inventory/deliveries/{picking_id}", headers=hand["headers"]
    ).json()
    line = picking["moves"][0]["move_lines"][0]
    edited = client.patch(
        f"/inventory/deliveries/{picking_id}/lines/{line['id']}",
        headers=hand["headers"],
        json={"qty_done": "3"},
    )
    assert edited.status_code == 200, edited.text

    _hand_over(client, hand, picking_id, create_backorder=False)

    body = _get(client, hand["headers"], approved["id"])
    assert body["state"] == "delivered"
    assert Decimal(body["qty_issued"]) == Decimal("3")
    assert "closed short: 3 of 4 issued" in _thread(
        client, hand["headers"], approved["id"]
    )


# ── The shelf covers part of it: the approver chooses (Nii, 2026-10-20) ───────


def test_a_short_shelf_asks_before_anything_is_approved(
    client, db, so_company, requester, hand, stocked, shelf
):
    """No choice sent: refused with the figures, and nothing changes — no
    approval, no issue, nothing held."""
    _on_shelf(db, stocked, shelf, 3)
    body = create_request(client, requester["headers"], stocked, quantity="10")

    refused = client.post(
        f"{BASE}/item-requests/{body['id']}/approve", headers=hand["headers"]
    )
    assert refused.status_code == 409, refused.text
    error = refused.json()
    assert error["code"] == "stock_short"
    assert error["message"] == (
        f"Only 3 of 10 in stock for {body['name']}. Choose whether to order the rest."
    )
    assert Decimal(error["details"]["held"]) == Decimal("3")
    assert Decimal(error["details"]["quantity"]) == Decimal("10")
    assert error["details"]["can_order"] is True
    assert error["details"]["product_name"] == stocked.template.name
    assert error["details"]["vendor_name"] == body["vendor_name"]
    assert body["vendor_name"]

    after = _get(client, hand["headers"], body["id"])
    assert after["state"] == "submitted"
    assert after["issue_picking_id"] is None
    assert _free(db, stocked, shelf) == Decimal("3")
    assert (
        db.query(StockPicking).filter(StockPicking.company_id == so_company.id).count()
        == 0
    )


def test_issue_what_is_there_and_order_the_rest(
    client, db, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 3)
    approved = _raised_and_approved(client, requester, hand, stocked, 10, rest="order")

    assert approved["state"] == "on_po"
    assert Decimal(approved["qty_from_stock"]) == Decimal("3")
    assert Decimal(approved["qty_to_order"]) == Decimal("7")
    assert Decimal(approved["qty_held"]) == Decimal("3")
    thread = _thread(client, hand["headers"], approved["id"])
    assert f"3 held in stock on {approved['issue_picking_name']}; 7 to order." in thread
    order_name = approved["purchase_order_name"]
    assert f"is on RFQ {order_name} for 7 (3 from stock)" in thread

    order = _ordered_and_received(client, hand, approved["id"])
    line = db.query(PurchaseOrderLine).filter_by(order_id=uuid.UUID(order["id"])).one()
    assert Decimal(str(line.product_qty)) == Decimal("7")

    # The receipt's callback held the 7 for this request at once.
    assert _state_in_db(db, approved["id"]) == "to_issue"
    assert _free(db, stocked, shelf) == Decimal("0")
    body = _get(client, hand["headers"], approved["id"])
    assert Decimal(body["qty_held"]) == Decimal("10")

    _hand_over(client, hand, body["issue_picking_id"])
    assert _get(client, hand["headers"], approved["id"])["state"] == "delivered"


def test_issue_only_what_is_in_stock(client, db, requester, hand, stocked, shelf):
    """Nothing is bought; the issue asks for the 3 it holds, so the warehouse
    is never asked about a backorder, and the request closes as approved."""
    _on_shelf(db, stocked, shelf, 3)
    approved = _raised_and_approved(
        client, requester, hand, stocked, 10, rest="stock_only"
    )

    assert approved["state"] == "to_issue"
    assert approved["stock_only"] is True
    assert Decimal(approved["qty_to_order"]) == Decimal("0")
    assert approved["can_order"] is False
    assert approved["purchase_order_id"] is None
    issue = db.get(StockPicking, uuid.UUID(approved["issue_picking_id"]))
    assert [Decimal(str(m.product_uom_qty)) for m in issue.moves] == [Decimal("3")]
    assert (
        f"3 held in stock on {approved['issue_picking_name']}; the other 7 are not "
        "ordered." in _thread(client, hand["headers"], approved["id"])
    )

    refused = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=hand["headers"]
    ).json()
    assert refused["orders"] == []

    _hand_over(client, hand, approved["issue_picking_id"])
    closed = _get(client, hand["headers"], approved["id"])
    assert closed["state"] == "delivered"
    assert (
        f"{approved['name']} issued on {approved['issue_picking_name']}: 3 of 10, "
        "as approved." in _thread(client, hand["headers"], approved["id"])
    )


def test_issue_only_with_nothing_on_the_shelf_is_refused(
    client, db, requester, hand, stocked, shelf
):
    body = create_request(client, requester["headers"], stocked, quantity="4")
    refused = client.post(
        f"{BASE}/item-requests/{body['id']}/approve",
        headers=hand["headers"],
        json={"rest": "stock_only"},
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["message"] == (
        f"Nothing is in stock for {body['name']}; order it instead."
    )
    assert _get(client, hand["headers"], body["id"])["state"] == "submitted"


def test_po_on_approval_orders_the_rest_without_asking(
    client, db, so_company, hand, stocked, shelf
):
    from .conftest import _role

    manager = _role(client, db, so_company, MANAGER)
    _on_shelf(db, stocked, shelf, 3)
    approved = _raised_and_approved(
        client, manager, hand, stocked, 10, auto_create_po=True
    )
    assert approved["state"] == "on_po"
    assert Decimal(approved["qty_held"]) == Decimal("3")
    line = db.get(PurchaseOrderLine, uuid.UUID(approved["purchase_order_line_id"]))
    assert Decimal(str(line.product_qty)) == Decimal("7")


def test_approving_several_names_the_short_ones_then_takes_one_choice(
    client, db, requester, hand, stocked, shelf
):
    """Approve (n): the covered one is approved, the short one comes back with
    its figures; the choice then applies to it."""
    _on_shelf(db, stocked, shelf, 6)
    covered = create_request(client, requester["headers"], stocked, quantity="2")
    short = create_request(client, requester["headers"], stocked, quantity="10")

    first = client.post(
        f"{BASE}/item-requests/bulk/approve",
        headers=hand["headers"],
        json={"ids": [covered["id"], short["id"]]},
    ).json()
    assert first["done"] == 1
    assert [(s["name"], s["code"]) for s in first["skipped"]] == [
        (short["name"], "stock_short")
    ]
    assert Decimal(first["skipped"][0]["held"]) == Decimal("4")
    assert Decimal(first["skipped"][0]["quantity"]) == Decimal("10")
    assert first["skipped"][0]["product_name"] == stocked.template.name
    assert first["skipped"][0]["vendor_name"] == short["vendor_name"]

    second = client.post(
        f"{BASE}/item-requests/bulk/approve",
        headers=hand["headers"],
        json={"ids": [short["id"]], "rest": "stock_only"},
    ).json()
    assert second == {"done": 1, "skipped": []}
    after = _get(client, hand["headers"], short["id"])
    assert after["state"] == "to_issue"
    assert after["stock_only"] is True


def test_goods_bought_for_one_request_are_not_free_for_the_next(
    client, db, requester, second_requester, hand, stocked, shelf
):
    first = _raised_and_approved(client, requester, hand, stocked, 5, rest="order")
    assert Decimal(first["qty_from_stock"]) == Decimal("0")
    _ordered_and_received(client, hand, first["id"])

    second = create_request(client, second_requester["headers"], stocked, quantity="5")
    refused = client.post(
        f"{BASE}/item-requests/{second['id']}/approve", headers=hand["headers"]
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["message"].startswith("None of 5 in stock")
    assert _get(client, hand["headers"], first["id"])["state"] == "to_issue"


def test_stock_that_arrives_before_the_rfq_is_taken_instead_of_bought(
    client, db, so_company, requester, hand, stocked, shelf
):
    """Taken off its RFQ before it was sent, the request is approved with 4 to
    order; stock arriving meanwhile is used when it goes on an RFQ again."""
    approved = _raised_and_approved(client, requester, hand, stocked, 4, rest="order")
    detached = client.post(
        f"{BASE}/item-requests/{approved['id']}/detach", headers=hand["headers"]
    )
    assert detached.status_code == 200, detached.text
    assert detached.json()["state"] == "approved"

    _on_shelf(db, stocked, shelf, 4)
    result = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=hand["headers"]
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["orders"] == []
    assert body["skipped"] == []
    assert [r["name"] for r in body["from_stock"]] == [approved["name"]]
    assert _get(client, hand["headers"], approved["id"])["state"] == "to_issue"


# ── Changing course ───────────────────────────────────────────────────────────


def test_a_request_held_in_stock_cannot_be_edited(
    client, db, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 4)
    reason = (
        f"{approved['name']} has stock held on {approved['issue_picking_name']}; "
        "reject it to change it."
    )
    assert approved["can_edit"] is False
    assert approved["lock_reason"] == reason

    refused = client.patch(
        f"{BASE}/item-requests/{approved['id']}",
        headers=hand["headers"],
        json={"quantity": "6"},
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["message"] == reason


def test_rejecting_a_request_lets_its_stock_go(
    client, db, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 4)

    rejected = client.post(
        f"{BASE}/item-requests/{approved['id']}/reject",
        headers=hand["headers"],
        json={"reason": "Wrong size."},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["state"] == "rejected"
    assert rejected.json()["issue_picking_id"] is None
    assert _free(db, stocked, shelf) == Decimal("10")
    issue = db.get(StockPicking, uuid.UUID(approved["issue_picking_id"]))
    assert issue.state == PickingState.cancel

    # Approved again, it holds again.
    again = _approve(client, hand["headers"], approved["id"])
    assert again["state"] == "to_issue"
    assert again["issue_picking_id"] != approved["issue_picking_id"]


def test_a_request_issued_in_part_cannot_be_rejected(
    client, db, requester, hand, stocked, shelf
):
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 10)
    picking_id = approved["issue_picking_id"]
    picking = client.get(
        f"/inventory/deliveries/{picking_id}", headers=hand["headers"]
    ).json()
    line = picking["moves"][0]["move_lines"][0]
    assert (
        client.patch(
            f"/inventory/deliveries/{picking_id}/lines/{line['id']}",
            headers=hand["headers"],
            json={"qty_done": "4"},
        ).status_code
        == 200
    )
    _hand_over(client, hand, picking_id, create_backorder=True)

    refused = client.post(
        f"{BASE}/item-requests/{approved['id']}/reject",
        headers=hand["headers"],
        json={},
    )
    assert refused.status_code == 409, refused.text
    assert "issued in part" in refused.json()["message"]


def test_deleting_an_approved_request_lets_its_stock_go(
    client, db, so_company, requester, hand, stocked, shelf
):
    """Taken off its RFQ, the request is approved again with 3 held; deleting
    it gives them back."""
    from .conftest import _role

    deleter = _role(client, db, so_company, MANAGER)
    _on_shelf(db, stocked, shelf, 3)
    approved = _raised_and_approved(client, requester, hand, stocked, 10, rest="order")
    client.post(
        f"{BASE}/item-requests/{approved['id']}/detach", headers=hand["headers"]
    )
    assert _get(client, hand["headers"], approved["id"])["state"] == "approved"

    gone = client.delete(
        f"{BASE}/item-requests/{approved['id']}", headers=deleter["headers"]
    )
    assert gone.status_code == 204, gone.text
    assert _free(db, stocked, shelf) == Decimal("3")


def test_a_cancelled_issue_turns_stock_off_for_the_request(
    client, db, requester, hand, stocked, shelf
):
    """The shelf did not hold what the figures said: the request is bought
    rather than held against the same stock again."""
    _on_shelf(db, stocked, shelf, 10)
    approved = _raised_and_approved(client, requester, hand, stocked, 4)

    cancelled = client.post(
        f"/inventory/deliveries/{approved['issue_picking_id']}/cancel",
        headers=hand["headers"],
    )
    assert cancelled.status_code == 200, cancelled.text

    assert _state_in_db(db, approved["id"]) == "approved"
    body = _get(client, hand["headers"], approved["id"])
    assert body["issue_picking_id"] is None
    assert Decimal(body["qty_to_order"]) == Decimal("4")
    assert body["can_order"] is True

    order = client.post(
        f"{BASE}/item-requests/{approved['id']}/create-rfq", headers=hand["headers"]
    ).json()["orders"][0]
    line = db.query(PurchaseOrderLine).filter_by(order_id=uuid.UUID(order["id"])).one()
    assert Decimal(str(line.product_qty)) == Decimal("4")


# ── What does not take from stock, and what the screens read ─────────────────


def test_goods_bought_for_a_request_are_not_counted_as_coming_to_the_shelf(
    client, db, requester, hand, stocked, shelf
):
    """Inventory's Replenish counts what is on order before ordering more. The
    7 on this request's RFQ are held for it when they land, so they are not
    coming to the shelf a reordering rule watches (inventory/hooks.py)."""
    from api.v1.inventory.replenish import inbound_by_product_location

    _on_shelf(db, stocked, shelf, 3)
    approved = _raised_and_approved(client, requester, hand, stocked, 10, rest="order")
    assert approved["state"] == "on_po"

    assert inbound_by_product_location(db, stocked.company_id, {stocked.id}) == {}


def test_a_product_inventory_does_not_track_is_bought_as_before(
    client, db, requester, hand, gloves, warehouse
):
    approved = _raised_and_approved(client, requester, hand, gloves, 4)
    assert approved["state"] == "approved"
    assert approved["issue_picking_id"] is None
    assert Decimal(approved["qty_to_order"]) == Decimal("4")


def test_an_issue_for_no_study_is_for_internal_use_and_one_for_a_study_names_it(
    client, db, so_company, requester, hand, stocked, shelf
):
    from api.v1.study_radar.models import Study

    study = Study(
        company_id=so_company.id,
        study_number=f"S{uuid.uuid4().hex[:5].upper()}",
        title="Rat toxicology, 28 day",
    )
    db.add(study)
    db.commit()
    _on_shelf(db, stocked, shelf, 10)

    general = _raised_and_approved(client, requester, hand, stocked, 2)
    for_study = _raised_and_approved(
        client, requester, hand, stocked, 2, study_id=str(study.id)
    )

    rows = {
        r["id"]: r
        for r in client.get(
            f"/inventory/deliveries?q={general['name']}", headers=hand["headers"]
        ).json()["items"]
    }
    assert rows[general["issue_picking_id"]]["issued_for"] == "Internal use"
    issue = db.get(StockPicking, uuid.UUID(for_study["issue_picking_id"]))
    assert [m.study_id for m in issue.moves] == [study.id]
    assert issue.moves[0].location_dest.usage == LocationUsage.consumption


def test_the_detail_shows_what_is_in_stock_before_approval(
    client, db, requester, hand, stocked, gloves, shelf
):
    _on_shelf(db, stocked, shelf, 7)
    waiting = create_request(client, requester["headers"], stocked)
    assert Decimal(_get(client, hand["headers"], waiting["id"])["qty_in_stock"]) == 7

    untracked = create_request(client, requester["headers"], gloves)
    assert _get(client, hand["headers"], untracked["id"])["qty_in_stock"] is None


def test_a_study_counts_what_it_takes_from_stock_apart_from_what_it_buys(
    client, db, so_company, requester, hand, stocked, shelf
):
    from api.v1.study_radar.models import Study

    study = Study(
        company_id=so_company.id,
        study_number=f"S{uuid.uuid4().hex[:5].upper()}",
        title="Dog PK, single dose",
    )
    db.add(study)
    db.commit()
    _on_shelf(db, stocked, shelf, 3)
    _raised_and_approved(
        client, requester, hand, stocked, 10, rest="order", study_id=str(study.id)
    )

    summary = client.get(
        f"{BASE}/study-expenses/{study.id}", headers=hand["headers"]
    ).json()
    # 3 × 12.50 off the shelf, 7 × 12.50 on the RFQ the approval raised.
    assert Decimal(summary["from_stock"]) == Decimal("37.5")
    assert Decimal(summary["committed"]) == Decimal("87.5")
    assert Decimal(summary["requested"]) == Decimal("0")
    assert Decimal(summary["ordered"]) == Decimal("0")
