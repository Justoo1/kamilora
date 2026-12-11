"""Quotation outcomes — CRM rebuild, layer A, stage A1.

The sales team's pipeline is the quotation. These tests pin the rules the
rebuild gives it:

* Confirming is winning: it stamps ``won_at`` and sets probability 100.
* Probability follows the state (50 / 70 / 100 / 0), can be overtyped while
  the quotation is open, and is locked once it is closed.
* Mark Lost needs an open quotation and an active reason of this company;
  it records the reason, the date and the state it was lost from, and logs a
  note on the thread.
* Restore is manager-only and puts the quotation back where it was.
* Bulk Mark Lost is all-or-nothing.
* Lost reasons and tags are tenant-scoped configuration behind ``configure``.
"""

import uuid
from decimal import Decimal


def _create_order(client, headers, partner_id, **overrides):
    payload = {"partner_id": partner_id, "date_order": "2026-02-01", **overrides}
    r = client.post("/sales/orders", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _add_line(client, headers, order_id, **overrides):
    payload = {"description": "Tox study", "qty": "1", "price_unit": "5000.00"}
    payload.update(overrides)
    r = client.post(f"/sales/orders/{order_id}/lines", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _reason(client, headers, name=None):
    name = name or f"Reason {uuid.uuid4().hex[:6]}"
    r = client.post("/sales/lost-reasons", headers=headers, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _send(client, headers, order_id):
    r = client.post(f"/sales/orders/{order_id}/send", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _thread_bodies(client, headers, order_id):
    r = client.get(f"/chatter/sale_orders/{order_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    return [m["body"] or "" for m in r.json()]


# ── Won ───────────────────────────────────────────────────────────────────────


def test_confirm_is_won_and_stamps_the_date(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))
    assert order["won_at"] is None
    _add_line(client, sales_admin_headers, order["id"])

    r = client.post(f"/sales/orders/{order['id']}/confirm", headers=sales_admin_headers)
    assert r.status_code == 200, r.text
    won = r.json()
    assert won["state"] == "sale"
    assert won["won_at"] is not None
    assert Decimal(won["probability"]) == Decimal("100")

    # Set to Draft reopens it: the win is undone, not kept as history.
    r = client.post(
        f"/sales/orders/{order['id']}/reset-to-draft", headers=sales_admin_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["won_at"] is None
    assert Decimal(r.json()["probability"]) == Decimal("50")


# ── Probability ───────────────────────────────────────────────────────────────


def test_probability_follows_the_state_and_survives_a_resend(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))
    assert Decimal(order["probability"]) == Decimal("50")

    sent = _send(client, sales_admin_headers, order["id"])
    assert Decimal(sent["probability"]) == Decimal("70")

    # Overtyped while open…
    r = client.patch(
        f"/sales/orders/{order['id']}",
        headers=sales_admin_headers,
        json={"probability": "85"},
    )
    assert r.status_code == 200, r.text
    assert Decimal(r.json()["probability"]) == Decimal("85")

    # …and a second send (same state) must not knock it back to 70.
    resent = _send(client, sales_admin_headers, order["id"])
    assert Decimal(resent["probability"]) == Decimal("85")

    # Out of range is refused at the schema.
    r = client.patch(
        f"/sales/orders/{order['id']}",
        headers=sales_admin_headers,
        json={"probability": "101"},
    )
    assert r.status_code == 422


def test_probability_is_locked_once_the_quotation_is_closed(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))
    reason = _reason(client, sales_admin_headers)
    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": reason["id"]},
    )
    assert r.status_code == 200, r.text
    assert Decimal(r.json()["probability"]) == Decimal("0")

    # A lost quotation is not editable at all (state guard), and the
    # probability rule is what the message names.
    r = client.patch(
        f"/sales/orders/{order['id']}",
        headers=sales_admin_headers,
        json={"probability": "40"},
    )
    assert r.status_code == 422


# ── Lost ──────────────────────────────────────────────────────────────────────


def test_mark_lost_records_reason_date_origin_and_a_thread_note(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))
    _send(client, sales_admin_headers, order["id"])
    reason = _reason(client, sales_admin_headers, "Client went elsewhere")

    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": reason["id"], "note": "They chose KCAS directly."},
    )
    assert r.status_code == 200, r.text
    lost = r.json()
    assert lost["state"] == "lost"
    assert lost["lost_at"] is not None
    assert lost["won_at"] is None
    assert lost["lost_reason_id"] == reason["id"]
    assert lost["lost_reason_name"] == "Client went elsewhere"
    assert lost["lost_from_state"] == "sent"
    assert Decimal(lost["probability"]) == Decimal("0")

    bodies = _thread_bodies(client, sales_admin_headers, order["id"])
    assert any(
        "Client went elsewhere" in b and "They chose KCAS directly." in b
        for b in bodies
    ), bodies

    # The reason's usage count follows.
    reasons = client.get("/sales/lost-reasons", headers=sales_admin_headers).json()
    mine = next(x for x in reasons if x["id"] == reason["id"])
    assert mine["usage_count"] == 1


def test_only_an_open_quotation_can_be_marked_lost(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))
    _add_line(client, sales_admin_headers, order["id"])
    client.post(f"/sales/orders/{order['id']}/confirm", headers=sales_admin_headers)
    reason = _reason(client, sales_admin_headers)

    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": reason["id"]},
    )
    assert r.status_code == 422
    assert "Sales Order" in r.json()["message"]


def test_mark_lost_needs_an_active_reason_of_this_company(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    other_company_sales_admin_headers,
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))

    retired = _reason(client, sales_admin_headers)
    r = client.patch(
        f"/sales/lost-reasons/{retired['id']}",
        headers=sales_admin_headers,
        json={"is_active": False},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": retired["id"]},
    )
    assert r.status_code == 422
    assert "retired" in r.json()["message"]

    foreign = _reason(client, other_company_sales_admin_headers)
    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": foreign["id"]},
    )
    assert r.status_code == 404

    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404


def test_a_lost_quotation_is_closed_to_cancel_and_set_to_draft(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id))
    reason = _reason(client, sales_admin_headers)
    client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": reason["id"]},
    )
    r = client.post(f"/sales/orders/{order['id']}/cancel", headers=sales_admin_headers)
    assert r.status_code == 422
    r = client.post(
        f"/sales/orders/{order['id']}/reset-to-draft", headers=sales_admin_headers
    )
    assert r.status_code == 422
    assert "Restore" in r.json()["message"]


# ── Restore ───────────────────────────────────────────────────────────────────


def test_restore_returns_the_quotation_to_the_state_it_was_lost_from(
    client, sales_manager_headers, customer_partner, seeded_sequences
):
    reason = _reason(client, sales_manager_headers)

    sent = _create_order(client, sales_manager_headers, str(customer_partner.id))
    _send(client, sales_manager_headers, sent["id"])
    client.post(
        f"/sales/orders/{sent['id']}/mark-lost",
        headers=sales_manager_headers,
        json={"lost_reason_id": reason["id"]},
    )
    r = client.post(
        f"/sales/orders/{sent['id']}/restore", headers=sales_manager_headers
    )
    assert r.status_code == 200, r.text
    back = r.json()
    assert back["state"] == "sent"
    assert Decimal(back["probability"]) == Decimal("70")
    assert back["lost_at"] is None
    assert back["lost_reason_id"] is None
    assert back["lost_from_state"] is None
    assert any(
        "Restored to Quotation Sent" in b
        for b in _thread_bodies(client, sales_manager_headers, sent["id"])
    )

    # Never sent: it comes back as a plain Quotation, not a "sent" one.
    draft = _create_order(client, sales_manager_headers, str(customer_partner.id))
    client.post(
        f"/sales/orders/{draft['id']}/mark-lost",
        headers=sales_manager_headers,
        json={"lost_reason_id": reason["id"]},
    )
    r = client.post(
        f"/sales/orders/{draft['id']}/restore", headers=sales_manager_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "draft"
    assert Decimal(r.json()["probability"]) == Decimal("50")

    # Restoring something that is not lost is a 422, not a silent no-op.
    r = client.post(
        f"/sales/orders/{draft['id']}/restore", headers=sales_manager_headers
    )
    assert r.status_code == 422


def test_restore_is_a_managers_call(
    client,
    sales_user_headers,
    sales_manager_headers,
    customer_partner,
    seeded_sequences,
):
    reason = _reason(client, sales_manager_headers)
    order = _create_order(client, sales_user_headers, str(customer_partner.id))

    # A Sales User can mark their own quotation lost…
    r = client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_user_headers,
        json={"lost_reason_id": reason["id"]},
    )
    assert r.status_code == 200, r.text

    # …but not undo it.
    r = client.post(f"/sales/orders/{order['id']}/restore", headers=sales_user_headers)
    assert r.status_code == 403
    assert (
        client.get(f"/sales/orders/{order['id']}", headers=sales_user_headers).json()[
            "state"
        ]
        == "lost"
    )

    r = client.post(
        f"/sales/orders/{order['id']}/restore", headers=sales_manager_headers
    )
    assert r.status_code == 200, r.text


# ── Bulk ──────────────────────────────────────────────────────────────────────


def test_bulk_mark_lost_is_all_or_nothing(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    reason = _reason(client, sales_admin_headers)
    a = _create_order(client, sales_admin_headers, str(customer_partner.id))
    b = _create_order(client, sales_admin_headers, str(customer_partner.id))
    won = _create_order(client, sales_admin_headers, str(customer_partner.id))
    _add_line(client, sales_admin_headers, won["id"])
    client.post(f"/sales/orders/{won['id']}/confirm", headers=sales_admin_headers)

    r = client.post(
        "/sales/orders/bulk-mark-lost",
        headers=sales_admin_headers,
        json={"ids": [a["id"], won["id"]], "lost_reason_id": reason["id"]},
    )
    assert r.status_code == 422
    assert won["name"] in r.json()["message"]
    # Nothing moved — not even the one that could have.
    assert (
        client.get(f"/sales/orders/{a['id']}", headers=sales_admin_headers).json()[
            "state"
        ]
        == "draft"
    )

    r = client.post(
        "/sales/orders/bulk-mark-lost",
        headers=sales_admin_headers,
        json={"ids": [a["id"], str(uuid.uuid4())], "lost_reason_id": reason["id"]},
    )
    assert r.status_code == 404

    r = client.post(
        "/sales/orders/bulk-mark-lost",
        headers=sales_admin_headers,
        json={
            "ids": [a["id"], b["id"]],
            "lost_reason_id": reason["id"],
            "note": "Budget cut",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["marked"] == 2
    for order in (a, b):
        got = client.get(f"/sales/orders/{order['id']}", headers=sales_admin_headers)
        assert got.json()["state"] == "lost"
        assert got.json()["lost_reason_id"] == reason["id"]
        assert any(
            "Budget cut" in body
            for body in _thread_bodies(client, sales_admin_headers, order["id"])
        )


# ── List filters ──────────────────────────────────────────────────────────────


def test_list_filters_mine_probability_state_and_tag(
    client,
    sales_admin_headers,
    sales_manager_headers,
    customer_partner,
    seeded_sequences,
):
    grant = client.post(
        "/sales/tags",
        headers=sales_admin_headers,
        json={"name": f"GRANT-{uuid.uuid4().hex[:4]}", "color": "#8b5cf6"},
    ).json()

    mine_hot = _create_order(
        client, sales_admin_headers, str(customer_partner.id), probability="90"
    )
    mine_cold = _create_order(
        client, sales_admin_headers, str(customer_partner.id), probability="20"
    )
    theirs = _create_order(client, sales_manager_headers, str(customer_partner.id))
    granted = _create_order(
        client, sales_admin_headers, str(customer_partner.id), tag_ids=[grant["id"]]
    )
    assert [t["id"] for t in granted["tags"]] == [grant["id"]]

    def ids(**params):
        r = client.get("/sales/orders", headers=sales_admin_headers, params=params)
        assert r.status_code == 200, r.text
        return {o["id"] for o in r.json()["items"]}

    mine = ids(mine=True, size=100)
    assert {mine_hot["id"], mine_cold["id"], granted["id"]} <= mine
    assert theirs["id"] not in mine

    hot = ids(min_probability=70, size=100)
    assert mine_hot["id"] in hot
    assert mine_cold["id"] not in hot

    tagged = ids(tag_id=grant["id"], size=100)
    assert tagged == {granted["id"]}

    not_a_grant = ids(without_tag=grant["name"].lower(), size=100)
    assert granted["id"] not in not_a_grant
    assert mine_hot["id"] in not_a_grant

    reason = _reason(client, sales_admin_headers)
    client.post(
        f"/sales/orders/{mine_cold['id']}/mark-lost",
        headers=sales_admin_headers,
        json={"lost_reason_id": reason["id"]},
    )
    assert mine_cold["id"] in ids(state="lost", size=100)
    assert mine_cold["id"] not in ids(state=["draft", "sent"], size=100)


# ── Fields carried from Odoo ──────────────────────────────────────────────────


def test_payment_terms_snapshot_additional_info_reference_and_line_note(
    client, db, sales_admin_headers, customer_partner, seeded_sequences
):
    customer_partner.payment_terms = 45
    db.commit()

    order = _create_order(
        client,
        sales_admin_headers,
        str(customer_partner.id),
        additional_info="Pilot phase first",
        client_reference="PO-778",
    )
    assert order["payment_terms"] == 45
    assert order["additional_info"] == "Pilot phase first"
    assert order["client_reference"] == "PO-778"

    explicit = _create_order(
        client, sales_admin_headers, str(customer_partner.id), payment_terms=10
    )
    assert explicit["payment_terms"] == 10

    # Changing the customer's terms later leaves the quotation's own alone.
    customer_partner.payment_terms = 60
    db.commit()
    assert (
        client.get(f"/sales/orders/{order['id']}", headers=sales_admin_headers).json()[
            "payment_terms"
        ]
        == 45
    )

    line = _add_line(
        client, sales_admin_headers, order["id"], changes_note="Dose groups 3 → 4"
    )
    assert line["changes_note"] == "Dose groups 3 → 4"
    r = client.patch(
        f"/sales/orders/{order['id']}/lines/{line['id']}",
        headers=sales_admin_headers,
        json={"changes_note": None},
    )
    assert r.status_code == 200, r.text
    assert r.json()["changes_note"] is None

    # A customer of another tenant is not a valid customer here.
    r = client.post(
        "/sales/orders",
        headers=sales_admin_headers,
        json={"partner_id": str(uuid.uuid4()), "date_order": "2026-02-01"},
    )
    assert r.status_code == 404


# ── Configuration ─────────────────────────────────────────────────────────────


def test_lost_reasons_need_configure_and_keep_history(
    client,
    sales_user_headers,
    sales_manager_headers,
    customer_partner,
    seeded_sequences,
):
    r = client.post(
        "/sales/lost-reasons", headers=sales_user_headers, json={"name": "Nope"}
    )
    assert r.status_code == 403

    name = f"Timing {uuid.uuid4().hex[:6]}"
    reason = _reason(client, sales_manager_headers, name)
    # Case-insensitive duplicate
    r = client.post(
        "/sales/lost-reasons",
        headers=sales_manager_headers,
        json={"name": name.upper()},
    )
    assert r.status_code == 409

    # A Sales User can read the list to pick from it.
    r = client.get("/sales/lost-reasons", headers=sales_user_headers)
    assert r.status_code == 200
    assert any(x["id"] == reason["id"] for x in r.json())

    order = _create_order(client, sales_manager_headers, str(customer_partner.id))
    client.post(
        f"/sales/orders/{order['id']}/mark-lost",
        headers=sales_manager_headers,
        json={"lost_reason_id": reason["id"]},
    )
    # In use → cannot be deleted, only retired.
    r = client.delete(
        f"/sales/lost-reasons/{reason['id']}", headers=sales_manager_headers
    )
    assert r.status_code == 409
    r = client.patch(
        f"/sales/lost-reasons/{reason['id']}",
        headers=sales_manager_headers,
        json={"is_active": False},
    )
    assert r.status_code == 200
    active_ids = {
        x["id"]
        for x in client.get("/sales/lost-reasons", headers=sales_manager_headers).json()
    }
    assert reason["id"] not in active_ids
    all_ids = {
        x["id"]
        for x in client.get(
            "/sales/lost-reasons",
            headers=sales_manager_headers,
            params={"include_inactive": True},
        ).json()
    }
    assert reason["id"] in all_ids
    # The quotation still shows the retired reason's words.
    got = client.get(
        f"/sales/orders/{order['id']}", headers=sales_manager_headers
    ).json()
    assert got["lost_reason_name"] == name

    unused = _reason(client, sales_manager_headers)
    r = client.delete(
        f"/sales/lost-reasons/{unused['id']}", headers=sales_manager_headers
    )
    assert r.status_code == 204


def test_lost_reasons_and_tags_are_tenant_scoped(
    client, sales_admin_headers, other_company_sales_admin_headers
):
    ours = _reason(client, sales_admin_headers)
    theirs = _reason(client, other_company_sales_admin_headers)
    our_ids = {
        x["id"]
        for x in client.get("/sales/lost-reasons", headers=sales_admin_headers).json()
    }
    assert ours["id"] in our_ids
    assert theirs["id"] not in our_ids

    r = client.patch(
        f"/sales/lost-reasons/{theirs['id']}",
        headers=sales_admin_headers,
        json={"name": "Hijacked"},
    )
    assert r.status_code == 404

    tag = client.post(
        "/sales/tags",
        headers=other_company_sales_admin_headers,
        json={"name": f"T-{uuid.uuid4().hex[:4]}"},
    ).json()
    our_tags = {
        t["id"] for t in client.get("/sales/tags", headers=sales_admin_headers).json()
    }
    assert tag["id"] not in our_tags
    r = client.delete(f"/sales/tags/{tag['id']}", headers=sales_admin_headers)
    assert r.status_code == 404


def test_tags_crud_and_a_quotation_can_be_retagged(
    client,
    sales_user_headers,
    sales_manager_headers,
    customer_partner,
    seeded_sequences,
):
    r = client.post("/sales/tags", headers=sales_user_headers, json={"name": "X"})
    assert r.status_code == 403

    r = client.post(
        "/sales/tags",
        headers=sales_manager_headers,
        json={"name": "Key", "color": "red"},
    )
    assert r.status_code == 422  # colour must be #RRGGBB

    name = f"Key-{uuid.uuid4().hex[:4]}"
    tag = client.post(
        "/sales/tags",
        headers=sales_manager_headers,
        json={"name": name, "color": "#22c55e"},
    ).json()
    r = client.post(
        "/sales/tags", headers=sales_manager_headers, json={"name": name.lower()}
    )
    assert r.status_code == 409

    order = _create_order(client, sales_user_headers, str(customer_partner.id))
    r = client.patch(
        f"/sales/orders/{order['id']}",
        headers=sales_user_headers,
        json={"tag_ids": [tag["id"]]},
    )
    assert r.status_code == 200, r.text
    assert [t["name"] for t in r.json()["tags"]] == [name]
    usage = next(
        t
        for t in client.get("/sales/tags", headers=sales_user_headers).json()
        if t["id"] == tag["id"]
    )
    assert usage["usage_count"] == 1

    # Unknown tag → 422, and the order keeps its tags.
    r = client.patch(
        f"/sales/orders/{order['id']}",
        headers=sales_user_headers,
        json={"tag_ids": [str(uuid.uuid4())]},
    )
    assert r.status_code == 422

    # Clearing the colour is an explicit null, not an omission.
    r = client.patch(
        f"/sales/tags/{tag['id']}", headers=sales_manager_headers, json={"color": None}
    )
    assert r.status_code == 200
    assert r.json()["color"] is None
    r = client.patch(
        f"/sales/tags/{tag['id']}",
        headers=sales_manager_headers,
        json={"name": name + "2"},
    )
    assert r.json()["color"] is None

    # Deleting the tag drops it from the quotation.
    r = client.delete(f"/sales/tags/{tag['id']}", headers=sales_manager_headers)
    assert r.status_code == 204
    assert (
        client.get(f"/sales/orders/{order['id']}", headers=sales_user_headers).json()[
            "tags"
        ]
        == []
    )


def test_seed_gives_a_new_company_the_live_reasons_and_the_grant_tag(db):
    from api.v1.company.models import Company
    from api.v1.sales.models import SaleLostReason, SaleTag
    from api.v1.sales.seed import LOST_REASON_DEFAULTS, seed_sales_for_company

    company = Company(
        id=uuid.uuid4(), company_name=f"Seed Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()

    first = seed_sales_for_company(db, company.id)
    db.commit()
    assert first == {"lost_reasons": len(LOST_REASON_DEFAULTS), "tags": 1}
    names = {
        r.name
        for r in db.query(SaleLostReason).filter(
            SaleLostReason.company_id == company.id
        )
    }
    assert names == set(LOST_REASON_DEFAULTS)
    assert "Client Not Responding to Us" in names
    tags = db.query(SaleTag).filter(SaleTag.company_id == company.id).all()
    assert [t.name for t in tags] == ["GRANT"]

    # A manager deletes one; the next boot must not bring it back.
    gone = (
        db.query(SaleLostReason)
        .filter(
            SaleLostReason.company_id == company.id,
            SaleLostReason.name == "Not enough stock",
        )
        .one()
    )
    db.delete(gone)
    db.commit()
    again = seed_sales_for_company(db, company.id)
    db.commit()
    assert again == {"lost_reasons": 0, "tags": 0}
    assert (
        db.query(SaleLostReason).filter(SaleLostReason.company_id == company.id).count()
        == len(LOST_REASON_DEFAULTS) - 1
    )
