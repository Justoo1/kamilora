"""Payments: allocation (chosen bills, else oldest due first), the
overpayment refusal, receipts and their numbers, voiding, cancelling a bill
with payments on it, and what lands in accounting."""

from decimal import Decimal

from .conftest import F, bills_of, fget, fpost, invoice, pay, run_billing, thread


def _bill_two_terms(client, h, world):
    """Every student billed for Term 1 (Kofi 1,850 with admission and the PTA
    levy, due today) and Term 2 (1,500, due 19 Jan)."""
    run_billing(client, h, world["terms"]["Term 1"], due_date="2026-01-15")
    run_billing(client, h, world["term"])


def test_oldest_due_first_and_one_receipt(client, db, fee_manager, bursar, world):
    _bill_two_terms(client, fee_manager["headers"], world)
    kofi = world["kids"]["Kofi"]
    h = bursar["headers"]
    t1, t2 = sorted(bills_of(client, h, kofi["id"]), key=lambda b: b["due_date"])
    assert (t1["total"], t2["total"]) == (1850, 1500)

    receipt = pay(
        client,
        h,
        kofi["id"],
        "2500",
        world["journals"]["cash"]["id"],
        payer_name="Kwame Mensah",
        reference="Cash at the office",
    )
    assert receipt["number"] == "RCT/2026/00001"
    assert receipt["amount"] == 2500 and receipt["status"] == "posted"
    parts = {a["bill_id"]: a["amount"] for a in receipt["allocations"]}
    assert parts == {t1["id"]: 1850, t2["id"]: 650}
    assert receipt["student_balance"] == 850

    assert fget(client, h, f"/bills/{t1['id']}")["state"] == "paid"
    b2 = fget(client, h, f"/bills/{t2['id']}")
    assert b2["state"] == "partly_paid" and b2["balance"] == 850
    assert b2["payments"][0]["receipt_number"] == "RCT/2026/00001"

    # Accounting: one payment per bill, on the bill's invoice, to the guardian.
    inv1, inv2 = invoice(db, t1["invoice_id"]), invoice(db, t2["invoice_id"])
    assert Decimal(inv1.amount_residual) == 0
    assert Decimal(inv2.amount_residual) == Decimal("850")
    assert {p.state.value for p in inv2.payments} == {"posted"}
    assert inv2.payments[0].partner_id == inv2.partner_id
    assert str(inv2.payments[0].journal_id) == world["journals"]["cash"]["id"]
    assert "RCT/2026/00001" in inv2.payments[0].ref

    trail = thread(client, h, "fee_receipts", receipt["id"])
    assert "GHS 2,500.00 received in Cash from Kwame Mensah" in trail

    second = pay(client, h, kofi["id"], "100", world["journals"]["momo"]["id"])
    assert second["number"] == "RCT/2026/00002"


def test_chosen_bills_are_paid_first(client, fee_manager, bursar, world):
    _bill_two_terms(client, fee_manager["headers"], world)
    kofi = world["kids"]["Kofi"]
    h = bursar["headers"]
    t1, t2 = sorted(bills_of(client, h, kofi["id"]), key=lambda b: b["due_date"])
    receipt = pay(
        client,
        h,
        kofi["id"],
        "1000",
        world["journals"]["cash"]["id"],
        bill_ids=[t2["id"]],
    )
    assert [(a["bill_id"], a["amount"]) for a in receipt["allocations"]] == [
        (t2["id"], 1000)
    ]
    assert fget(client, h, f"/bills/{t1['id']}")["balance"] == 1850


def test_overpayment_is_refused_with_what_is_owed(client, fee_manager, bursar, world):
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    h = bursar["headers"]
    r = client.post(
        f"{F}/payments",
        headers=h,
        json={
            "student_id": kofi["id"],
            "date": "2026-01-15",
            "journal_id": world["journals"]["cash"]["id"],
            "amount": "1800.01",
        },
    )
    assert r.status_code == 422
    assert "more than Kofi Mensah owes in total: GHS 1,800.00" in r.text
    assert fget(client, h, "/receipts")["total"] == 0


def test_payment_rules(client, fee_manager, bursar, world):
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    h = bursar["headers"]
    base = {
        "student_id": kofi["id"],
        "date": "2026-01-15",
        "journal_id": world["journals"]["cash"]["id"],
        "amount": "10",
    }
    cases = [
        ({"date": "2026-01-16"}, "future"),
        ({"journal_id": world["journals"]["bank"]["id"]}, "journals offered"),
        ({"amount": "10.005"}, "amount"),
        ({"amount": "0"}, "amount"),
    ]
    for change, text in cases:
        r = client.post(f"{F}/payments", headers=h, json={**base, **change})
        assert r.status_code == 422, (change, r.text)
        assert text in r.text, (change, r.text)

    # A student with nothing billed owes nothing.
    yaw_bills = bills_of(client, h, world["kids"]["Yaw"]["id"])
    for b in yaw_bills:
        pay(client, h, world["kids"]["Yaw"]["id"], b["balance"], base["journal_id"])
    r = client.post(
        f"{F}/payments",
        headers=h,
        json={**base, "student_id": world["kids"]["Yaw"]["id"]},
    )
    assert r.status_code == 422 and "owes nothing" in r.text


def test_void_receipt_reopens_the_bills(client, db, fee_manager, bursar, world):
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    receipt = pay(
        client, bursar["headers"], kofi["id"], "1800", world["journals"]["cash"]["id"]
    )
    bill = bills_of(client, bursar["headers"], kofi["id"])[0]
    assert bill["state"] == "paid"

    # The bursar can't void; the Fees Manager can, with a reason.
    r = client.post(
        f"{F}/receipts/{receipt['id']}/void",
        headers=bursar["headers"],
        json={"reason": "x"},
    )
    assert r.status_code == 403
    h = fee_manager["headers"]
    r = client.post(
        f"{F}/receipts/{receipt['id']}/void", headers=h, json={"reason": " "}
    )
    assert r.status_code == 422
    out = fpost(
        client, h, f"/receipts/{receipt['id']}/void", {"reason": "Cheque bounced"}, 200
    )
    assert out["status"] == "void" and out["void_reason"] == "Cheque bounced"
    assert out["allocations"][0]["payment_state"] == "cancelled"
    assert out["student_balance"] == 1800
    bill = fget(client, h, f"/bills/{bill['id']}")
    assert bill["state"] == "unpaid" and bill["balance"] == 1800
    assert Decimal(invoice(db, bill["invoice_id"]).amount_residual) == Decimal("1800")
    r = client.post(
        f"{F}/receipts/{receipt['id']}/void", headers=h, json={"reason": "x"}
    )
    assert r.status_code == 409
    assert "Receipt voided. Reason: Cheque bounced" in thread(
        client, h, "fee_receipts", receipt["id"]
    )


def test_cancel_bill_refused_while_paid_then_allowed(
    client, db, fee_manager, bursar, world
):
    h = fee_manager["headers"]
    run_billing(client, h, world["term"])
    kofi = world["kids"]["Kofi"]
    receipt = pay(
        client, bursar["headers"], kofi["id"], "100", world["journals"]["cash"]["id"]
    )
    bill = bills_of(client, h, kofi["id"])[0]
    r = client.post(
        f"{F}/bills/{bill['id']}/cancel", headers=h, json={"reason": "Left"}
    )
    assert r.status_code == 409
    assert (
        f"receipt {receipt['number']}" in r.text and "Void the receipt first" in r.text
    )

    # Accounting can't cancel a fee invoice behind Fees' back.
    from api.v1.accounting.models import InvoiceStatus

    inv = invoice(db, bill["invoice_id"])
    assert inv.status == InvoiceStatus.posted

    fpost(client, h, f"/receipts/{receipt['id']}/void", {"reason": "Refunded"}, 200)
    out = fpost(
        client, h, f"/bills/{bill['id']}/cancel", {"reason": "Left the school"}, 200
    )
    assert out["state"] == "cancelled" and out["cancel_reason"] == "Left the school"
    assert invoice(db, bill["invoice_id"]).status == InvoiceStatus.cancelled

    # A cancelled bill doesn't count: the term can be billed again.
    res = run_billing(client, h, world["term"])
    assert res["created"] == 1


def test_accounting_refuses_to_cancel_a_fee_invoice(
    client, db, fee_manager, world, books
):
    run_billing(client, fee_manager["headers"], world["term"])
    bill = bills_of(client, fee_manager["headers"], world["kids"]["Kofi"]["id"])[0]
    r = client.post(
        f"/accounting/invoices/{bill['invoice_id']}/cancel",
        headers=books["admin"],
        json={"reason": "Mistake"},
    )
    assert r.status_code == 409, r.text
    assert "Cancel it in Fees" in r.text
