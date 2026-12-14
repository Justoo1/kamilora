"""Dashboard, outstanding (as of a date), collections (by journal),
statements and the PDF/XLSX files."""

from datetime import date

from .conftest import F, bills_of, fget, fpost, pay, run_billing


def _paid_world(client, clock, fee_manager, bursar, world):
    run_billing(client, fee_manager["headers"], world["term"])  # 15 Jan, due 19 Jan
    kids, j = world["kids"], world["journals"]
    pay(client, bursar["headers"], kids["Kofi"]["id"], "1800", j["cash"]["id"])
    clock.today = date(2026, 1, 20)
    pay(
        client,
        bursar["headers"],
        kids["Ama"]["id"],
        "500",
        j["momo"]["id"],
        date="2026-01-20",
    )
    clock.today = date(2026, 1, 25)


def test_dashboard(client, clock, fee_manager, bursar, world):
    _paid_world(client, clock, fee_manager, bursar, world)
    d = fget(client, bursar["headers"], "/dashboard", term_id=world["term"])
    assert d["term"]["name"] == "Term 2" and d["currency"] == "GHS"
    assert (d["bills"], d["billed"], d["collected"], d["outstanding"]) == (
        3,
        5400,
        2300,
        3100,
    )
    assert d["collection_rate"] == 42.6
    assert [(r["school_class"]["name"], r["students"]) for r in d["by_class"]] == [
        ("Primary 3A", 3)
    ]
    assert [r["amount"] for r in d["recent_receipts"]] == [500, 1800]
    assert (d["overdue_bills"], d["overdue_students"], d["overdue_amount"]) == (
        2,
        2,
        3100,
    )


def test_outstanding_as_of(client, clock, fee_manager, bursar, world):
    _paid_world(client, clock, fee_manager, bursar, world)
    h = bursar["headers"]
    now = fget(client, h, "/reports/outstanding")
    assert now["as_of"] == "2026-01-25"
    assert (now["students"], now["outstanding"], now["overdue"]) == (2, 3100, 3100)
    rows = {r["student"]["full_name"]: r for g in now["groups"] for r in g["rows"]}
    assert set(rows) == {"Ama Owusu", "Yaw Boateng"}
    assert (
        rows["Ama Owusu"]["paid"] == 500
        and rows["Ama Owusu"]["oldest_due"] == "2026-01-19"
    )

    before = fget(client, h, "/reports/outstanding", as_of="2026-01-19")
    assert before["students"] == 2 and before["outstanding"] == 3600, (
        "Ama's payment came later"
    )
    assert before["overdue"] == 0
    assert fget(client, h, "/reports/outstanding", as_of="2026-01-14")["students"] == 0
    assert fget(client, h, "/reports/outstanding", q="Owusu")["students"] == 1

    r = client.get(f"{F}/reports/outstanding/pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    r = client.get(f"{F}/reports/outstanding/xlsx", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"PK")
    assert "outstanding-fees-2026-01-25.xlsx" in r.headers["content-disposition"]


def test_collections_by_journal(client, clock, fee_manager, bursar, world):
    _paid_world(client, clock, fee_manager, bursar, world)
    h = bursar["headers"]
    rep = fget(
        client, h, "/reports/collections", date_from="2026-01-01", date_to="2026-01-31"
    )
    assert (rep["count"], rep["total"]) == (2, 2300)
    assert [(j["journal"]["name"], j["total"]) for j in rep["journals"]] == [
        ("Cash", 1800),
        ("Mobile money", 500),
    ]
    only = fget(
        client, h, "/reports/collections", date_from="2026-01-16", date_to="2026-01-31"
    )
    assert only["total"] == 500
    r = client.get(
        f"{F}/reports/collections",
        headers=h,
        params={"date_from": "2026-02-01", "date_to": "2026-01-01"},
    )
    assert r.status_code == 422
    params = {"date_from": "2026-01-01", "date_to": "2026-01-31"}
    assert client.get(
        f"{F}/reports/collections/pdf", headers=h, params=params
    ).content.startswith(b"%PDF")
    assert client.get(
        f"{F}/reports/collections/xlsx", headers=h, params=params
    ).content.startswith(b"PK")


def test_statements_and_receipt_pdf(client, clock, fee_manager, bursar, world):
    _paid_world(client, clock, fee_manager, bursar, world)
    h = bursar["headers"]
    ama = world["kids"]["Ama"]
    r = client.get(f"{F}/students/{ama['id']}/statement/pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    r = client.get(
        f"{F}/students/{ama['id']}/statement/pdf",
        headers=h,
        params={"date_from": "2026-01-16", "date_to": "2026-01-31"},
    )
    assert r.status_code == 200
    partner = world["parents"]["Ama"]["partner_id"]
    r = client.get(f"{F}/guardians/{partner}/statement/pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    receipt = fget(client, h, "/receipts", student_id=ama["id"])["items"][0]
    r = client.get(f"{F}/receipts/{receipt['id']}/pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_statement_running_balance(
    db, school, client, clock, fee_manager, bursar, world
):
    import uuid

    from api.v1.fees.services.reports import statement
    from api.v1.school.models import SchStudent

    _paid_world(client, clock, fee_manager, bursar, world)
    ama = db.get(SchStudent, uuid.UUID(world["kids"]["Ama"]["id"]))
    st = statement(db, ama, company_id=school.id)
    assert [(str(ln.date), ln.description, float(ln.balance)) for ln in st.lines] == [
        ("2026-01-15", "Fees, Term 2 2025/26", 1800.0),
        ("2026-01-20", st.lines[1].description, 1300.0),
    ]
    assert st.lines[1].reference.startswith("RCT/2026/")
    later = statement(db, ama, company_id=school.id, date_from=date(2026, 1, 16))
    assert float(later.opening) == 1800 and float(later.closing) == 1300
    assert len(later.lines) == 1


def test_bills_list_filters(client, clock, fee_manager, bursar, world):
    _paid_world(client, clock, fee_manager, bursar, world)
    h = bursar["headers"]
    assert fget(client, h, "/bills", state="paid")["total"] == 1
    assert fget(client, h, "/bills", state="partly_paid")["total"] == 1
    assert fget(client, h, "/bills", state="open")["total"] == 2
    assert fget(client, h, "/bills", state="overdue")["total"] == 2
    assert fget(client, h, "/bills", q="Boateng")["total"] == 1
    page = fget(client, h, "/bills", sort="-balance")
    assert [b["student"]["full_name"] for b in page["items"]][0] == "Yaw Boateng"
    assert fget(client, h, "/bills", term_id=world["terms"]["Term 1"])["total"] == 0
    kofi_bill = bills_of(client, h, world["kids"]["Kofi"]["id"])[0]
    assert kofi_bill["overdue"] is False and kofi_bill["state"] == "paid"
    assert fpost(
        client,
        fee_manager["headers"],
        "/bills/bulk-delete",
        {"ids": [kofi_bill["id"]]},
        200,
    )["failed"][0]["reason"].startswith("Only draft bills")
