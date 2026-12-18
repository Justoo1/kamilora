"""School fees paid online through the sandbox gateway: starting from the
portal, booking a receipt once, the payer's charge, credit for money that
went nowhere (applied or refunded), a voided online receipt, failures and
amounts that don't match."""

from dataclasses import replace
from decimal import Decimal

import pytest

from .conftest import (
    F,
    P,
    fget,
    fpost,
    online_settings,
    pay,
    sandbox,
    start_portal,
    thread,
    txn,
)


def options(client, headers, student_id):
    r = client.get(f"{P}/my/students/{student_id}/fees/pay-options", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_portal_payment_makes_one_receipt(client, db, fee_manager, billed, kwame):
    kofi, bill = billed["kofi"], billed["bill"]
    opts = options(client, kwame, kofi["id"])
    assert opts["available"] is True and opts["test_mode"] is True
    assert [b["id"] for b in opts["bills"]] == [bill["id"]]
    assert opts["total_owed"] == bill["balance"]
    assert opts["pending"] is None

    started = start_portal(client, kwame, kofi["id"], "1000", [bill["id"]])
    assert "/pay/sandbox?reference=" in started["redirect_url"]
    ref = started["reference"]
    row = txn(db, ref)
    assert row.status.value == "pending" and row.started_via.value == "portal"
    assert Decimal(row.total) == Decimal("1000.00") and Decimal(row.charge) == 0

    # A payment started in the last half hour is shown to the family.
    assert options(client, kwame, kofi["id"])["pending"]["reference"] == ref

    done = sandbox(client, ref, "pay")
    assert done["status"] == "paid"
    assert done["redirect_url"].endswith(f"/portal/payments/{ref}?student={kofi['id']}")

    status = client.get(f"{P}/my/payments/{ref}", headers=kwame).json()
    assert status["status"] == "paid" and status["result_label"].startswith("RCT/")

    h = fee_manager["headers"]
    b = fget(client, h, f"/bills/{bill['id']}")
    assert b["balance"] == bill["balance"] - 1000 and b["state"] == "partly_paid"
    receipts = fget(client, h, "/receipts", student_id=kofi["id"])["items"]
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt["journal"]["name"] == "Online payments"
    assert receipt["reference"] == ref and receipt["online_transaction_id"]

    # Asking again (webhook, return page, sweep) books nothing more.
    from api.v1.online_payments.services.confirm import confirm

    confirm(db, txn(db, ref))
    assert len(fget(client, h, "/receipts", student_id=kofi["id"])["items"]) == 1

    detail = fget(client, h, f"/online/payments/{row.id}")
    assert detail["status"] == "paid" and detail["result_label"] == receipt["number"]
    assert detail["result_path"] == f"/fees/receipts/{receipt['id']}"
    assert detail["channel"] == "mobile_money" and detail["gateway_fee"] == 19.5
    trail = thread(client, h, "opay_transactions", str(row.id))
    assert "started from the family portal" in trail
    assert f"Receipt {receipt['number']} made for Kofi Mensah" in trail
    assert "Paid online, reference" in thread(client, h, "fee_receipts", receipt["id"])


def test_payer_bears_the_charge(client, db, fee_manager, billed, kwame):
    h = fee_manager["headers"]
    r = client.put(
        f"{F}/online/settings",
        headers=h,
        json=online_settings(client, h, payer_bears_charge=True, charge_percent="1.95"),
    )
    assert r.status_code == 200, r.text
    kofi = billed["kofi"]
    assert options(client, kwame, kofi["id"])["payer_bears_charge"] is True
    ref = start_portal(client, kwame, kofi["id"], "1000")["reference"]
    row = txn(db, ref)
    # 1000 / (1 − 0.0195) = 1019.887… → 1019.89, rounded up to the pesewa.
    assert (Decimal(row.charge), Decimal(row.total)) == (
        Decimal("19.89"),
        Decimal("1019.89"),
    )
    sandbox(client, ref, "pay")
    row = txn(db, ref)
    assert row.status.value == "paid" and row.charge_move_id is not None
    receipt = fget(client, h, "/receipts", student_id=kofi["id"])["items"][0]
    assert receipt["amount"] == 1000


def test_declined_payment_books_nothing(client, db, fee_manager, billed, kwame):
    kofi = billed["kofi"]
    ref = start_portal(client, kwame, kofi["id"], "500")["reference"]
    assert sandbox(client, ref, "decline")["status"] == "failed"
    status = client.get(f"{P}/my/payments/{ref}", headers=kwame).json()
    assert status["status"] == "failed"
    h = fee_manager["headers"]
    assert fget(client, h, "/receipts", student_id=kofi["id"])["items"] == []
    row = txn(db, ref)
    assert client.delete(f"{F}/online/payments/{row.id}", headers=h).status_code == 204


def test_paid_payment_cannot_be_deleted(client, db, fee_manager, billed, kwame):
    ref = start_portal(client, kwame, billed["kofi"]["id"], "100")["reference"]
    sandbox(client, ref, "pay")
    r = client.delete(
        f"{F}/online/payments/{txn(db, ref).id}", headers=fee_manager["headers"]
    )
    assert r.status_code == 409 and "took no money" in r.text


def test_more_than_owed_and_below_minimum_are_refused(client, billed, kwame):
    kofi, bill = billed["kofi"], billed["bill"]
    r = client.post(
        f"{P}/my/students/{kofi['id']}/fees/pay",
        headers=kwame,
        json={"amount": f"{bill['balance'] + 1:.2f}", "bill_ids": []},
    )
    assert r.status_code == 422 and "more than is owed" in r.text
    r = client.post(
        f"{P}/my/students/{kofi['id']}/fees/pay",
        headers=kwame,
        json={"amount": "0.50", "bill_ids": []},
    )
    assert r.status_code == 422 and "smallest amount" in r.text


def test_other_familys_child_and_payment_are_not_found(client, billed, kwame, efua):
    kofi = billed["kofi"]
    r = client.get(f"{P}/my/students/{kofi['id']}/fees/pay-options", headers=efua)
    assert r.status_code == 404
    start_portal(client, efua, kofi["id"], "100", status=404)
    ref = start_portal(client, kwame, kofi["id"], "100")["reference"]
    assert client.get(f"{P}/my/payments/{ref}", headers=efua).status_code == 404


def test_off_is_unavailable(client, fee_manager, billed, kwame):
    h = fee_manager["headers"]
    r = client.put(
        f"{F}/online/settings",
        headers=h,
        json=online_settings(client, h, enabled=False),
    )
    assert r.status_code == 200, r.text
    kofi = billed["kofi"]
    assert options(client, kwame, kofi["id"])["available"] is False
    r = client.post(
        f"{P}/my/students/{kofi['id']}/fees/pay",
        headers=kwame,
        json={"amount": "100", "bill_ids": []},
    )
    assert r.status_code == 409 and "isn't available" in r.text
    fees = client.get(f"{P}/my/students/{kofi['id']}/fees", headers=kwame).json()
    assert fees["pay_online"] is False


def paid_twice(client, db, bursar, billed, kwame):
    """The family pays the whole bill online after 1,000 was taken in cash
    while they were on the payment page: 1,000 is held as credit."""
    kofi, bill = billed["kofi"], billed["bill"]
    owed = bill["balance"]
    ref = start_portal(client, kwame, kofi["id"], f"{owed:.2f}", [bill["id"]])[
        "reference"
    ]
    pay(client, bursar["headers"], kofi["id"], "1000", billed["journals"]["cash"]["id"])
    sandbox(client, ref, "pay")
    return txn(db, ref)


def test_paid_at_the_office_meanwhile_becomes_credit(
    client, db, fee_manager, bursar, billed, kwame
):
    row = paid_twice(client, db, bursar, billed, kwame)
    kofi, bill = billed["kofi"], billed["bill"]
    assert row.status.value == "paid"
    assert row.credit_state.value == "open"
    assert Decimal(row.credit_amount) == Decimal("1000.00")
    assert row.credit_payment_id is not None
    h = fee_manager["headers"]
    assert fget(client, h, f"/bills/{bill['id']}")["state"] == "paid"
    assert fget(client, h, f"/students/{kofi['id']}")["credit_held"] == 1000
    fees = client.get(f"{P}/my/students/{kofi['id']}/fees", headers=kwame).json()
    assert fees["credit_held"] == 1000

    flagged = fget(client, h, "/online/payments", attention=True)["items"]
    assert [p["reference"] for p in flagged] == [row.reference]
    assert fget(client, h, "/online/payments/summary")["attention"] == 1
    detail = fget(client, h, f"/online/payments/{row.id}")
    assert detail["actions"]["apply_credit"] and detail["actions"]["refund"]
    assert "held as credit" in thread(client, h, "opay_transactions", str(row.id))
    assert "held as credit" in thread(client, h, "sch_students", kofi["id"])


def test_credit_is_applied_to_a_later_bill(
    client, db, fee_manager, bursar, fee_viewer, billed, kwame
):
    row = paid_twice(client, db, bursar, billed, kwame)
    first_credit = row.credit_payment_id
    h = fee_manager["headers"]
    kofi = billed["kofi"]
    extra = fpost(
        client,
        h,
        "/bills/extra",
        {
            "student_id": kofi["id"],
            "lines": [
                {"fee_item_id": billed["items"]["Transport"]["id"], "amount": "600"}
            ],
        },
    )
    url = f"{F}/online/payments/{row.id}/apply-credit"
    body = {"bill_ids": [extra["id"]], "amount": "600"}
    assert client.post(url, headers=fee_viewer["headers"], json=body).status_code == 403
    r = client.post(url, headers=bursar["headers"], json={**body, "amount": "700"})
    assert r.status_code == 422 and "more than is owed" in r.text
    r = client.post(url, headers=bursar["headers"], json={**body, "amount": "1200"})
    assert r.status_code == 422 and "more than the credit held" in r.text
    r = client.post(url, headers=bursar["headers"], json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["credit_amount"] == 400 and out["credit_state"] == "open"
    assert fget(client, h, f"/bills/{extra['id']}")["state"] == "paid"
    assert fget(client, h, f"/students/{kofi['id']}")["credit_held"] == 400

    from api.v1.accounting.models import Payment

    db.expire_all()
    assert db.get(Payment, first_credit).state.value == "cancelled"
    rest = txn(db, row.reference).credit_payment_id
    assert rest != first_credit and db.get(Payment, rest).state.value == "posted"
    receipts = fget(client, h, "/receipts", student_id=kofi["id"])["items"]
    from_credit = [r for r in receipts if r["amount"] == 600]
    assert len(from_credit) == 1 and from_credit[0]["online_transaction_id"]


def test_credit_is_refunded(client, db, fee_manager, bursar, fee_viewer, billed, kwame):
    row = paid_twice(client, db, bursar, billed, kwame)
    url = f"{F}/online/payments/{row.id}/refund"
    for h in (bursar["headers"], fee_viewer["headers"]):
        r = client.post(url, headers=h, json={"reason": "Paid twice"})
        assert r.status_code == 403
    mh = fee_manager["headers"]
    assert client.post(url, headers=mh, json={"reason": "  "}).status_code == 422
    r = client.post(url, headers=mh, json={"reason": "Paid at the office too"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["credit_state"] == "refunded" and out["refund_amount"] == 1000
    assert out["refund_reason"] == "Paid at the office too"
    assert out["actions"]["refund"] is False

    from api.v1.accounting.models import Payment

    db.expire_all()
    assert db.get(Payment, row.credit_payment_id).state.value == "cancelled"
    assert fget(client, mh, f"/students/{billed['kofi']['id']}")["credit_held"] == 0
    assert fget(client, mh, "/online/payments/summary")["attention"] == 0
    r = client.post(url, headers=mh, json={"reason": "again"})
    assert r.status_code == 409


def test_voiding_an_online_receipt_holds_the_money_as_credit(
    client, db, fee_manager, billed, kwame
):
    kofi = billed["kofi"]
    ref = start_portal(client, kwame, kofi["id"], "800")["reference"]
    sandbox(client, ref, "pay")
    h = fee_manager["headers"]
    receipt = fget(client, h, "/receipts", student_id=kofi["id"])["items"][0]
    r = client.post(
        f"{F}/receipts/{receipt['id']}/void",
        headers=h,
        json={"reason": "Put on the wrong child"},
    )
    assert r.status_code == 200, r.text
    row = txn(db, ref)
    assert row.credit_state.value == "open"
    assert Decimal(row.credit_amount) == Decimal("800.00")
    assert fget(client, h, f"/students/{kofi['id']}")["credit_held"] == 800
    assert "voided" in thread(client, h, "opay_transactions", str(row.id))


def test_amount_mismatch_needs_attention(
    client, db, monkeypatch, fee_manager, billed, kwame
):
    from api.v1.online_payments.gateways import sandbox as sandbox_gateway

    real_verify = sandbox_gateway.SandboxGateway.verify

    def short(self, reference):
        result = real_verify(self, reference)
        if result.outcome != "success":
            return result
        return replace(result, amount_minor=result.amount_minor - 100)

    monkeypatch.setattr(sandbox_gateway.SandboxGateway, "verify", short)
    kofi = billed["kofi"]
    ref = start_portal(client, kwame, kofi["id"], "300")["reference"]
    assert sandbox(client, ref, "pay")["status"] == "needs_attention"
    assert client.get(f"{P}/my/payments/{ref}", headers=kwame).json()["status"] == (
        "problem"
    )
    h = fee_manager["headers"]
    row = txn(db, ref)
    out = fget(client, h, f"/online/payments/{row.id}")
    assert out["status"] == "needs_attention"
    assert "299.00 was paid, not" in out["attention"]
    assert out["actions"]["retry"] is True
    r = client.post(f"{F}/online/payments/{row.id}/retry", headers=h)
    assert r.status_code == 409 and "different amount" in r.text
    assert fget(client, h, "/receipts", student_id=kofi["id"])["items"] == []


def test_recording_failure_is_retried(client, db, fee_manager, billed, kwame):
    from api.v1.fees import online as fee_online

    kofi = billed["kofi"]
    ref = start_portal(client, kwame, kofi["id"], "250")["reference"]

    def boom(*args, **kwargs):
        raise RuntimeError("database went away")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(fee_online, "_online_journal", boom)
        sandbox(client, ref, "pay")
    row = txn(db, ref)
    assert row.status.value == "needs_attention"
    assert row.booked_at is None and row.attention
    h = fee_manager["headers"]
    out = fpost(client, h, f"/online/payments/{row.id}/retry", None, 200)
    assert out["status"] == "paid" and out["result_label"].startswith("RCT/")
    assert len(fget(client, h, "/receipts", student_id=kofi["id"])["items"]) == 1
    # Booked: a second retry is refused.
    r = client.post(f"{F}/online/payments/{row.id}/retry", headers=h)
    assert r.status_code == 409


def test_list_search_filters_sort_and_bulk_delete(client, fee_manager, billed, kwame):
    kofi = billed["kofi"]
    paid = start_portal(client, kwame, kofi["id"], "150")["reference"]
    sandbox(client, paid, "pay")
    failed = start_portal(client, kwame, kofi["id"], "100")["reference"]
    sandbox(client, failed, "decline")
    h = fee_manager["headers"]
    rows = fget(client, h, "/online/payments")["items"]
    assert {r["reference"] for r in rows} == {paid, failed}
    r = client.get(f"{F}/online/payments", headers=h, params={"status": "paid"})
    only_paid = r.json()["items"]
    assert [r["reference"] for r in only_paid] == [paid]
    assert fget(client, h, "/online/payments", q="Kofi")["total"] == 2
    assert fget(client, h, "/online/payments", q=paid)["total"] == 1
    assert fget(client, h, "/online/payments", q="%")["total"] == 0
    assert fget(client, h, "/online/payments", purpose="application_fee")["total"] == 0
    by_total = fget(client, h, "/online/payments", sort="-total")["items"]
    assert [r["reference"] for r in by_total] == [paid, failed]
    by_total = fget(client, h, "/online/payments", sort="total")["items"]
    assert [r["reference"] for r in by_total] == [failed, paid]

    out = fpost(
        client, h, "/online/payments/bulk-delete", {"ids": [r["id"] for r in rows]}, 200
    )
    assert out["deleted"] == 1 and len(out["failed"]) == 1
    assert "took no money" in out["failed"][0]["reason"]
    left = fget(client, h, "/online/payments")["items"]
    assert [r["reference"] for r in left] == [paid]
