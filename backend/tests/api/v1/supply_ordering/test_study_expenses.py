"""Study expense roll-ups: requested / committed / ordered / invoiced per
study and per product category, derived from the requests that name the
study. Confirmed orders are the only spend; an RFQ is committed, an order
not yet raised is requested (decision 8)."""

import uuid
from decimal import Decimal

import pytest

from api.v1.purchase import services as purchase_services

from .conftest import BASE, _login, _make_role_user, create_request, make_product


@pytest.fixture
def study(db, so_company):
    from api.v1.study_radar.models import Study

    row = Study(
        company_id=so_company.id,
        study_number=f"S{uuid.uuid4().hex[:5].upper()}",
        title="Rat toxicology, 28 day",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def other_study(db, so_company):
    from api.v1.study_radar.models import Study

    row = Study(
        company_id=so_company.id,
        study_number=f"S{uuid.uuid4().hex[:5].upper()}",
        title="Dog PK",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def finance_buyer(client, db, so_company):
    """Orders, confirms and bills — the three apps a buyer who closes the loop
    holds. Accounting is seeded so a bill can post."""
    from api.v1.accounting.seed import seed_accounting_defaults

    seed_accounting_defaults(db)
    db.commit()
    creds = _make_role_user(
        client,
        db,
        so_company,
        groups=[
            ("supply_ordering", "Supply Ordering Approver"),
            ("purchase", "Purchase Manager"),
            ("accounting", "Accounting Admin"),
        ],
    )
    return {"headers": _login(client, creds), **creds}


def _approved(client, requester, approver, product, study_id, **overrides):
    body = create_request(
        client, requester["headers"], product, study_id=str(study_id), **overrides
    )
    response = client.post(
        f"{BASE}/item-requests/{body['id']}/approve", headers=approver["headers"]
    )
    assert response.status_code == 200, response.text
    return body


def _rfq(client, headers, request_id):
    result = client.post(
        f"{BASE}/item-requests/{request_id}/create-rfq", headers=headers
    )
    assert result.status_code == 200, result.text
    assert result.json()["orders"], result.json()["skipped"]
    return result.json()["orders"][0]


def test_buckets_follow_the_request_through_rfq_order_and_bill(
    client, db, so_company, requester, approver, finance_buyer, gloves, study, vendor
):
    H = finance_buyer["headers"]
    # 4 × 12.50 = 50, not yet ordered → requested
    create_request(client, requester["headers"], gloves, study_id=str(study.id))
    # 2 × 12.50 = 25 on a draft RFQ → committed
    committed = _approved(client, requester, approver, gloves, study.id, quantity="2")
    _rfq(client, H, committed["id"])
    # 10 × 12.50 = 125 on a confirmed order → ordered, then billed
    ordered = _approved(client, requester, approver, gloves, study.id, quantity="10")
    rfq = _rfq(client, H, ordered["id"])
    purchase_services.confirm_purchase_order(db, so_company.id, uuid.UUID(rfq["id"]))
    # A rejected request counts for nothing.
    rejected = create_request(
        client, requester["headers"], gloves, study_id=str(study.id)
    )
    client.post(
        f"{BASE}/item-requests/{rejected['id']}/reject", headers=approver["headers"]
    )

    response = client.get(f"{BASE}/study-expenses/{study.id}", headers=H)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["study_number"] == study.study_number
    assert body["request_count"] == 3
    assert Decimal(body["requested"]) == Decimal("50")
    assert Decimal(body["committed"]) == Decimal("25")
    assert Decimal(body["ordered"]) == Decimal("125")
    assert Decimal(body["invoiced"]) == Decimal("0")
    assert Decimal(body["variance"]) == Decimal("125")
    assert [c["category"] for c in body["by_category"]]  # the seeded root category
    assert Decimal(body["by_category"][0]["ordered"]) == Decimal("125")
    names = {line["name"]: line for line in body["lines"]}
    assert rejected["name"] not in names
    assert names[ordered["name"]]["purchase_order_name"] == rfq["name"]
    assert names[ordered["name"]]["state"] == "ordered"

    # Bill the confirmed order and post it: invoiced moves, variance closes.
    # A PO line carries no account, so the bill names the purchase journal and
    # an expense account from the seeded chart, as the purchase screen does.
    from datetime import date

    from api.v1.accounting.models import Account, AccountType, Journal, JournalType

    journal = (
        db.query(Journal)
        .filter(
            Journal.company_id == so_company.id, Journal.type == JournalType.purchase
        )
        .first()
    )
    expense = (
        db.query(Account)
        .filter(
            Account.company_id == so_company.id, Account.type == AccountType.expense
        )
        .first()
    )
    assert journal is not None and expense is not None, "accounting seed"
    bill = client.post(
        f"/purchase/orders/{rfq['id']}/create-bill",
        headers=H,
        json={
            "journal_id": str(journal.id),
            "account_id": str(expense.id),
            "date": date.today().isoformat(),
        },
    )
    assert bill.status_code in (200, 201), bill.text
    posted = client.post(
        f"/accounting/bills/{bill.json()['id']}/post", headers=H, json={}
    )
    assert posted.status_code == 200, posted.text

    body = client.get(f"{BASE}/study-expenses/{study.id}", headers=H).json()
    assert Decimal(body["invoiced"]) == Decimal("125")
    assert Decimal(body["variance"]) == Decimal("0")
    assert Decimal(names[ordered["name"]]["invoiced"]) == Decimal("0"), "before"
    after = {line["name"]: line for line in body["lines"]}
    assert Decimal(after[ordered["name"]]["invoiced"]) == Decimal("125")


def test_list_shows_each_study_once_biggest_first_and_searches(
    client,
    db,
    so_company,
    requester,
    approver,
    finance_buyer,
    gloves,
    study,
    other_study,
    other_vendor,
):
    H = finance_buyer["headers"]
    create_request(
        client, requester["headers"], gloves, study_id=str(study.id), quantity="1"
    )
    big = _approved(client, requester, approver, gloves, other_study.id, quantity="40")
    _rfq(client, H, big["id"])
    # A request with no study appears nowhere here.
    create_request(client, requester["headers"], gloves)

    response = client.get(f"{BASE}/study-expenses", headers=H)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    ids = [i["study_id"] for i in items]
    assert ids.count(str(study.id)) == 1
    assert ids.count(str(other_study.id)) == 1
    assert ids.index(str(other_study.id)) < ids.index(str(study.id)), (
        "biggest spend first"
    )
    by_id = {i["study_id"]: i for i in items}
    assert Decimal(by_id[str(other_study.id)]["committed"]) == Decimal("500")
    assert Decimal(by_id[str(study.id)]["requested"]) == Decimal("12.50")

    searched = client.get(
        f"{BASE}/study-expenses", headers=H, params={"q": "Dog PK"}
    ).json()["items"]
    assert [i["study_id"] for i in searched] == [str(other_study.id)]


def test_categories_split_by_product_category(
    client, db, so_company, requester, approver, finance_buyer, study, vendor
):
    from api.v1.products.models import ProductCategory

    animals = ProductCategory(company_id=so_company.id, name="Animals")
    db.add(animals)
    db.commit()
    rat = make_product(
        db, so_company.id, name="Sprague-Dawley rat", supplier=(vendor, "80.00", None)
    )
    rat.template.categ_id = animals.id
    db.commit()
    gloves2 = make_product(
        db, so_company.id, name="Gloves, small", supplier=(vendor, "10.00", None)
    )

    create_request(
        client, requester["headers"], rat, study_id=str(study.id), quantity="5"
    )
    create_request(
        client, requester["headers"], gloves2, study_id=str(study.id), quantity="3"
    )

    body = client.get(
        f"{BASE}/study-expenses/{study.id}", headers=finance_buyer["headers"]
    ).json()
    cats = {c["category"]: c for c in body["by_category"]}
    assert Decimal(cats["Animals"]["requested"]) == Decimal("400")
    assert "Animals" in cats and len(cats) == 2
    assert Decimal(body["requested"]) == Decimal("430")


def test_other_tenant_cannot_see_the_study(client, other_tenant_admin, study):
    response = client.get(
        f"{BASE}/study-expenses/{study.id}", headers=other_tenant_admin["headers"]
    )
    assert response.status_code == 404, response.text
