"""Employee pay profiles and their components."""

from tests.api.v1.payroll.conftest import (
    P,
    new_profile,
    new_run,
    profile_body,
    run_action,
    thread,
)


def test_create_read_and_list(client, pay_manager, employee):
    h = pay_manager["headers"]
    ama = employee("Ama", "Owusu")
    kofi = employee("Kofi", "Mensah")
    body = profile_body(
        ama.id,
        "2500.50",
        components=[
            {
                "kind": "allowance",
                "name": "  Transport ",
                "amount_type": "fixed",
                "amount": "300",
            },
            {
                "kind": "deduction",
                "name": "Provident fund",
                "amount_type": "percent",
                "amount": "5",
                "before_tax": True,
                "start_month": "2026-01-17",
            },
        ],
    )
    r = client.post(f"{P}/profiles", headers=h, json=body)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["employee"]["name"] == "Ama Owusu"
    assert p["basic_salary"] == 2500.5
    assert [c["name"] for c in p["components"]] == ["Transport", "Provident fund"]
    # Months are kept as the first of the month.
    assert p["components"][1]["start_month"] == "2026-01-01"

    new_profile(client, h, kofi.id, payment_method="cash")
    # The employee picker offers only employees with no profile yet.
    r = client.get(f"{P}/profiles/employee-options", headers=h)
    assert {o["id"] for o in r.json()}.isdisjoint({str(ama.id), str(kofi.id)})

    r = client.get(f"{P}/profiles", headers=h, params={"sort": "employee"})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["employee"]["name"] for i in items] == ["Kofi Mensah", "Ama Owusu"]
    ama_row = items[1]
    assert (ama_row["allowances"], ama_row["deductions"]) == (1, 1)

    r = client.get(f"{P}/profiles", headers=h, params={"q": "owusu"})
    assert [i["employee"]["name"] for i in r.json()["items"]] == ["Ama Owusu"]
    r = client.get(f"{P}/profiles", headers=h, params={"payment_method": "cash"})
    assert [i["employee"]["name"] for i in r.json()["items"]] == ["Kofi Mensah"]
    r = client.get(f"{P}/profiles", headers=h, params={"sort": "-basic_salary"})
    assert [i["basic_salary"] for i in r.json()["items"]] == [3000.0, 2500.5]


def test_payment_details_required_together(client, pay_manager, employee):
    h = pay_manager["headers"]
    emp = employee()
    r = client.post(
        f"{P}/profiles",
        headers=h,
        json=profile_body(emp.id, bank_name=None, bank_account_number="  "),
    )
    assert r.status_code == 422, r.text
    # Both missing fields are named at once.
    assert "bank_name" in r.text and "bank_account_number" in r.text

    r = client.post(
        f"{P}/profiles",
        headers=h,
        json=profile_body(emp.id, payment_method="mobile_money"),
    )
    assert r.status_code == 422
    assert "mobile_money_number" in r.text

    # Mobile money: the bank details sent along are dropped.
    p = new_profile(
        client,
        h,
        emp.id,
        payment_method="mobile_money",
        mobile_money_number="0241234567",
    )
    assert p["bank_name"] is None and p["bank_account_number"] is None
    assert p["mobile_money_number"] == "0241234567"


def test_validation(client, pay_manager, employee):
    h = pay_manager["headers"]
    emp = employee()

    def post(**extra):
        return client.post(
            f"{P}/profiles", headers=h, json=profile_body(emp.id, **extra)
        )

    assert post(basic_salary="-1").status_code == 422
    assert post(basic_salary="100.555").status_code == 422  # refused, not rounded
    assert post(basic_salary="1000000000000").status_code == 422
    r = post(
        components=[
            {
                "kind": "allowance",
                "name": "X",
                "amount_type": "percent",
                "amount": "150",
            }
        ]
    )
    assert r.status_code == 422
    assert "components.0.amount" in r.text
    r = post(
        components=[
            {
                "kind": "deduction",
                "name": "Loan",
                "amount_type": "fixed",
                "amount": "100",
                "start_month": "2026-05-01",
                "end_month": "2026-03-01",
            }
        ]
    )
    assert r.status_code == 422
    assert "components.0.end_month" in r.text

    new_profile(client, h, emp.id)
    r = post()
    assert r.status_code == 422
    assert "already has a pay profile" in r.text


def test_update_logs_every_change(client, pay_manager, employee):
    h = pay_manager["headers"]
    p = new_profile(client, h, employee("Yaw", "Boateng").id)
    body = profile_body(
        p["employee"]["id"],
        "3200.00",
        payment_method="cash",
        paye_exempt=True,
        components=[
            {
                "kind": "allowance",
                "name": "Housing",
                "amount_type": "percent",
                "amount": "10",
                "taxable": False,
            }
        ],
    )
    body.pop("employee_id")
    r = client.put(f"{P}/profiles/{p['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["payment_method"] == "cash"
    assert out["bank_name"] is None  # not kept on a cash profile
    trail = thread(client, h, "pay_employee_profiles", p["id"])
    assert "Basic salary: 3,000.00 → 3,200.00" in trail
    assert "Payment method: Bank → Cash" in trail
    assert "PAYE exempt: No → Yes" in trail
    assert "Housing" in trail


def test_delete_refused_once_paid_through_a_run(client, pay_admin, employee):
    h = pay_admin["headers"]
    kept = new_profile(client, h, employee("Kojo", "Antwi").id)
    run = new_run(client, h)
    run_action(client, h, run["id"], "compute")
    spare = new_profile(client, h, employee("Esi", "Ansah").id)

    r = client.delete(f"{P}/profiles/{kept['id']}", headers=h)
    assert r.status_code == 409, r.text
    assert "Take them off the payroll instead" in r.text

    r = client.post(
        f"{P}/profiles/bulk-delete",
        headers=h,
        json={"ids": [kept["id"], spare["id"]]},
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["deleted"] == 1
    assert [f["label"] for f in result["failed"]] == ["Kojo Antwi"]

    # Cancelling the run frees the profile.
    run_action(client, h, run["id"], "cancel", {"reason": "Started over"})
    r = client.delete(f"{P}/profiles/{kept['id']}", headers=h)
    assert r.status_code == 204, r.text
