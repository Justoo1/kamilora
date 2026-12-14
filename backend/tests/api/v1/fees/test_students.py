"""A student's optional items and discounts, as billing applies them, and
the student fees views."""

from .conftest import F, fget, fpost, guardian, pay, run_billing, thread


def _kofi_lines(client, h, world, term=None):
    p = fpost(client, h, "/billing/preview", {"term_id": term or world["term"]}, 200)
    kofi = next(s for s in p["students"] if s["student"]["full_name"] == "Kofi Mensah")
    return {ln["fee_item"]["name"]: ln for ln in kofi["lines"]}, kofi


def test_optional_item_billed_only_when_opted_in(
    client, manager, fee_manager, bursar, world
):
    kofi = world["kids"]["Kofi"]
    items = world["items"]
    out = fget(client, bursar["headers"], f"/students/{kofi['id']}/options")
    assert out["academic_year"]["name"] == "2025/26"
    assert [i["name"] for i in out["available"]] == ["Transport"]
    assert out["items"] == []

    r = client.put(
        f"{F}/students/{kofi['id']}/options",
        headers=bursar["headers"],
        json={
            "academic_year_id": out["academic_year"]["id"],
            "fee_item_ids": [items["Transport"]["id"]],
        },
    )
    assert r.status_code == 200, r.text
    assert [i["name"] for i in r.json()["items"]] == ["Transport"]
    lines, student = _kofi_lines(client, fee_manager["headers"], world)
    assert "Transport" in lines and student["total"] == 2000
    trail = thread(client, manager["headers"], "sch_students", kofi["id"])
    assert "Fees, 2025/26: opted into Transport." in trail

    # Opting out takes it off later bills.
    r = client.put(
        f"{F}/students/{kofi['id']}/options",
        headers=bursar["headers"],
        json={"academic_year_id": out["academic_year"]["id"], "fee_item_ids": []},
    )
    assert r.status_code == 200
    lines, _ = _kofi_lines(client, fee_manager["headers"], world)
    assert "Transport" not in lines


def test_discounts_apply_when_billing(
    client, db, manager, fee_manager, bursar, world, setup
):
    kofi = world["kids"]["Kofi"]
    items = world["items"]
    h = fee_manager["headers"]
    body = {
        "student_id": kofi["id"],
        "name": "Staff child",
        "kind": "fixed",
        "value": "200",
        "fee_item_id": items["Tuition"]["id"],
    }
    # Discounts are the Fees Manager's (`discount`).
    r = client.post(f"{F}/discounts", headers=bursar["headers"], json=body)
    assert r.status_code == 403
    staff = fpost(client, h, "/discounts", body)
    scholarship = fpost(
        client,
        h,
        "/discounts",
        {
            "student_id": kofi["id"],
            "name": "Scholarship",
            "kind": "percent",
            "value": "50",
            "academic_year_id": setup["this_year"]["id"],
        },
    )
    r = client.post(
        f"{F}/discounts", headers=h, json={**body, "kind": "percent", "value": "101"}
    )
    assert r.status_code == 422

    lines, student = _kofi_lines(client, h, world)
    tuition = lines["Tuition"]
    assert tuition["price_unit"] == 800 and tuition["discount_percent"] == 50
    assert tuition["net"] == 400
    assert tuition["description"] == "Tuition — Staff child −200.00"
    assert lines["Feeding"]["net"] == 250 and lines["Admission"]["net"] == 150
    assert student["total"] == 800

    res = run_billing(client, h, world["term"], class_ids=[world["class_id"]])
    assert res["created"] == 3
    bill = fget(client, h, "/bills", student_id=kofi["id"])["items"][0]
    assert bill["total"] == 800
    detail = fget(client, h, f"/bills/{bill['id']}")
    t = next(
        ln for ln in detail["lines"] if ln["fee_item_id"] == items["Tuition"]["id"]
    )
    assert t["price_unit"] == 800 and t["discount"] == 50 and t["subtotal"] == 400

    # Inactive discounts don't apply; a discount for another year doesn't either.
    r = client.patch(
        f"{F}/discounts/{staff['id']}", headers=h, json={"is_active": False}
    )
    assert r.status_code == 200, r.text
    r = client.patch(
        f"{F}/discounts/{scholarship['id']}",
        headers=h,
        json={"academic_year_id": setup["next_year"]["id"]},
    )
    assert r.status_code == 200, r.text
    # Term 3 (Kofi is no longer new): no discount applies now.
    lines, student = _kofi_lines(client, h, world, world["terms"]["Term 3"])
    assert student["total"] == 1500
    assert lines["Tuition"]["description"] == "Tuition"
    trail = thread(client, manager["headers"], "sch_students", kofi["id"])
    assert "Fee discount added" in trail and "Fee discount changed" in trail

    r = client.delete(f"{F}/discounts/{staff['id']}", headers=h)
    assert r.status_code == 204
    assert [
        d["name"] for d in fget(client, h, f"/students/{kofi['id']}/discounts")
    ] == ["Scholarship"]


def test_student_fees_page_and_list(client, fee_manager, bursar, world):
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    h = bursar["headers"]
    pay(client, h, kofi["id"], "300", world["journals"]["cash"]["id"])
    out = fget(client, h, f"/students/{kofi['id']}")
    assert (out["billed"], out["paid"], out["balance"]) == (1800, 300, 1500)
    assert out["school_class"]["name"] == "Primary 3A"
    assert [g["name"] for g in out["guardians"]] == ["Kwame Mensah"]
    assert len(out["bills"]) == 1 and len(out["receipts"]) == 1

    page = fget(client, h, "/students", sort="-balance")
    names = [r["full_name"] for r in page["items"]]
    assert names[0] in ("Ama Owusu", "Yaw Boateng") and names[-1] == "Kofi Mensah"
    kofi_row = next(r for r in page["items"] if r["full_name"] == "Kofi Mensah")
    assert kofi_row["balance"] == 1500 and kofi_row["paid"] == 300
    assert fget(client, h, "/students", q="Owusu")["total"] == 1
    assert fget(client, h, "/students", owing="true")["total"] == 3
    assert fget(client, h, "/students", overdue="true")["total"] == 0


def test_guardian_change_after_billing_keeps_the_bill(
    client, manager, fee_manager, world
):
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    guardian(
        client,
        manager["headers"],
        kofi["id"],
        "Akua Mensah",
        "akua@example.com",
        primary=True,
    )
    bill = fget(client, fee_manager["headers"], "/bills", student_id=kofi["id"])[
        "items"
    ][0]
    assert bill["guardian"]["name"] == "Kwame Mensah", "billed to who was primary then"
