"""The application fee paid online (Phase 10) through the development
sandbox gateway: charged only on applications sent from the website, paid
from the family's status page, booked Dr clearing / Cr application fees,
"pay before review", waiving, and a second payment held for a refund."""

from decimal import Decimal
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import pytest

from .conftest import (
    A,
    apply,
    call,
    get,
    make_user,
    move,
    new_application,
    post,
    put,
    thread,
)


@pytest.fixture(autouse=True)
def sandbox_on(monkeypatch):
    from core.config import config

    monkeypatch.setattr(config, "ONLINE_PAYMENTS_SANDBOX", True)


@pytest.fixture
def online(client, db, company):
    """Online payments on with the sandbox, run by a Fees Manager."""
    fees = make_user(db, company, ("fees", "Fees Manager"))
    h = fees["headers"]
    r = client.post("/fees/online/settings/setup-accounts", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    r = client.put(
        "/fees/online/settings",
        headers=h,
        json={
            "enabled": True,
            "provider": "sandbox",
            "journal_id": body["journal"]["id"],
            "charges_account_id": body["charges_account"]["id"],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["ready"] is True, r.json()["problems"]
    return fees


@pytest.fixture
def fee_form(client, manager, open_form, online):
    """Applications open with a fee of 150.00."""
    h = manager["headers"]
    account = post(client, h, "/settings/fee-account", None, 200)
    settings = get(client, h, "/settings")
    assert settings["online_payments_ready"] is True
    return put(
        client,
        h,
        "/settings",
        {
            "is_open": True,
            "intake_label": settings["intake_label"],
            "academic_year_id": settings["academic_year"]["id"],
            "grade_level_ids": [g["id"] for g in settings["grade_levels"]],
            "documents": [
                {"label": d["label"], "required": d["required"]}
                for d in settings["documents"]
            ],
            "application_fee": "150.00",
            "fee_income_account_id": account["id"],
        },
    )


def keys(result) -> tuple[str, str]:
    q = parse_qs(urlparse(result["status_path"]).query)
    return q["ref"][0], q["token"][0]


def status(client, host, ref, token, payment=None):
    params = {"ref": ref, "token": token}
    if payment:
        params["payment"] = payment
    return call(
        client, "GET", {"X-Site-Host": host}, f"{A}/public/status", 200, params=params
    )


def start(client, host, ref, token, expect=200, **extra):
    return call(
        client,
        "POST",
        {"X-Site-Host": host},
        f"{A}/public/pay",
        expect,
        json={"ref": ref, "token": token, **extra},
    )


def sandbox(client, reference, action="pay"):
    r = client.post(
        f"/online_payments/public/sandbox/{reference}", json={"action": action}
    )
    assert r.status_code == 200, r.text
    return r.json()


def application_id(client, h, ref):
    rows = get(client, h, "/applications", q=ref)["items"]
    assert len(rows) == 1
    return rows[0]["id"]


def test_settings_need_an_income_account(client, manager, open_form):
    h = manager["headers"]
    settings = get(client, h, "/settings")
    body = put(
        client,
        h,
        "/settings",
        {
            "is_open": True,
            "academic_year_id": settings["academic_year"]["id"],
            "grade_level_ids": [g["id"] for g in settings["grade_levels"]],
            "application_fee": "100",
        },
        422,
    )
    assert "Income account is required" in str(body)
    account = post(client, h, "/settings/fee-account", None, 200)
    assert account["name"] == "4180 Application fees"
    assert post(client, h, "/settings/fee-account", None, 200)["id"] == account["id"]


def test_online_application_pays_its_fee(
    client, db, manager, host, school, fee_form, sent
):
    result = apply(client, host, school)
    ref, token = keys(result)
    page = status(client, host, ref, token)
    assert page["fee"]["state"] == "unpaid" and page["fee"]["amount"] == 150
    assert page["fee"]["can_pay_online"] is True and page["fee"]["test_mode"] is True

    # The office's own applications are not charged.
    h = manager["headers"]
    typed = new_application(client, h, school)
    assert typed["fee_state"] == "not_required"

    started = start(client, host, ref, token)
    assert "/pay/sandbox?reference=" in started["redirect_url"]
    pay_ref = started["reference"]
    back = sandbox(client, pay_ref)["redirect_url"]
    assert back.endswith(f"&payment={pay_ref}") and "/apply/status?" in back

    page = status(client, host, ref, token, payment=pay_ref)
    assert page["fee"]["state"] == "paid" and page["fee"]["can_pay_online"] is False
    assert page["fee"]["payment"]["status"] == "paid"
    start(client, host, ref, token, expect=409)

    app_id = application_id(client, h, ref)
    full = get(client, h, f"/applications/{app_id}")
    assert full["fee_state"] == "paid" and full["fee_reference"] == pay_ref
    assert full["fee_paid_at"] is not None and full["can_waive_fee"] is False
    assert "Application fee of GHS 150.00 paid online" in thread(
        client, h, "adm_applications", app_id
    )
    paid = get(client, h, "/applications", fee_state="paid")["items"]
    assert [r["id"] for r in paid] == [app_id]

    # Booked: Dr clearing / Cr application fees, 150 each.
    from api.v1.accounting.models import AccountMove
    from api.v1.admissions.models import AdmApplication

    db.expire_all()
    row = db.get(AdmApplication, UUID(app_id))
    move_row = db.get(AccountMove, row.fee_move_id)
    sides = sorted(
        (line.account.code, Decimal(line.debit), Decimal(line.credit))
        for line in move_row.lines
    )
    assert sides == [
        ("1180", Decimal("150.00"), Decimal("0.00")),
        ("4180", Decimal("0.00"), Decimal("150.00")),
    ]


def test_fee_before_review_blocks_until_paid_or_waived(
    client, manager, officer, host, school, fee_form, sent
):
    h = manager["headers"]
    settings = get(client, h, "/settings")
    put(
        client,
        h,
        "/settings",
        {
            "is_open": True,
            "intake_label": settings["intake_label"],
            "academic_year_id": settings["academic_year"]["id"],
            "grade_level_ids": [g["id"] for g in settings["grade_levels"]],
            "application_fee": "150.00",
            "documents": [
                {"label": d["label"], "required": d["required"]}
                for d in settings["documents"]
            ],
            "fee_income_account_id": settings["fee_income_account"]["id"],
            "fee_before_review": True,
        },
    )
    ref, _token = keys(apply(client, host, school))
    app_id = application_id(client, h, ref)
    full = get(client, h, f"/applications/{app_id}")
    steps = {s["status"]: s for s in full["next_steps"]}
    assert "hasn't been paid" in (steps["under_review"]["blocked"] or "")
    body = move(client, h, app_id, "under_review", status=(409, 422))
    assert "hasn't been paid" in str(body)

    # Waiving needs ``decide`` and a reason.
    post(
        client,
        officer["headers"],
        f"/applications/{app_id}/waive-fee",
        {"reason": "Staff child"},
        403,
    )
    post(client, h, f"/applications/{app_id}/waive-fee", {"reason": " "}, 422)
    waived = post(
        client, h, f"/applications/{app_id}/waive-fee", {"reason": "Staff child"}, 200
    )
    assert waived["fee_state"] == "waived" and waived["fee_waived_reason"] == (
        "Staff child"
    )
    post(client, h, f"/applications/{app_id}/waive-fee", {"reason": "again"}, 409)
    assert "waived. Reason: Staff child" in thread(
        client, h, "adm_applications", app_id
    )
    assert move(client, h, app_id, "under_review")["status"] == "under_review"


def test_second_payment_is_held_and_refunded(
    client, db, manager, host, school, fee_form, online, sent
):
    ref, token = keys(apply(client, host, school))
    # Two tabs: both start a payment before either is paid.
    first = start(client, host, ref, token)["reference"]
    second = start(client, host, ref, token)["reference"]
    sandbox(client, first)
    sandbox(client, second)

    fh = online["headers"]
    rows = {
        r["reference"]: r
        for r in call(
            client,
            "GET",
            fh,
            "/fees/online/payments",
            200,
            params={"purpose": "application_fee"},
        )["items"]
    }
    assert rows[first]["status"] == "paid" and rows[first]["credit_amount"] == 0
    held = rows[second]
    assert held["credit_amount"] == 150 and held["credit_state"] == "open"
    detail = call(client, "GET", fh, f"/fees/online/payments/{held['id']}", 200)
    assert detail["actions"]["refund"] is True
    assert detail["actions"]["apply_credit"] is False
    assert detail["result_path"].startswith("/admissions/applications/")

    out = call(
        client,
        "POST",
        fh,
        f"/fees/online/payments/{held['id']}/refund",
        200,
        json={"reason": "Paid twice"},
    )
    assert out["credit_state"] == "refunded"

    from api.v1.accounting.models import AccountMove
    from api.v1.online_payments.models import OpayTransaction

    db.expire_all()
    txn = db.query(OpayTransaction).filter_by(reference=second).one()
    refund = db.get(AccountMove, txn.refund_move_id)
    sides = sorted(
        (line.account.code, Decimal(line.debit), Decimal(line.credit))
        for line in refund.lines
    )
    assert sides == [
        ("1180", Decimal("0.00"), Decimal("150.00")),
        ("4180", Decimal("150.00"), Decimal("0.00")),
    ]
    app_id = application_id(client, manager["headers"], ref)
    assert "held for a refund" in thread(
        client, manager["headers"], "adm_applications", app_id
    )


def test_form_tells_the_family_about_the_fee(client, host, fee_form):
    info = call(client, "GET", {"X-Site-Host": host}, f"{A}/public/info", 200)
    assert info["application_fee"] == 150
    assert info["currency"] and info["fee_payable_online"] is True


def test_no_fee_when_online_payments_off(client, host, school, open_form, sent):
    info = call(client, "GET", {"X-Site-Host": host}, f"{A}/public/info", 200)
    assert info["application_fee"] is None and info["fee_payable_online"] is False
    ref, token = keys(apply(client, host, school))
    assert status(client, host, ref, token)["fee"] is None
    start(client, host, ref, token, expect=409)


def test_closed_application_cannot_pay(client, manager, host, school, fee_form, sent):
    ref, token = keys(apply(client, host, school))
    h = manager["headers"]
    app_id = application_id(client, h, ref)
    move(client, h, app_id, "withdrawn", note="Moved away")
    page = status(client, host, ref, token)
    assert page["fee"]["can_pay_online"] is False
    body = start(client, host, ref, token, expect=409)
    assert "closed" in str(body)
    start(client, host, ref, "wrong-token", expect=404)
