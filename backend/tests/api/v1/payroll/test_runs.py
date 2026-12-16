"""Pay runs: compute, post (one balanced journal entry), mark paid, reopen,
cancel and delete; read-only once posted."""

from decimal import Decimal as D

import pytest

from tests.api.v1.payroll.conftest import (
    P,
    move_lines,
    new_profile,
    new_run,
    run_action,
    setup_accounts,
    thread,
)


@pytest.fixture
def staff(client, pay_admin, employee):
    """Ama Owusu: basic 3,000, nothing else (net 2,448.12, see
    test_calculation). Kofi Mensah: basic 2,000 with Transport 300 taxable,
    Rent 10% not taxable, Provident fund 5% before tax and Loan 150 after
    (net 1,883.50)."""
    h = pay_admin["headers"]
    ama = new_profile(client, h, employee("Ama", "Owusu").id, "3000.00")
    kofi = new_profile(
        client,
        h,
        employee("Kofi", "Mensah").id,
        "2000.00",
        components=[
            {
                "kind": "allowance",
                "name": "Transport",
                "amount_type": "fixed",
                "amount": "300",
            },
            {
                "kind": "allowance",
                "name": "Rent",
                "amount_type": "percent",
                "amount": "10",
                "taxable": False,
            },
            {
                "kind": "deduction",
                "name": "Provident fund",
                "amount_type": "percent",
                "amount": "5",
                "before_tax": True,
            },
            {
                "kind": "deduction",
                "name": "Loan",
                "amount_type": "fixed",
                "amount": "150",
            },
        ],
    )
    return {"ama": ama, "kofi": kofi}


def _slip(run, name):
    return next(s for s in run["payslips"] if s["employee"]["name"] == name)


def test_compute_freezes_payslips_and_totals(client, pay_admin, staff):
    h = pay_admin["headers"]
    run = new_run(client, h)
    assert run["title"] == "Payroll February 2026"
    assert run["state"] == "draft"
    assert run["post_problems"] == ["Compute the payslips first."]

    run = run_action(client, h, run["id"], "compute")
    assert [s["employee"]["name"] for s in run["payslips"]] == [
        "Ama Owusu",
        "Kofi Mensah",
    ]
    ama, kofi = _slip(run, "Ama Owusu"), _slip(run, "Kofi Mensah")
    assert (ama["gross_pay"], ama["employee_ssnit"], ama["paye"], ama["net_pay"]) == (
        3000.0,
        165.0,
        386.88,
        2448.12,
    )
    assert (
        kofi["gross_pay"],
        kofi["paye"],
        kofi["other_deductions"],
        kofi["net_pay"],
    ) == (
        2500.0,
        256.5,
        250.0,
        1883.5,
    )
    t = run["totals"]
    assert t["employees"] == 2
    assert t["gross"] == 5500.0
    assert t["employee_ssnit"] == 275.0  # 165 + 110
    assert t["paye"] == 643.38  # 386.88 + 256.50
    assert t["net"] == 4331.62  # 2,448.12 + 1,883.50
    assert t["employer_ssnit"] == 650.0  # 390 + 260
    assert (t["tier1"], t["tier2"]) == (675.0, 250.0)
    assert run["tax_band_set"]["name"] == "GRA monthly bands 2024"
    assert run["rates"]["employee_rate"] == "5.50"

    # The payslip page: every frozen figure and line.
    r = client.get(f"{P}/runs/{run['id']}/payslips/{kofi['id']}", headers=h)
    assert r.status_code == 200, r.text
    slip = r.json()
    assert slip["taxable_income"] == 2090.0
    assert [(ln["name"], ln["amount"]) for ln in slip["lines"]] == [
        ("Transport", 300.0),
        ("Rent", 200.0),
        ("Provident fund", 100.0),
        ("Loan", 150.0),
    ]
    assert [b["tax"] for b in slip["paye_bands"]] == [0.0, 5.5, 13.0, 238.0]

    trail = thread(client, h, "pay_runs", run["id"])
    assert "Payslips computed for 2 employees" in trail
    assert "net 4,331.62" in trail


def test_post_makes_one_balanced_entry_to_the_right_accounts(
    client, db, pay_admin, staff
):
    h = pay_admin["headers"]
    run = new_run(client, h, pay_date="2026-03-02")
    run = run_action(client, h, run["id"], "compute")
    # No journal or accounts yet: posting is refused, saying what is missing.
    assert any("payroll journal" in p for p in run["post_problems"])
    r = client.post(f"{P}/runs/{run['id']}/post", headers=h)
    assert r.status_code == 409
    assert "Can't post yet" in r.text

    setup_accounts(client, h)
    run = client.get(f"{P}/runs/{run['id']}", headers=h).json()
    assert run["post_problems"] == []
    run = run_action(client, h, run["id"], "post")
    assert run["state"] == "posted"
    assert run["move"] is not None
    # A pay date after the month keeps the cost in the month paid.
    assert run["move"]["date"] == "2026-02-28"

    lines = move_lines(db, run["move"]["id"])
    assert lines == {
        "5100": (D("5500.00"), D("0.00")),  # gross
        "5110": (D("650.00"), D("0.00")),  # employer SSNIT
        "2110": (D("0.00"), D("643.38")),  # PAYE
        "2120": (D("0.00"), D("675.00")),  # Tier 1
        "2130": (D("0.00"), D("250.00")),  # Tier 2
        "2140": (D("0.00"), D("250.00")),  # provident fund 100 + loan 150
        "2150": (D("0.00"), D("4331.62")),  # net
    }
    debit = sum(d for d, _ in lines.values())
    credit = sum(c for _, c in lines.values())
    assert debit == credit == D("6150.00")

    trail = thread(client, h, "pay_runs", run["id"])
    assert f"Posted as journal entry {run['move']['name']}" in trail


def test_posted_run_is_read_only(client, pay_admin, staff, employee):
    h = pay_admin["headers"]
    setup_accounts(client, h)
    run = new_run(client, h)
    run_action(client, h, run["id"], "compute")
    run_action(client, h, run["id"], "post")

    for action in ("compute", "post"):
        r = client.post(f"{P}/runs/{run['id']}/{action}", headers=h)
        assert r.status_code == 409, (action, r.text)
    r = client.patch(f"{P}/runs/{run['id']}", headers=h, json={"notes": "x"})
    assert r.status_code == 409
    assert "Reopen it first" in r.text
    r = client.post(f"{P}/runs/{run['id']}/cancel", headers=h, json={"reason": "x"})
    assert r.status_code == 409
    r = client.delete(f"{P}/runs/{run['id']}", headers=h)
    assert r.status_code == 409

    # A profile change after posting leaves the posted payslips alone.
    body = {
        k: v
        for k, v in client.get(f"{P}/profiles/{staff['ama']['id']}", headers=h)
        .json()
        .items()
        if k
        in {
            "tax_id",
            "ssnit_number",
            "payment_method",
            "bank_name",
            "bank_branch",
            "bank_account_number",
            "mobile_money_number",
            "ssnit_exempt",
            "paye_exempt",
            "on_payroll",
        }
    }
    body.update(basic_salary="9000.00", components=[])
    r = client.put(f"{P}/profiles/{staff['ama']['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    run = client.get(f"{P}/runs/{run['id']}", headers=h).json()
    assert _slip(run, "Ama Owusu")["basic_salary"] == 3000.0


def test_mark_paid_then_reopen_removes_both_entries(client, db, pay_admin, staff):
    from api.v1.accounting.models import AccountMove

    h = pay_admin["headers"]
    setup_accounts(client, h)
    run = new_run(client, h)
    run_action(client, h, run["id"], "compute")
    run = run_action(client, h, run["id"], "post")
    options = client.get(f"{P}/options", headers=h).json()
    bank = next(j for j in options["payment_journals"] if j["code"] == "BNK")
    assert {j["type"] for j in options["payment_journals"]} <= {"bank", "cash"}

    # Not in the future, not before the month.
    r = client.post(
        f"{P}/runs/{run['id']}/mark-paid",
        headers=h,
        json={"paid_on": "2026-04-01", "journal_id": bank["id"]},
    )
    assert r.status_code == 422 and "paid_on" in r.text
    r = client.post(
        f"{P}/runs/{run['id']}/mark-paid",
        headers=h,
        json={"paid_on": "2026-01-31", "journal_id": bank["id"]},
    )
    assert r.status_code == 422
    salaries = next(j for j in options["journals"] if j["code"] == "SAL")
    r = client.post(
        f"{P}/runs/{run['id']}/mark-paid",
        headers=h,
        json={"paid_on": "2026-02-27", "journal_id": salaries["id"]},
    )
    assert r.status_code == 422 and "bank or cash" in r.text

    run = run_action(
        client,
        h,
        run["id"],
        "mark-paid",
        {"paid_on": "2026-02-27", "journal_id": bank["id"]},
    )
    assert run["state"] == "paid"
    assert run["paid_on"] == "2026-02-27"
    assert move_lines(db, run["payment_move"]["id"]) == {
        "2150": (D("4331.62"), D("0.00")),
        "1010": (D("0.00"), D("4331.62")),
    }
    moves = [run["move"]["id"], run["payment_move"]["id"]]

    # Reopening needs a reason.
    r = client.post(f"{P}/runs/{run['id']}/reopen", headers=h, json={"reason": " "})
    assert r.status_code == 422
    run = run_action(
        client, h, run["id"], "reopen", {"reason": "Kofi's loan was wrong"}
    )
    assert run["state"] == "draft"
    assert run["move"] is None and run["payment_move"] is None
    assert run["paid_on"] is None
    db.expire_all()
    assert db.query(AccountMove).filter(AccountMove.id.in_(moves)).count() == 0
    trail = thread(client, h, "pay_runs", run["id"])
    assert "Reopened (was paid): Kofi's loan was wrong" in trail
    assert "Journal entries removed:" in trail

    # Draft again: it can be computed and posted again.
    run_action(client, h, run["id"], "compute")
    run = run_action(client, h, run["id"], "post")
    assert run["state"] == "posted"


def test_stale_payslips_block_posting(client, pay_admin, staff, employee):
    h = pay_admin["headers"]
    setup_accounts(client, h)
    run = new_run(client, h)
    run_action(client, h, run["id"], "compute")
    # Someone new joins the payroll after computing.
    new_profile(client, h, employee("Esi", "Ansah").id, "1500.00")
    run = client.get(f"{P}/runs/{run['id']}", headers=h).json()
    assert any("Compute again" in p for p in run["post_problems"])
    r = client.post(f"{P}/runs/{run['id']}/post", headers=h)
    assert r.status_code == 409
    run = run_action(client, h, run["id"], "compute")
    assert run["totals"]["employees"] == 3
    assert run["post_problems"] == []
    assert "1 added" in thread(client, h, "pay_runs", run["id"])


def test_negative_net_is_refused_naming_the_employee(client, pay_admin, employee):
    h = pay_admin["headers"]
    new_profile(
        client,
        h,
        employee("Yaw", "Boateng").id,
        "1000.00",
        components=[
            {
                "kind": "deduction",
                "name": "Loan",
                "amount_type": "fixed",
                "amount": "2000",
            }
        ],
    )
    run = new_run(client, h)
    r = client.post(f"{P}/runs/{run['id']}/compute", headers=h)
    assert r.status_code == 409
    assert "Yaw Boateng (-1,111.13)" in r.text


def test_off_payroll_and_inactive_employees_are_left_out(
    client, db, pay_admin, staff, employee
):
    from api.v1.hr.models import EmployeeStatus

    h = pay_admin["headers"]
    new_profile(client, h, employee("Off", "Payroll").id, on_payroll=False)
    gone = employee("Gone", "Away")
    new_profile(client, h, gone.id)
    gone.status = EmployeeStatus.inactive
    db.commit()
    run = run_action(client, h, new_run(client, h)["id"], "compute")
    assert {s["employee"]["name"] for s in run["payslips"]} == {
        "Ama Owusu",
        "Kofi Mensah",
    }


def test_one_live_run_per_month_cancel_and_delete(client, pay_admin, staff):
    h = pay_admin["headers"]
    run = new_run(client, h, period="2026-02-14", pay_date="2026-02-27")
    assert run["period"] == "2026-02-01"
    r = client.post(
        f"{P}/runs",
        headers=h,
        json={"period": "2026-02-01", "pay_date": "2026-02-28"},
    )
    assert r.status_code == 422 and "period" in r.text
    r = client.post(
        f"{P}/runs", headers=h, json={"period": "2026-03-01", "pay_date": "2026-02-28"}
    )
    assert r.status_code == 422 and "pay_date" in r.text

    run = run_action(client, h, run["id"], "cancel", {"reason": "Wrong pay date"})
    assert run["state"] == "cancelled"
    r = client.post(f"{P}/runs/{run['id']}/compute", headers=h)
    assert r.status_code == 409
    # The month is free again.
    again = new_run(client, h)

    r = client.get(f"{P}/runs", headers=h, params={"state": "cancelled"})
    assert [i["id"] for i in r.json()["items"]] == [run["id"]]
    r = client.get(f"{P}/runs", headers=h, params={"q": "february 2026"})
    assert len(r.json()["items"]) == 2

    r = client.post(
        f"{P}/runs/bulk-delete", headers=h, json={"ids": [run["id"], again["id"]]}
    )
    assert r.json() == {"deleted": 2, "failed": []}


def test_bulk_delete_skips_posted_runs(client, pay_admin, staff):
    h = pay_admin["headers"]
    setup_accounts(client, h)
    posted = new_run(client, h)
    run_action(client, h, posted["id"], "compute")
    run_action(client, h, posted["id"], "post")
    draft = new_run(client, h, period="2026-03-01", pay_date="2026-03-27")
    r = client.post(
        f"{P}/runs/bulk-delete", headers=h, json={"ids": [posted["id"], draft["id"]]}
    )
    body = r.json()
    assert body["deleted"] == 1
    assert [f["label"] for f in body["failed"]] == ["Payroll February 2026"]

    r = client.get(f"{P}/runs", headers=h, params={"sort": "-net"})
    assert [i["title"] for i in r.json()["items"]] == ["Payroll February 2026"]
    assert r.json()["items"][0]["net"] == 4331.62


def test_runs_belong_to_their_company(client, pay_admin, staff, db):
    import uuid

    from api.v1.company.models import Company
    from tests.api.v1.payroll.conftest import make_pay_user

    h = pay_admin["headers"]
    run = new_run(client, h)
    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    stranger = make_pay_user(db, other, "Payroll Admin")
    r = client.get(f"{P}/runs/{run['id']}", headers=stranger["headers"])
    assert r.status_code == 404
    r = client.post(f"{P}/runs/{run['id']}/compute", headers=stranger["headers"])
    assert r.status_code == 404


def test_payroll_journal_must_be_a_general_journal(client, db, pay_admin, staff):
    """A pay run posts to a general journal; the bank or cash journal is for
    paying it. A bank journal is neither offered, saved nor posted to, and
    "Set up payroll accounts" replaces one stored before this rule."""
    from api.v1.accounting.models import Journal
    from api.v1.payroll.models import PaySettings

    h = pay_admin["headers"]
    s = setup_accounts(client, h)
    options = client.get(f"{P}/options", headers=h).json()
    assert {j["type"] for j in options["journals"]} == {"miscellaneous"}
    bank = next(j for j in options["payment_journals"] if j["code"] == "BNK")

    body = {
        "ssnit_enabled": True,
        "paye_enabled": True,
        "ssnit_employee_rate": "5.50",
        "ssnit_employer_rate": "13.00",
        "ssnit_tier1_rate": "13.50",
        "ssnit_tier2_rate": "5.00",
        "ssnit_cap": None,
        "journal_id": bank["id"],
        **{
            f"{k}_id": s[k]["id"]
            for k in s
            if k.endswith("_account") and isinstance(s[k], dict)
        },
    }
    r = client.put(f"{P}/settings", headers=h, json=body)
    assert r.status_code == 422, r.text
    assert "is a bank journal" in r.text and "Salaries (SAL)" in r.text

    # A bank journal saved before the rule: posting says what to change.
    row = db.get(PaySettings, s["id"])
    row.journal_id = db.query(Journal.id).filter(Journal.id == bank["id"]).scalar()
    db.commit()
    run = new_run(client, h)
    run = run_action(client, h, run["id"], "compute")
    assert any("is a bank journal" in p for p in run["post_problems"])
    run_action(client, h, run["id"], "post", status=409)
    # Saving the other settings keeps the stored journal rather than refusing.
    r = client.put(f"{P}/settings", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert "Payroll journal (a general journal)" in r.json()["missing"]

    s = setup_accounts(client, h)
    assert s["journal"]["name"] == "Salaries (SAL)"
    assert s["missing"] == []
    run = run_action(client, h, run["id"], "post")
    assert run["state"] == "posted"
