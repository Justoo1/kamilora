"""The fee item behind each bill line comes from ``fee_bill_lines``, written
when Fees makes or edits a bill's lines, never worked out from the line's
description or account. Lines keep the order they were given in."""

import uuid

from .conftest import F, fget, fpost, run_billing


def _line_items(bill):
    return [(ln["fee_item_id"], ln["description"]) for ln in bill["lines"]]


def _links(db, bill_id):
    from api.v1.fees.models import FeeBillLine

    db.expire_all()
    return (
        db.query(FeeBillLine)
        .filter(FeeBillLine.bill_id == uuid.UUID(str(bill_id)))
        .order_by(FeeBillLine.sequence)
        .all()
    )


def test_term_bill_lines_keep_item_and_order(client, db, fee_manager, world):
    h = fee_manager["headers"]
    items = world["items"]
    kofi = world["kids"]["Kofi"]
    fpost(
        client,
        h,
        "/discounts",
        {
            "student_id": kofi["id"],
            "name": "Staff child",
            "kind": "fixed",
            "value": "200",
            "fee_item_id": items["Tuition"]["id"],
        },
    )
    run_billing(client, h, world["term"], class_ids=[world["class_id"]])
    listed = fget(client, h, "/bills", student_id=kofi["id"])["items"][0]
    bill = fget(client, h, f"/bills/{listed['id']}")
    # Structure order; the discount note in the description changes nothing.
    assert _line_items(bill) == [
        (items["Tuition"]["id"], "Tuition — Staff child −200.00"),
        (items["Feeding"]["id"], "Feeding"),
        (items["Admission"]["id"], "Admission"),
    ]
    links = _links(db, bill["id"])
    assert [str(ln.fee_item_id) for ln in links] == [
        items["Tuition"]["id"],
        items["Feeding"]["id"],
        items["Admission"]["id"],
    ]
    assert [str(ln.invoice_line_id) for ln in links] == [
        ln["id"] for ln in bill["lines"]
    ]

    # Renaming an item doesn't lose it from the lines already billed.
    r = client.patch(
        f"{F}/items/{items['Tuition']['id']}", headers=h, json={"name": "School fees"}
    )
    assert r.status_code == 200, r.text
    again = fget(client, h, f"/bills/{bill['id']}")
    assert _line_items(again) == _line_items(bill)


def test_two_items_on_one_account(client, db, fee_manager, bursar, world):
    h = fee_manager["headers"]
    items = world["items"]
    kofi = world["kids"]["Kofi"]
    # Library shares Tuition's income account; its line's description starts
    # with "Tuition", which used to read as the Tuition item.
    library = fpost(
        client,
        h,
        "/items",
        {
            "name": "Library",
            "income_account_id": items["Tuition"]["income_account"]["id"],
        },
    )
    bill = fpost(
        client,
        bursar["headers"],
        "/bills/extra",
        {
            "student_id": kofi["id"],
            "leave_as_draft": True,
            "lines": [
                {
                    "fee_item_id": library["id"],
                    "description": "Tuition — library books",
                    "amount": "40",
                },
                {"fee_item_id": items["Tuition"]["id"], "amount": "100"},
                {"fee_item_id": library["id"], "amount": "10"},
            ],
        },
    )
    assert _line_items(bill) == [
        (library["id"], "Tuition — library books"),
        (items["Tuition"]["id"], "Tuition"),
        (library["id"], "Library"),
    ]

    # An item on a bill can't be deleted.
    r = client.delete(f"{F}/items/{library['id']}", headers=h)
    assert r.status_code == 409, r.text
    assert "Library is on 1 bill" in r.text
    assert (
        next(i for i in fget(client, h, "/items") if i["id"] == library["id"])[
            "usage_count"
        ]
        == 2
    )


def test_editing_lines_replaces_their_items(client, db, fee_manager, bursar, world):
    h = fee_manager["headers"]
    items = world["items"]
    kofi = world["kids"]["Kofi"]
    run_billing(
        client, h, world["term"], class_ids=[world["class_id"]], leave_as_drafts=True
    )
    bill = fget(client, h, "/bills", student_id=kofi["id"])["items"][0]
    lines = [
        {"fee_item_id": items["Transport"]["id"], "price_unit": "200"},
        {
            "fee_item_id": items["Feeding"]["id"],
            "description": "Feeding (half term)",
            "price_unit": "250",
        },
        {"fee_item_id": items["Tuition"]["id"], "price_unit": "900"},
    ]
    r = client.put(
        f"{F}/bills/{bill['id']}/lines",
        headers=bursar["headers"],
        json={"lines": lines},
    )
    assert r.status_code == 200, r.text
    expected = [
        (items["Transport"]["id"], "Transport"),
        (items["Feeding"]["id"], "Feeding (half term)"),
        (items["Tuition"]["id"], "Tuition"),
    ]
    assert _line_items(r.json()) == expected
    assert _line_items(fget(client, h, f"/bills/{bill['id']}")) == expected
    # The old lines' links went with the old invoice lines.
    links = _links(db, bill["id"])
    assert [ln.sequence for ln in links] == [0, 1, 2]
    assert {str(ln.invoice_line_id) for ln in links} == {
        ln["id"] for ln in r.json()["lines"]
    }

    # Deleting the draft bill takes its links with it.
    r = client.delete(f"{F}/bills/{bill['id']}", headers=h)
    assert r.status_code in (200, 204), r.text
    assert _links(db, bill["id"]) == []
