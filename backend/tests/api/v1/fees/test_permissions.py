"""Who may do what: Fees Viewer reads; Fees User records payments, raises
extra and draft bills, opts students in; Fees Manager configures, bills,
discounts, deletes and voids. Every role is a real group user."""

import pytest

from .conftest import F, make_fee_user, pay, run_billing


def test_companion_school_viewer(db, school, client):
    user = make_fee_user(db, school, "Fees Viewer")
    r = client.get("/school/students", headers=user["headers"])
    assert r.status_code == 200, "a Fees user can look students up"


@pytest.mark.parametrize(
    "path",
    [
        "/bills",
        "/receipts",
        "/students",
        "/dashboard",
        "/reports/outstanding",
        "/settings",
    ],
)
def test_outsider_reads_nothing(client, fee_outsider, fee_viewer, world, path):
    assert client.get(f"{F}{path}", headers=fee_outsider["headers"]).status_code == 403
    assert client.get(f"{F}{path}", headers=fee_viewer["headers"]).status_code == 200


def test_viewer_and_user_limits(client, fee_viewer, bursar, fee_manager, world):
    run_billing(client, fee_manager["headers"], world["term"])
    kofi = world["kids"]["Kofi"]
    cash = world["journals"]["cash"]["id"]
    pay(client, fee_viewer["headers"], kofi["id"], "10", cash, status=403)
    receipt = pay(client, bursar["headers"], kofi["id"], "10", cash)

    v, u = fee_viewer["headers"], bursar["headers"]
    for h, expected in ((v, 403), (u, 403)):
        assert client.put(f"{F}/settings", headers=h, json={}).status_code == expected
        assert (
            client.post(
                f"{F}/billing/preview", headers=h, json={"term_id": world["term"]}
            ).status_code
            == expected
        )
        assert (
            client.post(
                f"{F}/receipts/{receipt['id']}/void", headers=h, json={"reason": "x"}
            ).status_code
            == expected
        )
        assert (
            client.post(
                f"{F}/items",
                headers=h,
                json={
                    "name": "X",
                    "income_account_id": world["accounts"]["other"]["id"],
                },
            ).status_code
            == expected
        )
    r = client.post(
        f"{F}/reminders/send", headers=v, json={"student_ids": [kofi["id"]]}
    )
    assert r.status_code == 403


def test_fees_routes_need_no_accounting_group(client, bursar, world, fee_manager):
    """The bursar has no accounting group, yet bills and their PDFs work."""
    run_billing(client, fee_manager["headers"], world["term"])
    bills = client.get(f"{F}/bills", headers=bursar["headers"]).json()["items"]
    r = client.get(f"{F}/bills/{bills[0]['id']}/pdf", headers=bursar["headers"])
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_other_company_is_invisible(client, db, fee_manager, world):
    import uuid

    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name="Elsewhere", default_currency="GHS")
    db.add(other)
    db.commit()
    stranger = make_fee_user(db, other, "Fees Manager")
    run_billing(client, fee_manager["headers"], world["term"])
    bill = client.get(f"{F}/bills", headers=fee_manager["headers"]).json()["items"][0]
    assert (
        client.get(f"{F}/bills/{bill['id']}", headers=stranger["headers"]).status_code
        == 404
    )
    assert client.get(f"{F}/bills", headers=stranger["headers"]).json()["total"] == 0
