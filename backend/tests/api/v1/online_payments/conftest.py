"""Online payments test world: the portal world (Primary 3A, 2025/26, Kofi
Mensah's father Kwame and Ama Owusu's mother Efua invited and signed in),
the Fees roles, and online payments switched on with the development
sandbox gateway (``ONLINE_PAYMENTS_SANDBOX`` forced on), whose "hosted
page" is two buttons: ``sandbox(client, reference, "pay")``.

Paystack itself is tested against ``httpx.MockTransport`` in
``test_paystack.py``.
"""

import pytest

from tests.api.v1.fees import conftest as fees_conftest
from tests.api.v1.portal import conftest as portal_conftest

TODAY = portal_conftest.TODAY
fixed_today = portal_conftest.fixed_today
school = portal_conftest.school
manager = portal_conftest.manager
setup = portal_conftest.setup
new_student = portal_conftest.new_student
thread = portal_conftest.thread
clock = portal_conftest.clock
fixed_fees_today = portal_conftest.fixed_fees_today
fixed_portal_today = portal_conftest.fixed_portal_today
fee_manager = portal_conftest.fee_manager
books = portal_conftest.books
configured = portal_conftest.configured
structure = portal_conftest.structure
fees_world = portal_conftest.fees_world
world = portal_conftest.world
admin = portal_conftest.admin
ptl_manager = portal_conftest.ptl_manager
sent = portal_conftest.sent
kwame = portal_conftest.kwame
efua = portal_conftest.efua
bursar = fees_conftest.bursar
fee_viewer = fees_conftest.fee_viewer
run_billing = fees_conftest.run_billing
pay = fees_conftest.pay
fget = fees_conftest.fget
fpost = fees_conftest.fpost
bills_of = fees_conftest.bills_of
invoice = fees_conftest.invoice
F = "/fees"
P = "/portal"


@pytest.fixture(autouse=True)
def sandbox_on(monkeypatch):
    from core.config import config

    monkeypatch.setattr(config, "ONLINE_PAYMENTS_SANDBOX", True)


def online_settings(client, headers, **changes):
    body = fget(client, headers, "/online/settings")
    payload = {
        "enabled": body["enabled"],
        "provider": body["provider"],
        "public_key": body["public_key"],
        "payer_bears_charge": body["payer_bears_charge"],
        "charge_percent": f"{body['charge_percent']:.2f}",
        "minimum_amount": f"{body['minimum_amount']:.2f}",
        "pay_links_in_emails": body["pay_links_in_emails"],
        "journal_id": body["journal"]["id"] if body["journal"] else None,
        "charges_account_id": body["charges_account"]["id"]
        if body["charges_account"]
        else None,
    }
    payload.update(changes)
    return payload


@pytest.fixture
def online(client, fee_manager, configured):
    """Online payments on, with the sandbox gateway and the accounts "Set
    up online payment accounts" makes."""
    h = fee_manager["headers"]
    fpost(client, h, "/online/settings/setup-accounts", None, 200)
    r = client.put(
        f"{F}/online/settings",
        headers=h,
        json=online_settings(client, h, provider="sandbox", enabled=True),
    )
    assert r.status_code == 200, r.text
    assert r.json()["ready"] is True, r.json()["problems"]
    return r.json()


@pytest.fixture
def billed(client, fee_manager, world, online):
    """Term 2 billed for every child; Kofi's bill by id."""
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    bills = bills_of(client, fee_manager["headers"], kofi["id"])
    assert len(bills) == 1
    return {"kofi": kofi, "bill": bills[0], **world}


def sandbox(client, reference: str, action: str = "pay", status: int = 200):
    r = client.post(
        f"/online_payments/public/sandbox/{reference}", json={"action": action}
    )
    assert r.status_code == status, r.text
    return r.json()


def start_portal(client, headers, student_id, amount, bill_ids=None, status=200):
    r = client.post(
        f"{P}/my/students/{student_id}/fees/pay",
        headers=headers,
        json={"amount": str(amount), "bill_ids": bill_ids or []},
    )
    assert r.status_code == status, r.text
    return r.json()


def txn(db, reference: str):
    from api.v1.online_payments.models import OpayTransaction

    db.expire_all()
    return db.query(OpayTransaction).filter_by(reference=reference).one()


def payments_list(client, headers, **params):
    return fget(client, headers, "/online/payments", **params)["items"]
