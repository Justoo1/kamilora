"""An `inventory` grant satisfies the equivalent `products` check.

Products and Inventory are one surface to the people using them: the sidebar
puts Products *inside* Inventory, the overview counts stock per product, and a
receipt cannot be entered without reading the catalogue. Requiring two separate
grants to walk one screen was the D-11/D-12 mistake at a larger scale — an
Inventory Admin who could receive goods but not read the product they were
receiving.

So `require_products_*` now accepts either app, per the mapping in
``products/dependencies.INVENTORY_EQUIVALENT``. Two properties matter and are
pinned here:

* **It runs one way only.** A products grant still says nothing about inventory,
  so nobody gains warehouse rights by holding the catalogue.
* **The tier still bites.** Borrowing `read` does not hand over `delete`.
"""

import uuid

import pytest

from .conftest import _login, _make_role_user


@pytest.fixture
def inventory_user_headers(client, db, seeded_company):
    """Inventory's bottom tier: read/create/update, no delete, no configure."""
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory User")]
    )
    return _login(client, creds)


@pytest.fixture
def inventory_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def unrelated_app_headers(client, db, seeded_company):
    """Holds a group on neither app — the control, so a 200 below is the merge
    and not simply an unguarded endpoint."""
    creds = _make_role_user(
        client, db, seeded_company, groups=[("users", "Internal User")]
    )
    return _login(client, creds)


def _category_payload():
    return {"name": f"Cat {uuid.uuid4().hex[:6]}"}


# ── Reads ─────────────────────────────────────────────────────────────────────


def test_inventory_read_can_list_products(client, inventory_user_headers):
    resp = client.get("/products?size=5", headers=inventory_user_headers)
    assert resp.status_code == 200, resp.text


def test_inventory_read_can_list_categories(client, inventory_user_headers):
    """The exact cross-app 403 that started this: a user who can see the product
    list could not read the category filter on it."""
    resp = client.get("/products/categories", headers=inventory_user_headers)
    assert resp.status_code == 200, resp.text


def test_no_grant_on_either_app_is_still_refused(client, unrelated_app_headers):
    resp = client.get("/products?size=5", headers=unrelated_app_headers)
    assert resp.status_code == 403, resp.text


# ── Writes ────────────────────────────────────────────────────────────────────


def test_inventory_create_can_create_a_category(client, inventory_user_headers):
    resp = client.post(
        "/products/categories",
        json=_category_payload(),
        headers=inventory_user_headers,
    )
    assert resp.status_code == 201, resp.text


def test_inventory_user_cannot_delete_without_inventory_delete(
    client, inventory_user_headers, inventory_admin_headers
):
    """The tier survives the merge: Inventory User borrows read/create/update,
    and `delete` is not among them."""
    created = client.post(
        "/products/categories",
        json=_category_payload(),
        headers=inventory_admin_headers,
    )
    assert created.status_code == 201, created.text
    category_id = created.json()["id"]

    refused = client.delete(
        f"/products/categories/{category_id}", headers=inventory_user_headers
    )
    assert refused.status_code == 403, refused.text

    # And the tier that does hold it succeeds, so the 403 above is about the
    # right and not about the row.
    allowed = client.delete(
        f"/products/categories/{category_id}", headers=inventory_admin_headers
    )
    assert allowed.status_code == 204, allowed.text


# ── One-directional ───────────────────────────────────────────────────────────


def test_another_apps_grant_confers_no_inventory_rights(client, db, seeded_company):
    """The bridge runs one way, and only between these two apps.

    This used to hand a user Product Admin and check the warehouse stayed shut.
    That is no longer expressible — products has no groups of its own (NAP-217)
    and, more to the point, the two apps are deliberately no longer strangers:
    `require_products_*` accepts an inventory grant on purpose.

    So the claim moves to an app that genuinely is unrelated. What it still
    pins is the real one: the equivalence is a bridge from inventory TO
    products, not a general amnesty.
    """
    from .conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("partners", "Contact Admin")]
    )
    headers = _login(client, creds)

    resp = client.get("/inventory/locations", headers=headers)
    assert resp.status_code == 403, resp.text
