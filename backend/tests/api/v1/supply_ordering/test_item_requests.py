"""The item request lifecycle: prefill, approve/reject, edit gates, archive,
delete, the list and its summary.

Every negative assertion here is a rule Odoo left to button visibility.
"""

from datetime import date, timedelta
from decimal import Decimal

from api.v1.supply_ordering.models import ItemRequest, ItemRequestState

from .conftest import BASE, create_request, make_product, next_week


def _get(client, headers, request_id):
    response = client.get(f"{BASE}/item-requests/{request_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _lock(db, request_id, state=ItemRequestState.on_po):
    """Put a request on a real purchase order, the way the buyer would: approve
    it in place, raise the RFQ through the purchase link, and confirm the order
    when the test needs `ordered`. A state set by hand with no line behind it
    is exactly what `sync_from_purchase` repairs, so it cannot stand in."""
    from api.v1.purchase import services as purchase_services
    from api.v1.supply_ordering.purchase_link import create_rfqs

    req = db.query(ItemRequest).filter(ItemRequest.id == request_id).one()
    req.state = ItemRequestState.approved
    db.commit()
    result = create_rfqs(db, company_id=req.company_id, actor_id=None, ids=[req.id])
    assert result.orders, result.skipped
    if state == ItemRequestState.ordered:
        purchase_services.confirm_purchase_order(
            db, req.company_id, result.orders[0].id
        )
    db.expire_all()


# ── Create and prefill ───────────────────────────────────────────────────────


def test_create_prefills_vendor_price_and_code_from_the_supplier(
    client, requester, gloves, vendor
):
    body = create_request(client, requester["headers"], gloves)
    assert body["name"].startswith("IR")
    assert body["state"] == "submitted"
    assert body["state_label"] == "Submitted"
    assert body["requester_id"] == str(requester["user_id"])
    assert body["vendor_id"] == str(vendor.id)
    assert body["vendor_name"] == "VWR International"
    assert Decimal(body["unit_price"]) == Decimal("12.50")
    assert body["product_code"] == "VWR-GLV-M"
    assert Decimal(body["calculated_total"]) == Decimal("50.00")
    assert body["product_name"] == "Nitrile gloves, medium"


def test_request_numbers_are_sequential_within_the_tenant(client, requester, gloves):
    first = create_request(client, requester["headers"], gloves)
    second = create_request(client, requester["headers"], gloves)
    assert first["name"] != second["name"]
    assert int(second["name"][2:]) == int(first["name"][2:]) + 1


def test_explicit_vendor_and_price_override_the_prefill(
    client, requester, gloves, other_vendor
):
    body = create_request(
        client,
        requester["headers"],
        gloves,
        vendor_id=str(other_vendor.id),
        unit_price="9.99",
        product_code="FS-1",
    )
    assert body["vendor_id"] == str(other_vendor.id)
    assert Decimal(body["unit_price"]) == Decimal("9.99")
    assert body["product_code"] == "FS-1"


def test_zero_price_is_allowed_only_when_sent_explicitly(
    client, requester, unsourced_product, other_vendor
):
    body = create_request(
        client,
        requester["headers"],
        unsourced_product,
        vendor_id=str(other_vendor.id),
        unit_price="0",
    )
    assert Decimal(body["unit_price"]) == Decimal("0")


def test_unsourced_product_without_a_vendor_is_refused(
    client, requester, unsourced_product
):
    response = client.post(
        f"{BASE}/item-requests",
        headers=requester["headers"],
        json={
            "product_id": str(unsourced_product.id),
            "quantity": "1",
            "date_needed": next_week(),
        },
    )
    assert response.status_code == 422, response.text
    assert "No supplier" in response.json()["message"]


def test_vendor_without_a_price_on_file_needs_a_price(
    client, requester, unsourced_product, other_vendor
):
    response = client.post(
        f"{BASE}/item-requests",
        headers=requester["headers"],
        json={
            "product_id": str(unsourced_product.id),
            "quantity": "1",
            "date_needed": next_week(),
            "vendor_id": str(other_vendor.id),
        },
    )
    assert response.status_code == 422, response.text
    assert "Unit price is required" in response.json()["message"]


def test_non_purchasable_product_is_refused(client, db, so_company, requester, vendor):
    product = make_product(
        db, so_company.id, name="Internal service", purchase_ok=False
    )
    response = client.post(
        f"{BASE}/item-requests",
        headers=requester["headers"],
        json={
            "product_id": str(product.id),
            "quantity": "1",
            "date_needed": next_week(),
            "vendor_id": str(vendor.id),
            "unit_price": "1",
        },
    )
    assert response.status_code == 422, response.text
    assert "not marked as purchasable" in response.json()["message"]


def test_date_needed_in_the_past_is_refused(client, requester, gloves):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    response = client.post(
        f"{BASE}/item-requests",
        headers=requester["headers"],
        json={"product_id": str(gloves.id), "quantity": "1", "date_needed": yesterday},
    )
    assert response.status_code == 422, response.text


def test_quantity_must_be_positive(client, requester, gloves):
    response = client.post(
        f"{BASE}/item-requests",
        headers=requester["headers"],
        json={
            "product_id": str(gloves.id),
            "quantity": "0",
            "date_needed": next_week(),
        },
    )
    assert response.status_code == 422, response.text


def test_prefill_endpoint_reports_whether_a_supplier_exists(
    client, requester, gloves, unsourced_product, vendor
):
    response = client.get(
        f"{BASE}/item-requests/prefill",
        headers=requester["headers"],
        params={"product_id": str(gloves.id), "quantity": "2"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_supplier"] is True
    assert body["vendor_id"] == str(vendor.id)
    assert Decimal(body["unit_price"]) == Decimal("12.50")
    assert body["product_code"] == "VWR-GLV-M"

    response = client.get(
        f"{BASE}/item-requests/prefill",
        headers=requester["headers"],
        params={"product_id": str(unsourced_product.id)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_supplier"] is False
    assert body["vendor_id"] is None
    assert body["unit_price"] is None


def test_requester_follows_their_own_request(client, requester, item_request):
    response = client.get(
        f"/chatter/so.item_request/{item_request['id']}/followers",
        headers=requester["headers"],
    )
    assert response.status_code == 200, response.text
    assert str(requester["user_id"]) in [f["user_id"] for f in response.json()]


# ── Approve / reject ─────────────────────────────────────────────────────────


def test_approve_records_who_and_when_and_notifies_the_requester(
    client, approver, requester, item_request
):
    response = client.post(
        f"{BASE}/item-requests/{item_request['id']}/approve",
        headers=approver["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "approved"
    assert body["approved_by_id"] == str(approver["user_id"])
    assert body["approved_at"] is not None
    assert body["rejected_by_id"] is None

    thread = client.get(
        f"/chatter/so.item_request/{item_request['id']}/messages",
        headers=requester["headers"],
    )
    assert thread.status_code == 200, thread.text
    notes = [m for m in thread.json() if m["message_type"] == "note"]
    assert notes, "approval should post a note on the thread"
    assert "approved" in notes[0]["body"]
    assert item_request["name"] in notes[0]["body"]


def test_approving_twice_is_refused(client, approver, item_request):
    url = f"{BASE}/item-requests/{item_request['id']}/approve"
    assert client.post(url, headers=approver["headers"]).status_code == 200
    response = client.post(url, headers=approver["headers"])
    assert response.status_code == 409, response.text


def test_reject_then_approve_again_clears_the_rejection(client, approver, item_request):
    rid = item_request["id"]
    response = client.post(
        f"{BASE}/item-requests/{rid}/reject",
        headers=approver["headers"],
        json={"reason": "Wrong size — we stock large."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "rejected"
    assert body["rejected_by_id"] == str(approver["user_id"])

    thread = client.get(
        f"/chatter/so.item_request/{rid}/messages", headers=approver["headers"]
    ).json()
    assert any("Wrong size" in (m["body"] or "") for m in thread)

    response = client.post(
        f"{BASE}/item-requests/{rid}/approve", headers=approver["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "approved"
    assert body["rejected_by_id"] is None
    assert body["rejected_at"] is None


def test_rejecting_an_approved_request_clears_the_approval(
    client, approver, item_request
):
    rid = item_request["id"]
    client.post(f"{BASE}/item-requests/{rid}/approve", headers=approver["headers"])
    response = client.post(
        f"{BASE}/item-requests/{rid}/reject", headers=approver["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "rejected"
    assert body["approved_by_id"] is None


def test_a_request_on_a_purchase_order_cannot_be_rejected(
    client, db, approver, item_request
):
    _lock(db, item_request["id"])
    response = client.post(
        f"{BASE}/item-requests/{item_request['id']}/reject",
        headers=approver["headers"],
    )
    assert response.status_code == 409, response.text


def test_bulk_approve_reports_the_rows_it_skipped(
    client, db, approver, requester, gloves
):
    first = create_request(client, requester["headers"], gloves)
    second = create_request(client, requester["headers"], gloves)
    _lock(db, second["id"])
    response = client.post(
        f"{BASE}/item-requests/bulk/approve",
        headers=approver["headers"],
        json={"ids": [first["id"], second["id"]]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["done"] == 1
    assert [s["name"] for s in body["skipped"]] == [second["name"]]
    assert _get(client, approver["headers"], first["id"])["state"] == "approved"


# ── Edit gates ───────────────────────────────────────────────────────────────


def test_requester_may_edit_their_own_submitted_request(
    client, requester, item_request
):
    response = client.patch(
        f"{BASE}/item-requests/{item_request['id']}",
        headers=requester["headers"],
        json={"quantity": "6", "comments": "<p>Powder-free please</p>"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert Decimal(body["quantity"]) == Decimal("6")
    assert Decimal(body["calculated_total"]) == Decimal("75.00")
    assert body["comments"] == "<p>Powder-free please</p>"


def test_another_requester_may_not_edit_it(client, second_requester, item_request):
    response = client.patch(
        f"{BASE}/item-requests/{item_request['id']}",
        headers=second_requester["headers"],
        json={"quantity": "6"},
    )
    assert response.status_code == 403, response.text


def test_requester_may_not_edit_once_approved_but_an_approver_may(
    client, approver, requester, item_request
):
    rid = item_request["id"]
    client.post(f"{BASE}/item-requests/{rid}/approve", headers=approver["headers"])

    response = client.patch(
        f"{BASE}/item-requests/{rid}",
        headers=requester["headers"],
        json={"quantity": "6"},
    )
    assert response.status_code == 403, response.text
    assert "approved" in response.json()["message"]

    response = client.patch(
        f"{BASE}/item-requests/{rid}",
        headers=approver["headers"],
        json={"quantity": "6"},
    )
    assert response.status_code == 200, response.text
    assert Decimal(response.json()["quantity"]) == Decimal("6")


def test_nobody_edits_a_request_that_is_on_a_purchase_order(
    client, db, admin, item_request
):
    _lock(db, item_request["id"])
    response = client.patch(
        f"{BASE}/item-requests/{item_request['id']}",
        headers=admin["headers"],
        json={"quantity": "6"},
    )
    assert response.status_code == 409, response.text
    body = _get(client, admin["headers"], item_request["id"])
    assert body["can_edit"] is False
    assert body["can_delete"] is False


def test_changing_the_vendor_re_prefills_the_price(
    client, db, so_company, requester, gloves, vendor, other_vendor
):
    from api.v1.products.models import ProductSupplier

    db.add(
        ProductSupplier(
            company_id=so_company.id,
            partner_id=other_vendor.id,
            product_tmpl_id=gloves.product_tmpl_id,
            price=Decimal("14.00"),
            product_code="FS-GLV",
            min_qty=Decimal("0"),
            sequence=2,
        )
    )
    db.commit()
    body = create_request(client, requester["headers"], gloves)
    assert body["vendor_id"] == str(vendor.id), "cheapest supplier wins"

    response = client.patch(
        f"{BASE}/item-requests/{body['id']}",
        headers=requester["headers"],
        json={"vendor_id": str(other_vendor.id)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert Decimal(body["unit_price"]) == Decimal("14.00")
    assert body["product_code"] == "FS-GLV"


def test_only_a_manager_sets_auto_create_po(
    client, requester, approver, manager, gloves, item_request
):
    """Odoo drew "Auto Create PO upon Approval" for its Manager group only, so
    an Approver who is not also a Manager may not set it either, though the
    approver may edit the rest of the request."""
    url = f"{BASE}/item-requests/{item_request['id']}"
    for who in (requester, approver):
        response = client.patch(
            url, headers=who["headers"], json={"auto_create_po": True}
        )
        assert response.status_code == 403, response.text
    own = create_request(client, manager["headers"], gloves)
    response = client.patch(
        f"{BASE}/item-requests/{own['id']}",
        headers=manager["headers"],
        json={"auto_create_po": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["auto_create_po"] is True


def test_a_new_request_asks_for_the_po_on_approval_only_from_a_manager(
    client, requester, manager, gloves
):
    """The form hides the switch, but the API took it from anyone on create."""
    payload = {
        "product_id": str(gloves.id),
        "quantity": "4",
        "date_needed": next_week(),
        "auto_create_po": True,
    }
    response = client.post(
        f"{BASE}/item-requests", headers=requester["headers"], json=payload
    )
    assert response.status_code == 403, response.text
    body = create_request(client, manager["headers"], gloves, auto_create_po=True)
    assert body["auto_create_po"] is True


def test_a_requester_saves_a_correction_that_resends_the_unchanged_flag(
    client, requester, item_request
):
    """The edit form sends every field back, auto_create_po included (false,
    untouched). The walkthrough's dry-run as a real Supply User found that
    refused with "Only an approver may set…": a requester could not correct
    their own quantity. Only a change to the flag needs the Manager's right."""
    response = client.patch(
        f"{BASE}/item-requests/{item_request['id']}",
        headers=requester["headers"],
        json={"quantity": "5", "auto_create_po": False},
    )
    assert response.status_code == 200, response.text
    assert Decimal(response.json()["quantity"]) == Decimal("5")


def test_can_flags_follow_the_role(client, requester, approver, item_request):
    mine = _get(client, requester["headers"], item_request["id"])
    assert mine["can_edit"] is True
    assert mine["can_approve"] is False
    assert mine["can_archive"] is False

    theirs = _get(client, approver["headers"], item_request["id"])
    assert theirs["can_edit"] is True
    assert theirs["can_approve"] is True
    assert theirs["can_reject"] is True
    assert theirs["can_delete"] is False


# ── Archive and delete ───────────────────────────────────────────────────────


def test_archive_hides_a_request_from_the_default_list_only(
    client, manager, requester, gloves
):
    body = create_request(client, requester["headers"], gloves)
    rid = body["id"]
    response = client.post(
        f"{BASE}/item-requests/{rid}/archive", headers=manager["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False

    live = client.get(f"{BASE}/item-requests", headers=manager["headers"]).json()
    assert rid not in [r["id"] for r in live["items"]]

    archived = client.get(
        f"{BASE}/item-requests", headers=manager["headers"], params={"active": "false"}
    ).json()
    assert rid in [r["id"] for r in archived["items"]]

    both = client.get(
        f"{BASE}/item-requests", headers=manager["headers"], params={"all": "true"}
    ).json()
    assert rid in [r["id"] for r in both["items"]]

    response = client.post(
        f"{BASE}/item-requests/{rid}/unarchive", headers=manager["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is True


def test_admin_deletes_a_submitted_request_but_not_one_on_a_po(
    client, db, admin, requester, gloves
):
    first = create_request(client, requester["headers"], gloves)
    second = create_request(client, requester["headers"], gloves)
    _lock(db, second["id"])

    response = client.delete(
        f"{BASE}/item-requests/{first['id']}", headers=admin["headers"]
    )
    assert response.status_code == 204, response.text
    assert (
        client.get(
            f"{BASE}/item-requests/{first['id']}", headers=admin["headers"]
        ).status_code
        == 404
    )

    response = client.delete(
        f"{BASE}/item-requests/{second['id']}", headers=admin["headers"]
    )
    assert response.status_code == 409, response.text


# ── List and summary ─────────────────────────────────────────────────────────


def test_list_filters_by_state_and_excludes_the_rest(
    client, approver, requester, gloves
):
    approved = create_request(client, requester["headers"], gloves)
    submitted = create_request(client, requester["headers"], gloves)
    client.post(
        f"{BASE}/item-requests/{approved['id']}/approve", headers=approver["headers"]
    )

    response = client.get(
        f"{BASE}/item-requests",
        headers=approver["headers"],
        params={"state": "approved"},
    )
    assert response.status_code == 200, response.text
    ids = [r["id"] for r in response.json()["items"]]
    assert approved["id"] in ids
    assert submitted["id"] not in ids


def test_list_searches_product_vendor_and_number(
    client, db, so_company, requester, gloves, other_vendor
):
    divider = make_product(
        db,
        so_company.id,
        name="Cage divider",
        supplier=(other_vendor, "3.00", "FS-DIV"),
    )
    gloves_request = create_request(client, requester["headers"], gloves)
    divider_request = create_request(client, requester["headers"], divider)

    for q, expected, excluded in (
        ("glove", gloves_request, divider_request),
        ("Fisher", divider_request, gloves_request),
        (divider_request["name"], divider_request, gloves_request),
    ):
        ids = [
            r["id"]
            for r in client.get(
                f"{BASE}/item-requests", headers=requester["headers"], params={"q": q}
            ).json()["items"]
        ]
        assert expected["id"] in ids, q
        assert excluded["id"] not in ids, q


def test_mine_shows_only_my_requests(client, requester, second_requester, gloves):
    mine = create_request(client, requester["headers"], gloves)
    theirs = create_request(client, second_requester["headers"], gloves)
    response = client.get(
        f"{BASE}/item-requests", headers=requester["headers"], params={"mine": "true"}
    )
    ids = [r["id"] for r in response.json()["items"]]
    assert mine["id"] in ids
    assert theirs["id"] not in ids


def test_summary_counts_every_state_and_adds_up(client, approver, requester, gloves):
    a = create_request(client, requester["headers"], gloves)
    create_request(client, requester["headers"], gloves)
    client.post(f"{BASE}/item-requests/{a['id']}/approve", headers=approver["headers"])

    response = client.get(f"{BASE}/item-requests/summary", headers=approver["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["counts"]) == {
        "submitted",
        "approved",
        "on_po",
        "ordered",
        "to_issue",
        "delivered",
        "rejected",
    }
    assert body["counts"]["approved"] == 1
    assert body["counts"]["submitted"] == 1
    assert body["total"] == 2


# ── Thread ───────────────────────────────────────────────────────────────────


def _tracked(client, headers, request_id):
    """Every tracked change on the request's thread, as {field: [(old, new)]}."""
    thread = client.get(
        f"/chatter/so.item_request/{request_id}/messages", headers=headers
    )
    assert thread.status_code == 200, thread.text
    changes: dict[str, list[tuple]] = {}
    for message in thread.json():
        for tv in message.get("tracking_values") or []:
            changes.setdefault(tv["field_name"], []).append(
                (tv["old_value"], tv["new_value"])
            )
    return changes


def test_thread_shows_field_changes_in_words(
    client, approver, item_request, other_vendor
):
    """Chatter's generic tracker printed "4.000000 → 5", `submitted → approved`
    and a vendor change as two raw IDs. The thread must read as people write."""
    rid = item_request["id"]
    response = client.patch(
        f"{BASE}/item-requests/{rid}",
        headers=approver["headers"],
        json={
            "quantity": "5",
            "vendor_id": str(other_vendor.id),
            "unit_price": "13",
            "date_needed": "2031-11-13",
        },
    )
    assert response.status_code == 200, response.text
    approved = client.post(
        f"{BASE}/item-requests/{rid}/approve", headers=approver["headers"]
    )
    assert approved.status_code == 200, approved.text

    changes = _tracked(client, approver["headers"], rid)
    assert changes, "edits should be tracked on the thread"
    assert changes["quantity"] == [("4", "5")]
    assert changes["vendor_id"] == [("VWR International", "Fisher Scientific")]
    assert changes["unit_price"] == [("12.50", "13.00")]
    assert changes["date_needed"][0][1] == "Nov 13, 2031"
    assert ("Submitted", "Approved") in changes["state"]
