"""Product categories: what they own, and what they refuse.

Four changes, all on the same object, so they share a file:

* **Delete is guarded.** ``parent_id`` is ``ON DELETE CASCADE`` and
  ``categ_id`` is ``ON DELETE SET NULL``, so before this the database would
  quietly take a whole branch, or leave products with no category — and a
  product with no category has no valuation accounts, so its next movement
  stops posting. Neither is recoverable by whoever clicked Delete.
* **A category can be a root.** Omitting the parent still means "under All";
  sending an explicit ``null`` now means "a root of its own". Before, the
  default reparented every attempt and a second top level was unreachable.
* **Valuation lives here.** ``stock_valuation`` is Odoo's Automated: turning it
  on backfills any account left blank from the seeded chart, the way Odoo's
  company-level defaults arrive pre-filled.
* **The costing method is a category default**, seeded onto products at
  creation and never enforced afterwards.
"""

import uuid

import pytest

from api.v1.accounting.models import Account
from api.v1.accounting.seed import seed_accounting_defaults
from api.v1.products.models import (
    CostMethod,
    ProductCategory,
    ProductTemplate,
    UoM,
    UoMCategory,
)


@pytest.fixture(autouse=True)
def chart(db, seeded_company):
    """The seeded chart of accounts.

    Backfilling valuation accounts resolves them by code, so without a chart
    there is nothing to resolve and every account comes back blank — which is
    correct behaviour on a hand-built chart, and useless as a test of the
    backfill itself.
    """
    seed_accounting_defaults(db)


@pytest.fixture(autouse=True)
def uom(db, seeded_company):
    """Creating a product needs a unit of measure to default to."""
    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(
            company_id=seeded_company.id, name=f"U {uuid.uuid4().hex[:6]}"
        )
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


@pytest.fixture
def inventory_admin_headers(client, db, seeded_company):
    """The other write path's role.

    `/inventory/valuation/categories` is gated on `inventory:configure`, which a
    Product Admin does not have — and that separation is the whole reason the
    route still exists (an Inventory Manager with no product rights has no other
    way to set these).
    """
    from tests.api.v1.products.conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Admin")]
    )
    return _login(client, creds)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _cat(client, headers, name=None, **body):
    resp = client.post(
        "/products/categories",
        json={"name": name or f"C{uuid.uuid4().hex[:6]}", **body},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def _product(client, headers, categ_id=None, **body):
    payload = {"name": f"P{uuid.uuid4().hex[:6]}", **body}
    if categ_id:
        payload["categ_id"] = categ_id
    resp = client.post("/products", json=payload, headers=payload.pop("_h", headers))
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


# ── Delete is guarded ─────────────────────────────────────────────────────────


def test_a_category_holding_products_cannot_be_deleted(client, product_admin_headers):
    cat = _cat(client, product_admin_headers)
    _product(client, product_admin_headers, categ_id=cat["id"])

    resp = client.delete(
        f"/products/categories/{cat['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 409, resp.text
    # The message has to say what to do, not just that it refused.
    assert "move them" in resp.text.lower()


def test_the_refusal_names_how_many(client, product_admin_headers):
    cat = _cat(client, product_admin_headers)
    for _ in range(3):
        _product(client, product_admin_headers, categ_id=cat["id"])

    resp = client.delete(
        f"/products/categories/{cat['id']}", headers=product_admin_headers
    )
    assert "3 products" in resp.text


def test_a_category_with_children_cannot_be_deleted(client, product_admin_headers):
    parent = _cat(client, product_admin_headers)
    _cat(client, product_admin_headers, parent_id=parent["id"])

    resp = client.delete(
        f"/products/categories/{parent['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 409, resp.text
    # Cascade would have taken the branch silently.
    assert "beneath it" in resp.text


def test_an_empty_category_still_deletes(client, db, product_admin_headers):
    cat = _cat(client, product_admin_headers)

    resp = client.delete(
        f"/products/categories/{cat['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 204, resp.text
    assert db.query(ProductCategory).filter_by(id=cat["id"]).first() is None


def test_moving_the_products_out_unblocks_the_delete(client, db, product_admin_headers):
    cat = _cat(client, product_admin_headers)
    other = _cat(client, product_admin_headers)
    product = _product(client, product_admin_headers, categ_id=cat["id"])

    assert (
        client.delete(
            f"/products/categories/{cat['id']}", headers=product_admin_headers
        ).status_code
        == 409
    )

    client.put(
        f"/products/{product['id']}",
        json={"categ_id": other["id"]},
        headers=product_admin_headers,
    )
    assert (
        client.delete(
            f"/products/categories/{cat['id']}", headers=product_admin_headers
        ).status_code
        == 204
    )


# ── Top level ─────────────────────────────────────────────────────────────────


def test_an_explicit_null_parent_makes_a_root(client, product_admin_headers):
    """The gap this closes: the default reparented every attempt, so a second
    top-level category could not be created at all."""
    cat = _cat(client, product_admin_headers, parent_id=None, name="Raw Materials")

    assert cat["parent_id"] is None
    # A root's path is just its own name.
    assert cat["complete_name"] == "Raw Materials"


def test_omitting_the_parent_still_lands_under_the_default(
    client, db, seeded_company, product_admin_headers
):
    """Unchanged for every existing caller — omitted and null are different
    requests and have to stay that way."""
    root = (
        db.query(ProductCategory)
        .filter_by(company_id=seeded_company.id, is_seed=True)
        .filter(ProductCategory.parent_id.is_(None))
        .first()
    )
    if root is None:
        root = ProductCategory(
            company_id=seeded_company.id,
            name="Default",
            complete_name="Default",
            is_seed=True,
        )
        db.add(root)
        db.commit()

    resp = client.post(
        "/products/categories",
        json={"name": f"C{uuid.uuid4().hex[:6]}"},
        headers=product_admin_headers,
    )
    assert resp.status_code in (200, 201), resp.text
    assert resp.json()["parent_id"] == str(root.id)


def test_a_named_parent_is_honoured(client, product_admin_headers):
    parent = _cat(client, product_admin_headers, parent_id=None, name="Consumables")
    child = _cat(client, product_admin_headers, parent_id=parent["id"], name="Gloves")

    assert child["parent_id"] == parent["id"]
    assert child["complete_name"] == "Consumables / Gloves"


def test_an_unknown_parent_is_a_404(client, product_admin_headers):
    resp = client.post(
        "/products/categories",
        json={"name": "Orphan", "parent_id": str(uuid.uuid4())},
        headers=product_admin_headers,
    )
    assert resp.status_code == 404, resp.text


# ── Valuation ─────────────────────────────────────────────────────────────────


def test_turning_valuation_on_fills_the_accounts_from_the_chart(
    client, db, seeded_company, product_admin_headers
):
    """Odoo's Automated mode: the accounts arrive already filled, because they
    are company defaults rather than something copied from the parent."""
    cat = _cat(client, product_admin_headers, stock_valuation=True)

    assert cat["stock_valuation"] is True
    for field in (
        "stock_valuation_account_id",
        "stock_input_account_id",
        "stock_output_account_id",
        "stock_expense_account_id",
        "stock_price_difference_account_id",
    ):
        assert cat[field] is not None, f"{field} was left blank"

    # And they are the seeded codes, not arbitrary accounts.
    valuation = db.query(Account).filter_by(id=cat["stock_valuation_account_id"]).one()
    assert valuation.code == "1210"


def test_an_account_the_caller_names_is_not_overwritten(
    client, db, seeded_company, product_admin_headers
):
    expense = (
        db.query(Account).filter_by(company_id=seeded_company.id, code="5900").one()
    )
    cat = _cat(
        client,
        product_admin_headers,
        stock_valuation=True,
        stock_expense_account_id=str(expense.id),
    )

    # Backfill only reaches the blanks.
    assert cat["stock_expense_account_id"] == str(expense.id)
    assert cat["stock_valuation_account_id"] is not None


def test_manual_valuation_fills_nothing(client, product_admin_headers):
    """Manual is Odoo's periodic: stock moves, nothing posts, and accounts it
    will never use should not be quietly populated."""
    cat = _cat(client, product_admin_headers, stock_valuation=False)

    assert cat["stock_valuation"] is False
    assert cat["stock_valuation_account_id"] is None


def test_switching_an_existing_category_to_automatic_backfills(
    client, product_admin_headers
):
    cat = _cat(client, product_admin_headers)
    assert cat["stock_valuation_account_id"] is None

    resp = client.put(
        f"/products/categories/{cat['id']}",
        json={"stock_valuation": True},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["stock_valuation_account_id"] is not None


def test_switching_back_to_manual_keeps_the_accounts(client, product_admin_headers):
    """Turning it off is not the same as forgetting the setup. Someone who
    flips it back on should not have to configure it twice."""
    cat = _cat(client, product_admin_headers, stock_valuation=True)
    resp = client.put(
        f"/products/categories/{cat['id']}",
        json={"stock_valuation": False},
        headers=product_admin_headers,
    )
    assert resp.json()["stock_valuation"] is False
    assert resp.json()["stock_valuation_account_id"] is not None


# ── Costing method ────────────────────────────────────────────────────────────


def test_a_category_defaults_to_standard(client, product_admin_headers):
    assert _cat(client, product_admin_headers)["cost_method"] == "standard"


def test_a_new_product_inherits_its_category_costing_method(
    client, db, product_admin_headers
):
    cat = _cat(client, product_admin_headers, cost_method="average")
    product = _product(client, product_admin_headers, categ_id=cat["id"])

    template = db.query(ProductTemplate).filter_by(id=product["id"]).one()
    assert template.cost_method == CostMethod.average


def test_naming_a_costing_method_beats_the_category(client, db, product_admin_headers):
    cat = _cat(client, product_admin_headers, cost_method="average")
    product = _product(
        client, product_admin_headers, categ_id=cat["id"], cost_method="standard"
    )

    template = db.query(ProductTemplate).filter_by(id=product["id"]).one()
    assert template.cost_method == CostMethod.standard


def test_changing_a_category_does_not_recost_products_already_in_it(
    client, db, product_admin_headers
):
    """A default, not a rule. Re-costing everything on a dropdown change is a
    stock revaluation, and it is not what this field is for."""
    cat = _cat(client, product_admin_headers, cost_method="standard")
    product = _product(client, product_admin_headers, categ_id=cat["id"])

    client.put(
        f"/products/categories/{cat['id']}",
        json={"cost_method": "average"},
        headers=product_admin_headers,
    )

    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=product["id"]).one()
    assert template.cost_method == CostMethod.standard


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenant_s_category_is_a_404(client, db, product_admin_headers):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    foreign = ProductCategory(
        company_id=other.id, name="Foreign", complete_name="Foreign"
    )
    db.add(foreign)
    db.commit()

    resp = client.delete(
        f"/products/categories/{foreign.id}", headers=product_admin_headers
    )
    assert resp.status_code == 404, resp.text


# ── The other write path, and what it left behind ─────────────────────────────


def test_the_inventory_route_fills_the_accounts_too(
    client, db, seeded_company, product_admin_headers, inventory_admin_headers
):
    """Two write paths for one column, and only one of them backfilling, is how
    a category ends up Automated with a null Stock Valuation account.

    Nothing shows it. Every configuration screen reads fine, and the failure
    surfaces much later as a refused receipt naming a category the operator
    never touched.
    """
    cat = _cat(client, product_admin_headers)

    resp = client.patch(
        f"/inventory/valuation/categories/{cat['id']}",
        json={"stock_valuation": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["stock_valuation_account_id"] is not None
    assert resp.json()["stock_input_account_id"] is not None


def test_an_account_named_on_that_route_still_wins(
    client, db, seeded_company, product_admin_headers, inventory_admin_headers
):
    expense = (
        db.query(Account).filter_by(company_id=seeded_company.id, code="5900").one()
    )
    cat = _cat(client, product_admin_headers)

    resp = client.patch(
        f"/inventory/valuation/categories/{cat['id']}",
        json={"stock_valuation": True, "stock_expense_account_id": str(expense.id)},
        headers=inventory_admin_headers,
    )
    assert resp.json()["stock_expense_account_id"] == str(expense.id)
    assert resp.json()["stock_valuation_account_id"] is not None


def test_the_boot_repair_fills_a_category_left_broken(
    client, db, seeded_company, product_admin_headers
):
    """The state a tenant can already be carrying: valuation on, accounts null.
    Written straight to the row, because no route produces it any more."""
    from api.v1.products.seed import seed_products_defaults

    cat = _cat(client, product_admin_headers, stock_valuation=True)
    row = db.query(ProductCategory).filter_by(id=cat["id"]).one()
    row.stock_valuation_account_id = None
    row.stock_input_account_id = None
    db.commit()

    seed_products_defaults(db)

    db.expire_all()
    row = db.query(ProductCategory).filter_by(id=cat["id"]).one()
    assert row.stock_valuation_account_id is not None
    assert row.stock_input_account_id is not None


def test_the_boot_repair_leaves_a_manual_category_alone(
    client, db, product_admin_headers
):
    """Manual posts nothing, so it has no accounts to need."""
    from api.v1.products.seed import seed_products_defaults

    cat = _cat(client, product_admin_headers, stock_valuation=False)
    seed_products_defaults(db)

    db.expire_all()
    row = db.query(ProductCategory).filter_by(id=cat["id"]).one()
    assert row.stock_valuation is False
    assert row.stock_valuation_account_id is None
