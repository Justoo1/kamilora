"""The "Pay online" link in a bill email (no sign-in), gateway payouts
(report, record, undo) and the sweep that follows up unfinished payments."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID

from .conftest import F, fget, fpost, online_settings, sandbox, start_portal, txn

PUB = f"{F}/public/pay"


def token_for(db, bill_id):
    from api.v1.fees.models import FeeBill
    from api.v1.fees.online import make_pay_token

    return make_pay_token(db.get(FeeBill, UUID(bill_id)))


# ── Pay links ─────────────────────────────────────────────────────────────────


def test_pay_link_pays_the_bill(client, db, fee_manager, billed):
    bill = billed["bill"]
    token = token_for(db, bill["id"])
    info = client.get(f"{PUB}/{token}")
    assert info.status_code == 200, info.text
    info = info.json()
    assert info["state"] == "open" and info["student"] == "Kofi Mensah"
    assert info["owed"] == bill["balance"] and info["test_mode"] is True
    assert info["bill_number"] == bill["number"]

    r = client.post(f"{PUB}/{token}", json={"amount": f"{bill['balance'] + 1:.2f}"})
    assert r.status_code == 422 and "more than is owed" in r.text
    r = client.post(
        f"{PUB}/{token}", json={"amount": "400", "email": " Pay@Example.com "}
    )
    assert r.status_code == 200, r.text
    ref = r.json()["reference"]
    row = txn(db, ref)
    assert row.started_via.value == "pay_link" and row.payer_email == "pay@example.com"
    assert row.started_by_id is None

    done = sandbox(client, ref, "pay")
    assert f"/pay/{token}/done?reference={ref}" in done["redirect_url"]
    status = client.get(f"{PUB}/{token}/payments/{ref}").json()
    assert status["status"] == "paid" and status["result_label"].startswith("RCT/")
    b = fget(client, fee_manager["headers"], f"/bills/{bill['id']}")
    assert b["balance"] == bill["balance"] - 400


def test_pay_link_refuses_bad_tokens_and_other_payments(
    client, db, fee_manager, billed
):
    assert client.get(f"{PUB}/not-a-token").status_code == 400
    token = token_for(db, billed["bill"]["id"])
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    assert client.get(f"{PUB}/{tampered}").status_code == 400
    # A payment that wasn't for this bill isn't shown through its link.
    ama = billed["kids"]["Ama"]
    from .conftest import bills_of

    ama_token = token_for(
        db, bills_of(client, fee_manager["headers"], ama["id"])[0]["id"]
    )
    ref = client.post(f"{PUB}/{ama_token}", json={"amount": "100"}).json()["reference"]
    assert client.get(f"{PUB}/{token}/payments/{ref}").status_code == 404
    assert client.get(f"{PUB}/{ama_token}/payments/{ref}").status_code == 200
    assert client.get(f"{PUB}/{token}/payments/OPNOTREAL").status_code == 404


def test_pay_link_states(client, db, fee_manager, bursar, billed):
    from .conftest import pay

    bill = billed["bill"]
    token = token_for(db, bill["id"])
    h = fee_manager["headers"]
    client.put(
        f"{F}/online/settings",
        headers=h,
        json=online_settings(client, h, enabled=False),
    )
    assert client.get(f"{PUB}/{token}").json()["state"] == "unavailable"
    r = client.post(f"{PUB}/{token}", json={"amount": "100"})
    assert r.status_code == 409
    client.put(
        f"{F}/online/settings", headers=h, json=online_settings(client, h, enabled=True)
    )
    pay(
        client,
        bursar["headers"],
        billed["kofi"]["id"],
        f"{bill['balance']:.2f}",
        billed["journals"]["cash"]["id"],
    )
    assert client.get(f"{PUB}/{token}").json()["state"] == "paid"
    r = client.post(f"{PUB}/{token}", json={"amount": "100"})
    assert r.status_code == 409 and "nothing left to pay" in r.text


def test_bill_email_carries_the_pay_link_when_on(
    client, db, school, fee_manager, billed
):
    from api.v1.company.models import EmailNotificationSetting
    from api.v1.fees.models import FeeBill
    from api.v1.fees.services.notices import send_bills
    from core.email_settings import FEES_BILLS

    db.add(
        EmailNotificationSetting(
            company_id=school.id, category=FEES_BILLS, enabled=True
        )
    )
    db.commit()
    bill_id = UUID(billed["bill"]["id"])

    def mails():
        db.query(FeeBill).filter_by(id=bill_id).update({FeeBill.emailed_at: None})
        db.commit()
        with patch("core.mail_engines.send_email") as send:
            assert send_bills(db, [bill_id], school.id) == 1
        return [c.kwargs["html_body"] for c in send.call_args_list]

    (html,) = mails()
    assert "Pay this bill online" in html and "/pay/" in html
    h = fee_manager["headers"]
    client.put(
        f"{F}/online/settings",
        headers=h,
        json=online_settings(client, h, pay_links_in_emails=False),
    )
    (html,) = mails()
    assert "/pay/" not in html


# ── Payouts ───────────────────────────────────────────────────────────────────


def paid_yesterday(client, db, kwame, kofi_id, amount):
    ref = start_portal(client, kwame, kofi_id, amount)["reference"]
    sandbox(client, ref, "pay")
    row = txn(db, ref)
    row.paid_at = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    return ref


def test_payout_report_record_and_undo(
    client, db, fee_manager, bursar, fee_viewer, billed, kwame
):
    kofi = billed["kofi"]
    a = paid_yesterday(client, db, kwame, kofi["id"], "600")
    b = paid_yesterday(client, db, kwame, kofi["id"], "400")
    h = fee_manager["headers"]
    report = fget(client, h, "/online/payouts")
    assert report["provider_label"] == "Sandbox"
    assert report["clearing_balance"] == 1000
    (payout,) = report["payouts"]
    assert {t["reference"] for t in payout["transactions"]} == {a, b}
    assert payout["unknown_count"] == 0 and payout["recorded"] is None
    assert payout["gross"] == 1000 and payout["charges"] == 19.5
    assert payout["net"] == 980.5

    r = client.get(
        f"{F}/online/payouts",
        headers=h,
        params={"date_from": "2026-01-01", "date_to": "2026-12-01"},
    )
    assert r.status_code == 422 and "at most 92 days" in r.text

    bank = billed["journals"]["bank"]
    body = {
        "provider_settlement_id": payout["provider_id"],
        "date": date.today().isoformat(),
        "bank_journal_id": bank["id"],
        "amount_received": "980.50",
        "charges": "19.50",
        "references": [a, b],
        "settled_on": payout["settled_on"],
    }
    for who in (bursar, fee_viewer):
        r = client.post(f"{F}/online/payouts", headers=who["headers"], json=body)
        assert r.status_code == 403
    r = client.post(
        f"{F}/online/payouts",
        headers=h,
        json={**body, "bank_journal_id": billed["journals"]["cash"]["id"]},
    )
    assert r.status_code == 422 and "bank journal" in r.text
    future = (date.today() + timedelta(days=2)).isoformat()
    r = client.post(f"{F}/online/payouts", headers=h, json={**body, "date": future})
    assert r.status_code == 422
    recorded = fpost(client, h, "/online/payouts", body, 200)
    assert recorded["status"] == "recorded" and recorded["move_name"]
    assert txn(db, a).settlement_id is not None

    again = client.post(f"{F}/online/payouts", headers=h, json=body)
    assert again.status_code == 409 and "already recorded" in again.text
    report = fget(client, h, "/online/payouts")
    assert report["clearing_balance"] == 0
    assert report["payouts"][0]["recorded"]["amount_received"] == 980.5
    detail = fget(client, h, f"/online/payments/{txn(db, a).id}")
    assert detail["settlement"]["provider_settlement_id"] == payout["provider_id"]

    listed = fget(client, fee_viewer["headers"], "/online/payouts/recorded")["items"]
    assert [p["id"] for p in listed] == [recorded["id"]]

    r = client.post(
        f"{F}/online/payouts/{recorded['id']}/undo",
        headers=h,
        json={"reason": "Wrong bank"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "undone" and r.json()["move_name"] is None
    assert txn(db, a).settlement_id is None
    assert fget(client, h, "/online/payouts")["clearing_balance"] == 1000
    r = client.post(
        f"{F}/online/payouts/{recorded['id']}/undo", headers=h, json={"reason": "again"}
    )
    assert r.status_code == 409
    # Undone: it can be recorded again.
    fpost(client, h, "/online/payouts", body, 200)


# ── Sweep ─────────────────────────────────────────────────────────────────────


def test_sweep_confirms_gives_up_and_flags(client, db, fee_manager, billed, kwame):
    from api.v1.online_payments.gateways.sandbox import PAID
    from api.v1.online_payments.models import OpayTransaction, TxnStatus
    from api.v1.online_payments.services.confirm import sweep

    kofi = billed["kofi"]
    now = datetime.now(UTC)
    paid_meanwhile = start_portal(client, kwame, kofi["id"], "100")["reference"]
    left = start_portal(client, kwame, kofi["id"], "100")["reference"]
    stuck = start_portal(client, kwame, kofi["id"], "100")["reference"]
    fresh = start_portal(client, kwame, kofi["id"], "100")["reference"]

    def set_row(ref, **values):
        db.query(OpayTransaction).filter_by(reference=ref).update(values)
        db.commit()

    row = txn(db, paid_meanwhile)
    set_row(
        paid_meanwhile,
        created_at=now - timedelta(minutes=20),
        context={**row.context, "sandbox": PAID},
    )
    set_row(left, created_at=now - timedelta(days=3))
    set_row(
        stuck,
        status=TxnStatus.processing,
        processing_started_at=now - timedelta(minutes=30),
    )
    assert sweep(db) >= 3
    assert txn(db, paid_meanwhile).status.value == "paid"
    assert txn(db, left).status.value == "abandoned"
    assert txn(db, stuck).status.value == "needs_attention"
    assert txn(db, fresh).status.value == "pending"
    h = fee_manager["headers"]
    assert len(fget(client, h, "/receipts", student_id=kofi["id"])["items"]) == 1
    assert Decimal(txn(db, paid_meanwhile).amount) == Decimal("100.00")
