"""Extra bills (a lost book, a trip): the Fees User raises them."""

from .conftest import F, fget, fpost


def test_extra_bill_posted_to_the_primary_guardian(client, bursar, world):
    kofi = world["kids"]["Kofi"]
    items = world["items"]
    h = bursar["headers"]
    bill = fpost(
        client,
        h,
        "/bills/extra",
        {
            "student_id": kofi["id"],
            "term_id": world["term"],
            "lines": [
                {
                    "fee_item_id": items["Transport"]["id"],
                    "description": "Trip to Cape Coast",
                    "amount": "120",
                },
                {"fee_item_id": items["Feeding"]["id"], "amount": "30.50"},
            ],
        },
    )
    assert bill["kind"] == "extra" and bill["state"] == "unpaid"
    assert bill["total"] == 150.5
    assert bill["date"] == "2026-01-15" and bill["due_date"] == "2026-01-29"
    assert sorted(ln["description"] for ln in bill["lines"]) == [
        "Feeding",
        "Trip to Cape Coast",
    ]
    assert bill["guardian"]["name"] == "Kwame Mensah"

    # The bursar raises extra bills but does not bill a term.
    r = client.post(f"{F}/billing/preview", headers=h, json={"term_id": world["term"]})
    assert r.status_code == 403, "billing a term is the Fees Manager's"


def test_extra_bill_rules(client, bursar, world, manager):
    from .conftest import new_student

    items = world["items"]
    h = bursar["headers"]
    line = [{"fee_item_id": items["Transport"]["id"], "amount": "10"}]
    kofi = world["kids"]["Kofi"]
    cases = [
        ({"student_id": kofi["id"], "lines": line, "date": "2026-01-16"}, "future"),
        (
            {
                "student_id": kofi["id"],
                "lines": line,
                "date": "2026-01-10",
                "due_date": "2026-01-09",
            },
            "Due date",
        ),
        ({"student_id": kofi["id"], "lines": []}, "lines"),
        ({"student_id": kofi["id"], "lines": [{**line[0], "amount": "-1"}]}, "amount"),
    ]
    for body, text in cases:
        r = client.post(f"{F}/bills/extra", headers=h, json=body)
        assert r.status_code == 422, (body, r.text)
        assert text in r.text, (body, r.text)
    orphan = new_student(
        client, manager["headers"], first_name="Esi", last_name="Alone"
    )
    r = client.post(
        f"{F}/bills/extra", headers=h, json={"student_id": orphan["id"], "lines": line}
    )
    assert r.status_code == 422 and "no primary guardian" in r.text


def test_draft_extra_bill_delete(client, bursar, fee_manager, world):
    items = world["items"]
    bill = fpost(
        client,
        bursar["headers"],
        "/bills/extra",
        {
            "student_id": world["kids"]["Ama"]["id"],
            "lines": [{"fee_item_id": items["Transport"]["id"], "amount": "10"}],
            "leave_as_draft": True,
        },
    )
    assert bill["state"] == "draft"
    r = client.delete(f"{F}/bills/{bill['id']}", headers=bursar["headers"])
    assert r.status_code == 403, "deleting is the Fees Manager's"
    r = client.delete(f"{F}/bills/{bill['id']}", headers=fee_manager["headers"])
    assert r.status_code == 204
    r = client.get(f"{F}/bills/{bill['id']}", headers=bursar["headers"])
    assert r.status_code == 404
    assert fget(client, bursar["headers"], "/bills")["total"] == 0
