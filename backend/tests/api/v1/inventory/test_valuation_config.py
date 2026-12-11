"""Stock valuation configuration (NAP-139 / S2).

Configuration only — nothing here posts a journal entry, because nothing does
yet. What these tests pin down is the shape S3 will rely on: which accounts a
category points at, who is allowed to set them, and above all that a tenant
which never touches the screen is completely unaffected.
"""

import uuid

import pytest

from api.v1.accounting.models import Account, AccountType
from api.v1.accounting.seed import _DEFAULT_ACCOUNTS, seed_accounting_defaults
from api.v1.products.models import CostMethod, ProductCategory
from tests.api.v1.inventory.conftest import with_counterparty

# The three accounts NAP-139 added, plus the COGS account it reuses.
STOCK_ACCOUNT_CODES = ("1210", "1220", "1230")
EXPENSE_ACCOUNT_CODE = "5000"


@pytest.fixture
def category(db, seeded_company):
    row = ProductCategory(
        company_id=seeded_company.id,
        name=f"Cat {uuid.uuid4().hex[:6]}",
        complete_name=f"Cat {uuid.uuid4().hex[:6]}",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _account(db, company_id, code):
    return db.query(Account).filter_by(company_id=company_id, code=code).first()


# ── Seeded chart ─────────────────────────────────────────────────────────────


def test_seed_creates_the_stock_accounts(db, fresh_company):
    """AC — a newly seeded tenant has the stock accounts in its chart."""
    seed_accounting_defaults(db)

    for code in STOCK_ACCOUNT_CODES:
        account = _account(db, fresh_company.id, code)
        assert account is not None, f"{code} missing from the seeded chart"
        assert account.type == AccountType.asset

    # The fourth is deliberately the existing COGS account rather than a new
    # one — two cost-of-goods accounts would split the P&L.
    assert _account(db, fresh_company.id, EXPENSE_ACCOUNT_CODE) is not None


def test_reseed_does_not_duplicate_accounts(db, fresh_company):
    seed_accounting_defaults(db)
    seed_accounting_defaults(db)

    for code in STOCK_ACCOUNT_CODES:
        rows = db.query(Account).filter_by(company_id=fresh_company.id, code=code).all()
        assert len(rows) == 1


def test_seed_backfills_a_tenant_that_predates_the_stock_accounts(db, fresh_company):
    """The default chart grows as modules land.

    An all-or-nothing guard would hand the stock accounts to new tenants only,
    leaving every existing one with a feature it cannot configure.
    """
    seed_accounting_defaults(db)
    for code in STOCK_ACCOUNT_CODES:
        db.delete(_account(db, fresh_company.id, code))
    db.commit()

    seed_accounting_defaults(db)

    for code in STOCK_ACCOUNT_CODES:
        assert _account(db, fresh_company.id, code) is not None


def test_backfill_leaves_an_edited_account_alone(db, fresh_company):
    """A backfill, not a reset — a tenant's own renames survive."""
    seed_accounting_defaults(db)
    account = _account(db, fresh_company.id, "1210")
    account.name = "Our Own Stock Asset"
    db.commit()

    seed_accounting_defaults(db)

    db.refresh(account)
    assert account.name == "Our Own Stock Asset"
    assert (
        len(db.query(Account).filter_by(company_id=fresh_company.id, code="1210").all())
        == 1
    )


# ── Category configuration ───────────────────────────────────────────────────


def test_valuation_is_off_by_default(client, inventory_admin_headers, category):
    """The safety property the whole story rests on."""
    resp = client.get(
        f"/inventory/valuation/categories/{category.id}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["stock_valuation"] is False
    assert body["stock_valuation_account_id"] is None
    assert body["stock_input_account_id"] is None
    assert body["stock_output_account_id"] is None
    assert body["stock_expense_account_id"] is None


def test_enabling_valuation_persists(
    client, db, seeded_company, inventory_admin_headers, category
):
    """AC — enable valuation, pick accounts, and it survives a reload."""
    valuation = _account(db, seeded_company.id, "1210")
    expense = _account(db, seeded_company.id, EXPENSE_ACCOUNT_CODE)

    resp = client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={
            "stock_valuation": True,
            "stock_valuation_account_id": str(valuation.id),
            "stock_expense_account_id": str(expense.id),
        },
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    reloaded = client.get(
        f"/inventory/valuation/categories/{category.id}",
        headers=inventory_admin_headers,
    ).json()
    assert reloaded["stock_valuation"] is True
    assert reloaded["stock_valuation_account_id"] == str(valuation.id)
    assert reloaded["stock_expense_account_id"] == str(expense.id)


def test_an_account_can_be_cleared(
    client, db, seeded_company, inventory_admin_headers, category
):
    """null must mean "unset", not "unchanged" — or the screen can never undo."""
    valuation = _account(db, seeded_company.id, "1210")
    client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation_account_id": str(valuation.id)},
        headers=inventory_admin_headers,
    )

    resp = client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation_account_id": None},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["stock_valuation_account_id"] is None


def test_omitting_a_field_leaves_it_alone(
    client, db, seeded_company, inventory_admin_headers, category
):
    valuation = _account(db, seeded_company.id, "1210")
    client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation": True, "stock_valuation_account_id": str(valuation.id)},
        headers=inventory_admin_headers,
    )

    resp = client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation": False},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["stock_valuation"] is False
    # The account survives the toggle going off, so turning it back on doesn't
    # mean re-picking everything.
    assert resp.json()["stock_valuation_account_id"] == str(valuation.id)


def test_categories_are_listed_with_their_settings(
    client, inventory_admin_headers, category
):
    resp = client.get(
        "/inventory/valuation/categories", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    row = next(r for r in resp.json() if r["id"] == str(category.id))
    assert row["stock_valuation"] is False


def test_account_options_come_from_the_real_chart(
    client, db, seeded_company, inventory_admin_headers
):
    """AC — accounts are the accounting module's, not a parallel list."""
    resp = client.get("/inventory/valuation/accounts", headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text

    codes = {row["code"] for row in resp.json()}
    for code in (*STOCK_ACCOUNT_CODES, EXPENSE_ACCOUNT_CODE):
        assert code in codes

    ids = {row["id"] for row in resp.json()}
    real = {
        str(a.id)
        for a in db.query(Account).filter_by(company_id=seeded_company.id).all()
    }
    assert ids <= real


def test_archived_accounts_are_not_offered(
    client, db, seeded_company, inventory_admin_headers
):
    account = _account(db, seeded_company.id, "1210")
    account.is_active = False
    db.commit()

    resp = client.get("/inventory/valuation/accounts", headers=inventory_admin_headers)
    assert "1210" not in {row["code"] for row in resp.json()}

    account.is_active = True
    db.commit()


# ── Tenancy & permissions ────────────────────────────────────────────────────


def test_another_tenants_account_is_404(
    client, db, fresh_company, inventory_admin_headers, category
):
    """AC — an account belonging to another tenant is 404."""
    seed_accounting_defaults(db)
    outsider = _account(db, fresh_company.id, "1210")
    assert outsider is not None

    resp = client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation_account_id": str(outsider.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_unknown_account_is_404(client, inventory_admin_headers, category):
    resp = client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation_account_id": str(uuid.uuid4())},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_another_tenants_category_is_404(
    client, db, fresh_company, inventory_admin_headers
):
    outsider = ProductCategory(company_id=fresh_company.id, name="Theirs")
    db.add(outsider)
    db.commit()

    resp = client.get(
        f"/inventory/valuation/categories/{outsider.id}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_setting_valuation_needs_configure(client, inventory_user_headers, category):
    """An operator who receives goods all day never re-points the ledger."""
    assert (
        client.patch(
            f"/inventory/valuation/categories/{category.id}",
            json={"stock_valuation": True},
            headers=inventory_user_headers,
        ).status_code
        == 403
    )


def test_reading_valuation_settings_needs_only_read(client, inventory_user_headers):
    """Module-wide rule (NAP-136): a GET never demands write rights.

    The screen is hidden from a User by the nav gate, not by a 403 that would
    equally break any other screen wanting to show a category's accounts.
    """
    assert (
        client.get(
            "/inventory/valuation/categories", headers=inventory_user_headers
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/inventory/valuation/accounts", headers=inventory_user_headers
        ).status_code
        == 200
    )


def test_manager_can_configure_valuation(client, inventory_manager_headers, category):
    resp = client.patch(
        f"/inventory/valuation/categories/{category.id}",
        json={"stock_valuation": True},
        headers=inventory_manager_headers,
    )
    assert resp.status_code == 200, resp.text


# ── Cost method ──────────────────────────────────────────────────────────────


def test_cost_method_defaults_to_standard(db, seeded_company):
    """AC — `standard` is the default and uses the existing standard_price."""
    from api.v1.products.models import (
        ProductTemplate,
        ProductTracking,
        ProductType,
        UoM,
        UoMCategory,
    )

    uom = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if uom is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()

    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Widget {uuid.uuid4().hex[:4]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.commit()
    db.refresh(template)

    assert template.cost_method == CostMethod.standard


def test_stock_accounts_are_in_the_default_list_once():
    """Guards the seed table itself against a copy-paste duplicate."""
    codes = [row[0] for row in _DEFAULT_ACCOUNTS]
    assert len(codes) == len(set(codes))
    for code in STOCK_ACCOUNT_CODES:
        assert codes.count(code) == 1


# ── The safety property ──────────────────────────────────────────────────────


def test_a_receipt_under_valuation_off_behaves_exactly_as_before(
    client, db, seeded_company, seeded_inventory, inventory_admin_headers
):
    """AC — with valuation off, stock moves behave byte-for-byte as today.

    Trivially true right now because nothing posts yet. It is here as the
    tripwire for NAP-140: the moment posting exists, this fails loudly if an
    entry is written for a category that never opted in.
    """
    from api.v1.accounting.models import AccountMove
    from api.v1.inventory.models import StockLocation
    from api.v1.inventory.services import get_available_quantity
    from api.v1.products.models import (
        ProductTemplate,
        ProductTracking,
        ProductType,
        ProductVariant,
        UoM,
    )

    uom = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Unvalued {uuid.uuid4().hex[:4]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)

    entries_before = db.query(AccountMove).count()

    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(variant.id), "product_uom_qty": "4"}]}
        ),
        headers=inventory_admin_headers,
    ).json()
    validated = client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    assert validated.status_code == 200, validated.text
    assert validated.json()["status"] == "done"

    db.expire_all()
    stock = (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )
    assert get_available_quantity(db, variant, stock) == 4

    # Nothing reached the ledger.
    assert db.query(AccountMove).count() == entries_before
