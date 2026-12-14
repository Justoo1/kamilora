"""Payroll settings and PAYE band sets."""

from tests.api.v1.payroll.conftest import (
    P,
    new_profile,
    new_run,
    run_action,
    setup_accounts,
    thread,
)


def _settings_body(**changes):
    body = {
        "ssnit_enabled": True,
        "paye_enabled": True,
        "ssnit_employee_rate": "5.50",
        "ssnit_employer_rate": "13.00",
        "ssnit_tier1_rate": "13.50",
        "ssnit_tier2_rate": "5.00",
        "ssnit_cap": None,
    }
    body.update(changes)
    return body


def test_new_company_gets_ghana_defaults_and_2024_bands(client, pay_user):
    r = client.get(f"{P}/settings", headers=pay_user["headers"])
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["ssnit_enabled"], s["paye_enabled"]) == (True, True)
    assert (
        s["ssnit_employee_rate"],
        s["ssnit_employer_rate"],
        s["ssnit_tier1_rate"],
        s["ssnit_tier2_rate"],
    ) == (5.5, 13.0, 13.5, 5.0)
    assert s["ssnit_cap"] is None
    # The default chart's 5100 Salaries & Wages is picked up; the rest wait
    # for "Set up payroll accounts".
    assert s["salaries_expense_account"]["code"] == "5100"
    assert s["journal"] is None
    assert "Payroll journal" in " ".join(s["missing"])

    r = client.get(f"{P}/tax-bands", headers=pay_user["headers"])
    assert r.status_code == 200, r.text
    (band_set,) = r.json()
    assert band_set["effective_from"] == "2024-01-01"
    assert band_set["is_current"] is True
    assert [(b["width"], b["rate"]) for b in band_set["bands"]] == [
        (490.0, 0.0),
        (110.0, 5.0),
        (130.0, 10.0),
        (3166.67, 17.5),
        (16000.0, 25.0),
        (30520.0, 30.0),
        (None, 35.0),
    ]
    assert [(b["lower"], b["upper"]) for b in band_set["bands"]][:3] == [
        (0.0, 490.0),
        (490.0, 600.0),
        (600.0, 730.0),
    ]
    assert band_set["bands"][-1]["upper"] is None


def test_setup_accounts_fills_every_account_and_the_journal(client, pay_admin):
    h = pay_admin["headers"]
    s = setup_accounts(client, h)
    assert s["missing"] == []
    assert s["journal"]["name"] == "Salaries (SAL)"
    codes = {
        k: s[k]["code"]
        for k in (
            "salaries_expense_account",
            "employer_ssnit_expense_account",
            "paye_payable_account",
            "tier1_payable_account",
            "tier2_payable_account",
            "deductions_payable_account",
            "net_payable_account",
        )
    }
    assert codes == {
        "salaries_expense_account": "5100",
        "employer_ssnit_expense_account": "5110",
        "paye_payable_account": "2110",
        "tier1_payable_account": "2120",
        "tier2_payable_account": "2130",
        "deductions_payable_account": "2140",
        "net_payable_account": "2150",
    }
    # Running it again changes nothing.
    assert setup_accounts(client, h) == s


def test_settings_validation_reports_every_problem(client, pay_admin):
    h = pay_admin["headers"]
    r = client.put(
        f"{P}/settings",
        headers=h,
        json=_settings_body(ssnit_tier2_rate="6.00"),
    )
    assert r.status_code == 422, r.text
    assert "ssnit_tier2_rate" in r.text
    assert "add up" in r.text

    r = client.put(f"{P}/settings", headers=h, json=_settings_body(ssnit_cap="0"))
    assert r.status_code == 422
    assert "ssnit_cap" in r.text

    r = client.put(
        f"{P}/settings", headers=h, json=_settings_body(ssnit_employee_rate="101")
    )
    assert r.status_code == 422


def _settings_id(db, company):
    from api.v1.payroll.models import PaySettings

    return (
        db.query(PaySettings.id).filter(PaySettings.company_id == company.id).scalar()
    )


def test_settings_changes_are_on_the_audit_trail(client, db, company, pay_admin):
    h = pay_admin["headers"]
    r = client.put(
        f"{P}/settings",
        headers=h,
        json=_settings_body(ssnit_cap="35000.00", paye_enabled=False),
    )
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["ssnit_cap"] == 35000.0
    assert s["paye_enabled"] is False
    # An account not sent is cleared: PUT is a full replace.
    assert s["salaries_expense_account"] is None
    trail = thread(client, h, "pay_settings", _settings_id(db, company))
    assert "PAYE: Yes → No" in trail
    assert "Monthly cap on insurable earnings: no cap → 35,000.00" in trail
    assert "Salaries expense account: 5100" in trail


def test_settings_refuse_another_companys_account(client, db, pay_admin):
    import uuid

    from api.v1.accounting.models import Account
    from api.v1.accounting.seed import _seed_company
    from api.v1.company.models import Company

    stranger = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(stranger)
    db.flush()
    _seed_company(db, stranger.id, stranger.company_name)
    db.commit()
    other = (
        db.query(Account)
        .filter(Account.company_id == stranger.id, Account.code == "5100")
        .one()
    )
    r = client.put(
        f"{P}/settings",
        headers=pay_admin["headers"],
        json=_settings_body(salaries_expense_account_id=str(other.id)),
    )
    assert r.status_code == 422, r.text
    assert "salaries_expense_account_id" in r.text


# ── Tax band sets ─────────────────────────────────────────────────────────────


def _bands(*pairs):
    return [{"width": w, "rate": r} for w, r in pairs]


def test_band_set_crud_and_current(client, pay_admin):
    h = pay_admin["headers"]
    body = {
        "name": "GRA 2026",
        "effective_from": "2026-01-01",
        "bands": _bands(("500", "0"), ("1000", "10"), (None, "25")),
    }
    r = client.post(f"{P}/tax-bands", headers=h, json=body)
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["is_current"] is True
    assert [(b["lower"], b["upper"]) for b in new["bands"]] == [
        (0.0, 500.0),
        (500.0, 1500.0),
        (1500.0, None),
    ]
    sets = client.get(f"{P}/tax-bands", headers=h).json()
    assert [s["effective_from"] for s in sets] == ["2026-01-01", "2024-01-01"]
    assert [s["is_current"] for s in sets] == [True, False]

    # Same effective date twice: refused on the field.
    r = client.post(f"{P}/tax-bands", headers=h, json=body)
    assert r.status_code == 422, r.text
    assert "effective_from" in r.text

    body["name"] = "GRA 2026 (corrected)"
    body["bands"] = _bands(("490", "0"), (None, "20"))
    r = client.put(f"{P}/tax-bands/{new['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "GRA 2026 (corrected)"
    assert len(r.json()["bands"]) == 2

    r = client.delete(f"{P}/tax-bands/{new['id']}", headers=h)
    assert r.status_code == 204
    assert len(client.get(f"{P}/tax-bands", headers=h).json()) == 1


def test_band_set_validation(client, pay_admin):
    h = pay_admin["headers"]

    def post(bands):
        return client.post(
            f"{P}/tax-bands",
            headers=h,
            json={"name": "Bad", "effective_from": "2027-01-01", "bands": bands},
        )

    # Only the last band may be open-ended.
    r = post(_bands((None, "0"), (None, "10")))
    assert r.status_code == 422
    assert "bands.0.width" in r.text
    # The last band must be open-ended.
    r = post(_bands(("100", "0"), ("200", "10")))
    assert r.status_code == 422
    assert "bands.1.width" in r.text
    # Widths above zero; rates 0–100.
    r = post(_bands(("0", "0"), (None, "10")))
    assert r.status_code == 422
    r = post(_bands(("100", "0"), (None, "101")))
    assert r.status_code == 422
    # At least one band.
    r = post([])
    assert r.status_code == 422


def test_band_set_used_by_a_run_cant_be_deleted(client, pay_admin, employee):
    h = pay_admin["headers"]
    new_profile(client, h, employee().id)
    run = new_run(client, h)
    run_action(client, h, run["id"], "compute")
    (band_set,) = client.get(f"{P}/tax-bands", headers=h).json()
    assert band_set["runs"] == 1
    r = client.delete(f"{P}/tax-bands/{band_set['id']}", headers=h)
    assert r.status_code == 409, r.text
