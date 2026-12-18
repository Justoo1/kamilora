"""Paystack behind ``httpx.MockTransport``: what we send it, how its answers
are read, the webhook's signature, and a payment taken through it end to
end (start → Paystack's page → webhook → receipt). Also the settings: who
may change them, the key rules, and that the secret key never comes back."""

import hashlib
import hmac
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from .conftest import F, P, fget, fpost, online_settings, start_portal, thread, txn

SECRET = "sk_test_0123456789abcdef"
PUBLIC = "pk_test_0123456789abcdef"


class FakePaystack:
    """Just enough of Paystack: remembers started payments, answers
    verify from ``paid``, and logs every request."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.started: dict[str, dict] = {}
        self.paid: set[str] = set()
        self.refunds: dict[str, dict] = {}
        self.key_ok = True
        self.settlements: list[dict] = []
        self.settlement_txns: dict[str, list[dict]] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if (
            request.headers.get("Authorization") != f"Bearer {SECRET}"
            or not self.key_ok
        ):
            return httpx.Response(401, json={"status": False, "message": "Invalid key"})
        path = request.url.path
        if path == "/transaction/initialize":
            body = json.loads(request.content)
            self.started[body["reference"]] = body
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": {
                        "authorization_url": f"https://checkout.paystack.com/{body['reference']}",
                        "reference": body["reference"],
                    },
                },
            )
        if path.startswith("/transaction/verify/"):
            ref = path.rsplit("/", 1)[1]
            if ref not in self.started:
                return httpx.Response(
                    400,
                    json={
                        "status": False,
                        "message": "Transaction reference not found",
                    },
                )
            started = self.started[ref]
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": {
                        "id": 4099260516,
                        "status": "success" if ref in self.paid else "ongoing",
                        "reference": ref,
                        "amount": started["amount"],
                        "currency": started["currency"],
                        "channel": "mobile_money",
                        "fees": round(started["amount"] * 0.0195),
                        "paid_at": "2026-12-18T09:30:00.000Z",
                        "customer": {"first_name": "Kwame", "last_name": "Mensah"},
                    },
                },
            )
        if path == "/refund" and request.method == "POST":
            body = json.loads(request.content)
            rid = 9000 + len(self.refunds)
            self.refunds[str(rid)] = body
            return httpx.Response(
                200, json={"status": True, "data": {"id": rid, "status": "pending"}}
            )
        if path.startswith("/refund/"):
            return httpx.Response(
                200, json={"status": True, "data": {"status": "processed"}}
            )
        if path == "/balance":
            return httpx.Response(200, json={"status": True, "data": []})
        if path == "/settlement":
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": self.settlements,
                    "meta": {"pageCount": 1},
                },
            )
        if path.startswith("/settlement/") and path.endswith("/transactions"):
            sid = path.split("/")[2]
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": self.settlement_txns.get(sid, []),
                    "meta": {"pageCount": 1},
                },
            )
        return httpx.Response(404, json={"status": False, "message": "Not found"})


@pytest.fixture
def fake(monkeypatch):
    from api.v1.online_payments.gateways import paystack

    fake = FakePaystack()
    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(fake))
    return fake


@pytest.fixture
def on_paystack(client, fee_manager, online, fake):
    h = fee_manager["headers"]
    r = client.put(
        f"{F}/online/settings",
        headers=h,
        json=online_settings(
            client, h, provider="paystack", secret_key=SECRET, public_key=PUBLIC
        ),
    )
    assert r.status_code == 200, r.text
    assert r.json()["ready"] is True, r.json()["problems"]
    return r.json()


def signed(body: dict, key: str = SECRET) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()
    return raw, {"x-paystack-signature": sig, "Content-Type": "application/json"}


WEBHOOK = "/online_payments/public/paystack/webhook"


# ── The gateway on its own ────────────────────────────────────────────────────


def test_gateway_start_verify_and_errors(fake):
    from api.v1.online_payments.gateways import GatewayError
    from api.v1.online_payments.gateways.paystack import PaystackGateway

    g = PaystackGateway(SECRET)
    assert g.test_mode is True
    assert PaystackGateway("sk_live_x").test_mode is False

    out = g.start(
        reference="OPABC",
        amount_minor=101999,
        currency="GHS",
        email="kwame@example.com",
        return_url="https://school.test/back",
        cancel_url="https://school.test/cancel",
        description="School fees",
    )
    assert out.redirect_url == "https://checkout.paystack.com/OPABC"
    sent = fake.started["OPABC"]
    assert sent["amount"] == 101999 and sent["currency"] == "GHS"
    assert sent["channels"] == ["mobile_money", "card"]
    assert sent["callback_url"] == "https://school.test/back"
    assert sent["metadata"]["cancel_action"] == "https://school.test/cancel"

    assert g.verify("OPABC").outcome == "pending"
    assert g.verify("NEVER-OPENED").outcome == "pending"
    fake.paid.add("OPABC")
    result = g.verify("OPABC")
    assert result.outcome == "success" and result.amount_minor == 101999
    assert result.currency == "GHS" and result.channel == "mobile_money"
    assert result.fee_minor == round(101999 * 0.0195)
    assert result.payer_name == "Kwame Mensah"
    assert result.provider_txn_id == "4099260516"

    refund = g.refund("OPABC", 5000, "Paid twice")
    assert refund.outcome == "pending" and refund.provider_refund_id == "9000"
    assert fake.refunds["9000"] == {
        "transaction": "OPABC",
        "amount": 5000,
        "merchant_note": "Paid twice",
    }
    assert g.refund_status("9000").outcome == "processed"

    fake.key_ok = False
    with pytest.raises(GatewayError, match="refused the secret key"):
        g.check_keys()


def test_gateway_unreachable(monkeypatch):
    from api.v1.online_payments.gateways import GatewayError, paystack

    def down(request):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(down))
    with pytest.raises(GatewayError, match="did not answer"):
        paystack.PaystackGateway(SECRET).verify("OPX")


def test_gateway_payouts_and_signature(fake):
    from api.v1.online_payments.gateways.paystack import PaystackGateway

    fake.settlements = [
        {
            "id": 77,
            "status": "success",
            "currency": "GHS",
            "settlement_date": "2026-12-17T00:00:00.000Z",
            "effective_amount": 98050,
            "total_amount": 100000,
        }
    ]
    fake.settlement_txns["77"] = [
        {"reference": "OP1", "amount": 60000, "fees": 1170},
        {"reference": "OP2", "amount": 40000, "fees": 780},
    ]
    g = PaystackGateway(SECRET)
    (payout,) = g.payouts(date(2026, 12, 1), date(2026, 12, 18))
    assert payout.provider_id == "77" and payout.settled_on == date(2026, 12, 17)
    assert payout.paid_minor == 98050 and payout.currency == "GHS"
    assert [
        (t.reference, t.amount_minor, t.fee_minor) for t in payout.transactions
    ] == [
        ("OP1", 60000, 1170),
        ("OP2", 40000, 780),
    ]
    raw, headers = signed({"event": "charge.success"})
    assert g.signature_ok(raw, headers["x-paystack-signature"]) is True
    assert g.signature_ok(raw + b" ", headers["x-paystack-signature"]) is False
    assert g.signature_ok(raw, None) is False


def test_charge_for_rounds_up_to_the_pesewa():
    from api.v1.online_payments.models import OpaySettings
    from api.v1.online_payments.services.common import charge_for

    row = OpaySettings(payer_bears_charge=True, charge_percent=Decimal("1.95"))
    assert charge_for(row, Decimal("100")) == Decimal("1.99")
    assert charge_for(row, Decimal("1000")) == Decimal("19.89")
    row.payer_bears_charge = False
    assert charge_for(row, Decimal("100")) == Decimal("0.00")


# ── Settings ──────────────────────────────────────────────────────────────────


def test_settings_rules_and_secret_never_returned(
    client, db, school, fee_manager, bursar, fee_viewer, configured, fake
):
    h = fee_manager["headers"]
    out = fget(client, h, "/online/settings")
    assert out["enabled"] is False and out["ready"] is False
    assert out["webhook_url"].endswith("/api/online_payments/public/paystack/webhook")
    assert "Enter the Paystack secret key." in out["problems"]
    assert fget(client, fee_viewer["headers"], "/online/settings")["enabled"] is False
    for who in (bursar, fee_viewer):
        r = client.put(
            f"{F}/online/settings",
            headers=who["headers"],
            json=online_settings(client, h),
        )
        assert r.status_code == 403
        r = client.post(f"{F}/online/settings/setup-accounts", headers=who["headers"])
        assert r.status_code == 403

    def put(**changes):
        return client.put(
            f"{F}/online/settings",
            headers=h,
            json=online_settings(client, h, **changes),
        )

    r = put(enabled=True)
    assert r.status_code == 422 and "Can't switch on yet" in r.text
    assert put(secret_key="abc123").status_code == 422
    r = put(secret_key="sk_test_ab cd")
    assert r.status_code == 422 and "no spaces" in r.text
    r = put(secret_key=SECRET, public_key="pk_live_123")
    assert r.status_code == 422 and "both be test keys" in r.text
    r = put(provider="sandbox")
    assert r.status_code == 200  # the sandbox is on in tests
    r = put(journal_id=configured["journals"]["cash"]["id"])
    assert r.status_code == 422 and "bank-type journal" in r.text
    r = put(charges_account_id=configured["accounts"]["tuition"]["id"])
    assert r.status_code == 422 and "expense account" in r.text

    out = fpost(client, h, "/online/settings/setup-accounts", None, 200)
    assert out["journal"]["name"] == "Online payments"
    assert out["clearing_account"]["name"] == "1180 Online payments clearing"
    assert out["charges_account"]["name"] == "6180 Payment gateway charges"
    again = fpost(client, h, "/online/settings/setup-accounts", None, 200)
    assert again["journal"]["id"] == out["journal"]["id"]

    r = put(provider="paystack", secret_key=SECRET, public_key=PUBLIC, enabled=True)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ready"] is True and out["test_mode"] is True
    assert out["secret_key_set"] is True and out["secret_key_hint"] == "cdef"
    assert SECRET not in r.text
    assert SECRET not in json.dumps(fget(client, h, "/online/settings"))
    from api.v1.online_payments.models import OpaySettings

    db.expire_all()
    row = db.query(OpaySettings).filter_by(company_id=school.id).one()
    assert row.secret_key_enc and SECRET not in row.secret_key_enc

    # Saving without a secret key keeps the one set.
    r = put(minimum_amount="5.00")
    assert r.status_code == 200 and r.json()["secret_key_set"] is True

    checked = fpost(client, h, "/online/settings/check-keys", None, 200)
    assert checked["ok"] is True and checked["test_mode"] is True
    fake.key_ok = False
    checked = fpost(client, h, "/online/settings/check-keys", None, 200)
    assert checked["ok"] is False and "refused the secret key" in checked["message"]

    trail = thread(client, h, "opay_settings", str(row.id))
    assert "Secret key changed (now ends in cdef)" in trail
    assert SECRET not in trail
    assert "Keys checked with Paystack" in trail


def test_sandbox_refused_outside_development(client, fee_manager, online, monkeypatch):
    from core.config import config

    monkeypatch.setattr(config, "ONLINE_PAYMENTS_SANDBOX", False)
    h = fee_manager["headers"]
    out = fget(client, h, "/online/settings")
    assert out["ready"] is False
    assert [p["value"] for p in out["providers"]] == ["paystack"]
    r = client.put(f"{F}/online/settings", headers=h, json=online_settings(client, h))
    assert r.status_code == 422 and "only available in development" in r.text
    r = client.post("/online_payments/public/sandbox/OPNOPE", json={"action": "pay"})
    assert r.status_code == 404


# ── Paystack end to end ───────────────────────────────────────────────────────


def test_paystack_payment_confirmed_by_webhook(
    client, db, fee_manager, billed, kwame, on_paystack, fake
):
    kofi = billed["kofi"]
    started = start_portal(client, kwame, kofi["id"], "1200")
    ref = started["reference"]
    assert started["redirect_url"] == f"https://checkout.paystack.com/{ref}"
    assert fake.started[ref]["amount"] == 120000
    assert fake.started[ref]["callback_url"].endswith(
        f"/portal/payments/{ref}?student={kofi['id']}"
    )

    event = {"event": "charge.success", "data": {"reference": ref}}
    raw, headers = signed(event)

    # Bad signature: refused, nothing booked.
    r = client.post(
        WEBHOOK, content=raw, headers={**headers, "x-paystack-signature": "0" * 128}
    )
    assert r.status_code == 401
    r = client.post(WEBHOOK, content=raw, headers=signed(event, "sk_test_other")[1])
    assert r.status_code == 401
    # A reference we don't know: acknowledged and ignored.
    other_raw, other_headers = signed(
        {"event": "charge.success", "data": {"reference": "OPUNKNOWN"}}
    )
    assert client.post(WEBHOOK, content=other_raw, headers=other_headers).json() == {
        "ok": True
    }
    # Signed but not yet paid at Paystack: stays pending.
    assert client.post(WEBHOOK, content=raw, headers=headers).status_code == 200
    assert txn(db, ref).status.value == "pending"

    fake.paid.add(ref)
    assert client.post(WEBHOOK, content=raw, headers=headers).status_code == 200
    row = txn(db, ref)
    assert row.status.value == "paid" and row.provider_txn_id == "4099260516"
    assert row.payer_name == "Kwame Mensah"
    assert Decimal(row.gateway_fee) == Decimal("23.40")
    # Paystack retries the webhook: still one receipt.
    client.post(WEBHOOK, content=raw, headers=headers)
    h = fee_manager["headers"]
    receipts = fget(client, h, "/receipts", student_id=kofi["id"])["items"]
    assert len(receipts) == 1 and receipts[0]["amount"] == 1200

    status = client.get(f"{P}/my/payments/{ref}", headers=kwame).json()
    assert status["status"] == "paid" and status["test_mode"] is True


def test_paystack_return_page_confirms_without_webhook(
    client, db, billed, kwame, on_paystack, fake
):
    ref = start_portal(client, kwame, billed["kofi"]["id"], "300")["reference"]
    assert client.get(f"{P}/my/payments/{ref}", headers=kwame).json()["status"] == (
        "pending"
    )
    fake.paid.add(ref)
    assert client.get(f"{P}/my/payments/{ref}", headers=kwame).json()["status"] == (
        "paid"
    )


def test_paystack_down_at_start_fails_the_attempt(
    client, db, billed, kwame, on_paystack, monkeypatch
):
    from api.v1.online_payments.gateways import paystack
    from api.v1.online_payments.models import OpayTransaction

    def down(request):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(down))
    r = client.post(
        f"{P}/my/students/{billed['kofi']['id']}/fees/pay",
        headers=kwame,
        json={"amount": "100", "bill_ids": []},
    )
    assert r.status_code == 502 and "did not answer" in r.text
    db.expire_all()
    # This child's payments only: tests running alongside make their own.
    (row,) = (
        db.query(OpayTransaction)
        .filter(OpayTransaction.subject_id == billed["kofi"]["id"])
        .all()
    )
    assert row.status.value == "failed"


def test_paystack_refund_via_webhook(
    client, db, fee_manager, bursar, billed, kwame, on_paystack, fake
):
    from .conftest import pay

    kofi, bill = billed["kofi"], billed["bill"]
    ref = start_portal(
        client, kwame, kofi["id"], f"{bill['balance']:.2f}", [bill["id"]]
    )["reference"]
    pay(client, bursar["headers"], kofi["id"], "500", billed["journals"]["cash"]["id"])
    fake.paid.add(ref)
    client.get(f"{P}/my/payments/{ref}", headers=kwame)
    row = txn(db, ref)
    assert Decimal(row.credit_amount) == Decimal("500.00")

    out = fpost(
        client,
        fee_manager["headers"],
        f"/online/payments/{row.id}/refund",
        {"reason": "Paid at the office"},
        200,
    )
    # Paystack takes refunds in the background.
    assert out["credit_state"] == "refund_pending"
    assert fake.refunds["9000"]["amount"] == 50000
    assert (
        fget(client, fee_manager["headers"], f"/students/{kofi['id']}")["credit_held"]
        == 0
    )

    raw, headers = signed(
        {"event": "refund.processed", "data": {"transaction_reference": ref}}
    )
    assert client.post(WEBHOOK, content=raw, headers=headers).status_code == 200
    assert txn(db, ref).credit_state.value == "refunded"
