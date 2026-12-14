"""Billing a term: preview (no writes), confirm, skip reasons, re-runs, and
what lands in accounting."""

import uuid
from decimal import Decimal

from .conftest import F, fget, fpost, guardian, invoice, run_billing


def _preview(client, headers, term_id, status=200, **extra):
    return fpost(
        client, headers, "/billing/preview", {"term_id": term_id, **extra}, status
    )


def test_preview_writes_nothing_and_lists_lines(client, db, fee_manager, world):
    h = fee_manager["headers"]
    p = _preview(client, h, world["term"])
    assert p["due_date"] == "2026-01-19", "term start (5 Jan) + 14 days"
    assert p["currency"] == "GHS"
    names = sorted(s["student"]["full_name"] for s in p["students"])
    assert names == ["Ama Owusu", "Kofi Mensah", "Yaw Boateng"]
    kofi = next(s for s in p["students"] if s["student"]["full_name"] == "Kofi Mensah")
    assert kofi["new_student"] is True
    assert [ln["fee_item"]["name"] for ln in kofi["lines"]] == [
        "Tuition",
        "Feeding",
        "Admission",
    ], "PTA levy is Term 1 only; Transport is optional and nobody opted in"
    assert kofi["total"] == 1800
    assert p["total"] == 5400
    assert fget(client, h, "/bills")["total"] == 0


def test_confirm_creates_posted_invoices_to_the_primary_guardian(
    client, db, fee_manager, world
):
    h = fee_manager["headers"]
    res = run_billing(client, h, world["term"])
    assert res["created"] == 3 and res["posted"] == 3 and not res["failed"]
    kofi = world["kids"]["Kofi"]
    bills = fget(client, h, "/bills", student_id=kofi["id"])["items"]
    assert len(bills) == 1
    bill = fget(client, h, f"/bills/{bills[0]['id']}")
    assert bill["state"] == "unpaid" and bill["kind"] == "term"
    assert bill["guardian"]["name"] == "Kwame Mensah"
    assert bill["school_class"]["name"] == "Primary 3A"
    assert bill["total"] == 1800 and bill["balance"] == 1800
    inv = invoice(db, bill["invoice_id"])
    assert inv.status.value == "posted"
    assert str(inv.partner_id) == world["parents"]["Kofi"]["partner_id"]
    assert inv.currency == "GHS"
    assert Decimal(inv.amount_total) == Decimal("1800")
    assert kofi["student_number"] in inv.ref and "Term 2" in inv.ref
    accounts = sorted(str(ln.account_id) for ln in inv.lines)  # no line order
    a = world["accounts"]
    assert accounts == sorted(
        [a["tuition"]["id"], a["feeding"]["id"], a["other"]["id"]]
    )

    # A second run skips everyone already billed.
    again = run_billing(client, h, world["term"])
    assert again["created"] == 0
    assert {s["reason"] for s in again["skipped"]} == {"already_billed"}


def test_skip_reasons(client, db, manager, fee_manager, world, setup):
    h = fee_manager["headers"]
    mh = manager["headers"]
    from .conftest import new_student

    new_student(
        client,
        mh,
        first_name="Esi",
        last_name="Nobody",
        class_id=world["class_id"],
        admission_date="2025-09-01",
    )
    p = _preview(client, h, world["term"])
    skipped = {s["student"]["full_name"]: s["reason"] for s in p["skipped"]}
    assert skipped == {"Esi Nobody": "no_guardian"}

    # A class with no structure.
    r = client.post(
        "/school/grade-levels", headers=mh, json={"name": "Primary 6", "sequence": 60}
    )
    p6 = r.json()
    r = client.post(
        "/school/classes",
        headers=mh,
        json={
            "name": "Primary 6A",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": p6["id"],
        },
    )
    assert r.status_code == 201, r.text
    kid = new_student(
        client,
        mh,
        first_name="Kwesi",
        last_name="Arthur",
        class_id=r.json()["id"],
        admission_date="2025-09-01",
    )
    guardian(client, mh, kid["id"], "Mr Arthur")
    p = _preview(client, h, world["term"])
    skipped = {s["student"]["full_name"]: s["reason"] for s in p["skipped"]}
    assert skipped["Kwesi Arthur"] == "no_structure"
    assert "Kwesi Arthur" not in {s["student"]["full_name"] for s in p["students"]}

    # Only one class.
    p = _preview(client, h, world["term"], class_ids=[world["class_id"]])
    assert "Kwesi Arthur" not in {s["student"]["full_name"] for s in p["skipped"]}


def test_guardian_archived_is_skipped(client, db, fee_manager, world):
    from api.v1.partners.models import Partner

    h = fee_manager["headers"]
    kojo = db.get(Partner, uuid.UUID(world["parents"]["Yaw"]["partner_id"]))
    assert kojo.name == "Kojo Boateng"
    kojo.is_active = False
    db.commit()

    p = _preview(client, h, world["term"])
    skipped = {s["student"]["full_name"]: s for s in p["skipped"]}
    assert skipped["Yaw Boateng"]["reason"] == "guardian_archived"
    assert "Kojo Boateng" in skipped["Yaw Boateng"]["message"]
    assert "Yaw Boateng" not in {s["student"]["full_name"] for s in p["students"]}

    # The run bills the others and names Yaw as skipped, with no bill.
    res = run_billing(client, h, world["term"])
    assert res["created"] == 2
    assert {s["student"]["full_name"]: s["reason"] for s in res["skipped"]} == {
        "Yaw Boateng": "guardian_archived"
    }
    assert (
        fget(client, h, "/bills", student_id=world["kids"]["Yaw"]["id"])["total"] == 0
    )


def test_new_student_fee_only_on_first_term_bill(client, fee_manager, world):
    h = fee_manager["headers"]
    run_billing(client, h, world["terms"]["Term 1"])
    p = _preview(client, h, world["term"])
    kofi = next(s for s in p["students"] if s["student"]["full_name"] == "Kofi Mensah")
    assert kofi["new_student"] is False
    assert [ln["fee_item"]["name"] for ln in kofi["lines"]] == ["Tuition", "Feeding"]


def test_term_one_includes_term_only_lines(client, fee_manager, world):
    p = _preview(client, fee_manager["headers"], world["terms"]["Term 1"])
    kofi = next(s for s in p["students"] if s["student"]["full_name"] == "Kofi Mensah")
    assert "PTA levy" in [ln["fee_item"]["name"] for ln in kofi["lines"]]
    assert kofi["total"] == 1850


def test_leave_as_drafts_then_edit_and_post(client, db, fee_manager, bursar, world):
    h = fee_manager["headers"]
    res = run_billing(client, h, world["term"], leave_as_drafts=True)
    assert res["created"] == 3 and res["posted"] == 0
    kofi = world["kids"]["Kofi"]
    bill = fget(client, h, "/bills", student_id=kofi["id"])["items"][0]
    assert bill["state"] == "draft" and bill["number"] == "Draft"
    items = world["items"]
    r = client.put(
        f"{F}/bills/{bill['id']}/lines",
        headers=bursar["headers"],
        json={
            "lines": [
                {"fee_item_id": items["Tuition"]["id"], "price_unit": "900"},
                {
                    "fee_item_id": items["Feeding"]["id"],
                    "description": "Feeding (half term)",
                    "price_unit": "250",
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["total"] == 1150
    # Lines keep the order given, each with its fee item.
    assert [(ln["fee_item_id"], ln["description"]) for ln in out["lines"]] == [
        (items["Tuition"]["id"], "Tuition"),
        (items["Feeding"]["id"], "Feeding (half term)"),
    ]
    r = client.post(f"{F}/bills/{bill['id']}/post", headers=bursar["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "unpaid" and r.json()["number"] != "Draft"
    # A posted bill's lines can't be edited.
    r = client.put(
        f"{F}/bills/{bill['id']}/lines",
        headers=bursar["headers"],
        json={"lines": [{"fee_item_id": items["Tuition"]["id"], "price_unit": "1"}]},
    )
    assert r.status_code == 409


def test_draft_bills_bulk_delete(client, db, fee_manager, world):
    h = fee_manager["headers"]
    run_billing(client, h, world["term"], leave_as_drafts=True)
    ids = [b["id"] for b in fget(client, h, "/bills", state="draft")["items"]]
    assert len(ids) == 3
    out = fpost(client, h, "/bills/bulk-delete", {"ids": ids}, 200)
    assert out["deleted"] == 3
    assert fget(client, h, "/bills")["total"] == 0
    # The draft invoices went with them, and the students can be billed again.
    res = run_billing(client, h, world["term"])
    assert res["created"] == 3
