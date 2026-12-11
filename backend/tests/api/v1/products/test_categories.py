"""PROD-202a: product category seed tree (§4.1).

The seed is a single root: `All` (`product_category_all`), the default generic
category, undeletable (`product.py:64-68`) — flagged `is_seed` per the uom-seed
precedent. That is all Odoo base data defines
(`product/data/product_data.xml`); `Saleable` and `Expenses` are Odoo *demo*
data and were dropped, so a tenant shapes its own tree under `All`.
Endpoints/guards land in PROD-202b/c.
"""

import uuid

from api.v1.products.models import ProductCategory
from api.v1.products.seed import seed_products_defaults
from tests.helpers.routes import route_paths


def _cats(db, company_id):
    return {
        c.name: c
        for c in db.query(ProductCategory).filter_by(company_id=company_id).all()
    }


def test_seed_creates_only_the_all_root_per_tenant(db, fresh_company):
    seed_products_defaults(db)
    cats = _cats(db, fresh_company.id)

    assert set(cats) == {"Default"}


def test_all_is_a_top_level_root(db, fresh_company):
    seed_products_defaults(db)
    cats = _cats(db, fresh_company.id)

    assert cats["Default"].parent_id is None


def test_all_category_flagged_undeletable(db, fresh_company):
    seed_products_defaults(db)
    cats = _cats(db, fresh_company.id)

    assert cats["Default"].is_seed is True


def test_seed_computes_complete_name(db, fresh_company):
    seed_products_defaults(db)
    cats = _cats(db, fresh_company.id)

    assert cats["Default"].complete_name == "Default"


def test_seed_is_idempotent_for_categories(db, fresh_company):
    seed_products_defaults(db)
    seed_products_defaults(db)

    assert db.query(ProductCategory).filter_by(company_id=fresh_company.id).count() == 1


def test_seed_backfills_the_root_for_a_tenant_that_predates_it(db, fresh_company):
    """The root has its own guard, so a tenant already carrying UoMs — which
    short-circuits the main seed — still picks the root up on the next boot."""
    seed_products_defaults(db)
    db.query(ProductCategory).filter_by(company_id=fresh_company.id).delete()
    db.commit()

    seed_products_defaults(db)

    cats = _cats(db, fresh_company.id)
    assert set(cats) == {"Default"}
    assert cats["Default"].is_seed is True


# ── PROD-202b: category CRUD endpoints (§4.1) ────────────────────────────────


def _ensure_all_root(db, company_id):
    """The seeded undeletable generic root for a tenant (create if the shared
    test DB predates the seed for this company)."""
    root = (
        db.query(ProductCategory)
        .filter_by(company_id=company_id, name="Default", is_seed=True)
        .filter(ProductCategory.parent_id.is_(None))
        .first()
    )
    if root is None:
        root = ProductCategory(
            company_id=company_id, name="Default", is_seed=True, complete_name="Default"
        )
        db.add(root)
        db.commit()
        db.refresh(root)
    return root


def _post_category(client, headers, name, parent_id=None):
    payload = {"name": name}
    if parent_id is not None:
        payload["parent_id"] = str(parent_id)
    resp = client.post("/products/categories", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_default_parent_is_all(client, db, seeded_company, product_admin_headers):
    root = _ensure_all_root(db, seeded_company.id)
    name = f"NoParent {uuid.uuid4().hex[:6]}"

    body = _post_category(client, product_admin_headers, name)

    assert body["parent_id"] == str(root.id)
    assert body["complete_name"] == f"Default / {name}"


def test_complete_name_parent_child(client, db, seeded_company, product_admin_headers):
    _ensure_all_root(db, seeded_company.id)
    parent = _post_category(
        client, product_admin_headers, f"Electronics {uuid.uuid4().hex[:6]}"
    )
    child = _post_category(
        client, product_admin_headers, "Laptops", parent_id=parent["id"]
    )

    assert child["complete_name"] == f"{parent['complete_name']} / Laptops"

    got = client.get(
        f"/products/categories/{child['id']}", headers=product_admin_headers
    )
    assert got.status_code == 200
    assert got.json()["complete_name"] == child["complete_name"]


def test_complete_name_recomputes_on_reparent(
    client, db, seeded_company, product_admin_headers
):
    _ensure_all_root(db, seeded_company.id)
    parent = _post_category(
        client, product_admin_headers, f"Gadgets {uuid.uuid4().hex[:6]}"
    )
    child = _post_category(
        client, product_admin_headers, "Phones", parent_id=parent["id"]
    )

    new_name = f"Devices {uuid.uuid4().hex[:6]}"
    put = client.put(
        f"/products/categories/{parent['id']}",
        json={"name": new_name},
        headers=product_admin_headers,
    )
    assert put.status_code == 200, put.text

    got = client.get(
        f"/products/categories/{child['id']}", headers=product_admin_headers
    ).json()
    assert got["complete_name"] == f"Default / {new_name} / Phones"


def test_product_count_counts_subtree(
    client, db, seeded_company, product_admin_headers
):
    from api.v1.products.models import ProductTemplate, UoM, UoMCategory

    _ensure_all_root(db, seeded_company.id)
    parent = _post_category(
        client, product_admin_headers, f"Food {uuid.uuid4().hex[:6]}"
    )
    child = _post_category(
        client, product_admin_headers, "Snacks", parent_id=parent["id"]
    )

    uom = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if uom is None:
        uom_cat = UoMCategory(company_id=seeded_company.id, name="Unit-202b")
        db.add(uom_cat)
        db.flush()
        uom = UoM(company_id=seeded_company.id, category_id=uom_cat.id, name="Units")
        db.add(uom)
        db.flush()
    db.add(
        ProductTemplate(
            company_id=seeded_company.id,
            name="Crisps",
            categ_id=uuid.UUID(child["id"]),
            uom_id=uom.id,
            uom_po_id=uom.id,
        )
    )
    db.add(
        ProductTemplate(
            company_id=seeded_company.id,
            name="Biscuits",
            categ_id=uuid.UUID(parent["id"]),
            uom_id=uom.id,
            uom_po_id=uom.id,
        )
    )
    db.commit()

    got = client.get(
        f"/products/categories/{parent['id']}", headers=product_admin_headers
    ).json()
    # Subtree count: the parent's own template + the child's template.
    assert got["product_count"] == 2

    got_child = client.get(
        f"/products/categories/{child['id']}", headers=product_admin_headers
    ).json()
    assert got_child["product_count"] == 1


def test_recursion_forbidden(client, db, seeded_company, product_admin_headers):
    _ensure_all_root(db, seeded_company.id)
    a = _post_category(client, product_admin_headers, f"A {uuid.uuid4().hex[:6]}")
    b = _post_category(client, product_admin_headers, "B", parent_id=a["id"])

    to_self = client.put(
        f"/products/categories/{a['id']}",
        json={"parent_id": a["id"]},
        headers=product_admin_headers,
    )
    assert to_self.status_code == 422

    to_descendant = client.put(
        f"/products/categories/{a['id']}",
        json={"parent_id": b["id"]},
        headers=product_admin_headers,
    )
    assert to_descendant.status_code == 422
    body = to_descendant.json()
    assert body["code"] and body["message"]


def test_delete_all_category_blocked(client, db, seeded_company, product_admin_headers):
    root = _ensure_all_root(db, seeded_company.id)

    resp = client.delete(
        f"/products/categories/{root.id}", headers=product_admin_headers
    )
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "conflict"
    assert "default" in body["message"].lower()


def test_include_archived_param(client, db, seeded_company, product_admin_headers):
    _ensure_all_root(db, seeded_company.id)
    resp = client.get(
        "/products/categories",
        params={"include_archived": True},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200


def test_list_q_filter(client, db, seeded_company, product_admin_headers):
    _ensure_all_root(db, seeded_company.id)
    needle = f"Zzq{uuid.uuid4().hex[:6]}"
    _post_category(client, product_admin_headers, needle)

    resp = client.get(
        "/products/categories", params={"q": needle}, headers=product_admin_headers
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [i["name"] for i in items] == [needle]
    assert items[0]["complete_name"] == f"Default / {needle}"
    assert "product_count" in items[0]


def test_cross_tenant_category_404(client, db, product_admin_headers):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    foreign = ProductCategory(
        company_id=other.id, name="Foreign", complete_name="Foreign"
    )
    db.add(foreign)
    db.commit()

    resp = client.get(
        f"/products/categories/{foreign.id}", headers=product_admin_headers
    )
    assert resp.status_code == 404


def test_product_manager_cannot_delete_category(
    client, db, seeded_company, product_admin_headers, product_manager_headers
):
    # Manager tier has create/update but NOT delete (§6.2 matrix).
    _ensure_all_root(db, seeded_company.id)
    cat = _post_category(
        client, product_manager_headers, f"MgrCat {uuid.uuid4().hex[:6]}"
    )

    resp = client.delete(
        f"/products/categories/{cat['id']}", headers=product_manager_headers
    )
    assert resp.status_code == 403

    resp = client.delete(
        f"/products/categories/{cat['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 204


def test_an_inventory_user_can_create_a_category(
    client, db, seeded_company, product_user_headers
):
    """Categories live under Products, not Configuration (NAP-218) — so the
    lowest tier files products into them. Only the warehouse's own setup is
    behind `configure`."""
    _ensure_all_root(db, seeded_company.id)
    resp = client.post(
        "/products/categories",
        json={"name": f"Reagents {uuid.uuid4().hex[:5]}"},
        headers=product_user_headers,
    )
    assert resp.status_code == 201, resp.text


def test_openapi_smoke_categories(client):
    paths = route_paths(client.app)
    assert "/products/categories" in paths
    assert "/products/categories/{cat_id}" in paths
    # PUT is the mutation verb (PROD-202b); the scaffold's PATCH is retired.
    assert "put" in paths["/products/categories/{cat_id}"]
    assert "patch" not in paths["/products/categories/{cat_id}"]


# ── Expiry warning window, per category (NAP-208) ─────────────────────────────
#
# How far ahead a batch counts as "expiring soon" belongs on the category, next
# to valuation, for the same reason: one setting covers a family of products
# rather than being retyped per item. NULL means "not my decision" — inherit
# from the parent, then the tenant, then the built-in 30 days.


def test_a_new_category_inherits_rather_than_defaulting_to_thirty(
    client, db, seeded_company, product_admin_headers
):
    """Two different states that must not collapse into one: "I say 30" and "I
    have not decided". Writing 30 on creation would take away any way to say
    the second, and a parent's setting would never reach its children again.
    """
    _ensure_all_root(db, seeded_company.id)

    body = _post_category(client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}")

    assert body["expiry_horizon_days"] is None
    assert body["effective_expiry_horizon_days"] == 30


def test_a_category_can_name_its_own_window(
    client, db, seeded_company, product_admin_headers
):
    _ensure_all_root(db, seeded_company.id)

    resp = client.post(
        "/products/categories",
        json={"name": f"Gloves {uuid.uuid4().hex[:6]}", "expiry_horizon_days": 180},
        headers=product_admin_headers,
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["expiry_horizon_days"] == 180
    assert resp.json()["effective_expiry_horizon_days"] == 180


def test_the_response_says_what_a_blank_window_resolves_to(
    client, db, seeded_company, product_admin_headers
):
    """The same lesson the valuation accounts learned: a rule described but not
    resolved is a rule nobody can check before saving. "Inherits" on its own
    does not tell you whether that means 30 or 180."""
    _ensure_all_root(db, seeded_company.id)
    parent = _post_category(client, product_admin_headers, f"P{uuid.uuid4().hex[:6]}")
    client.put(
        f"/products/categories/{parent['id']}",
        json={"expiry_horizon_days": 180},
        headers=product_admin_headers,
    )

    child = _post_category(
        client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}", parent["id"]
    )

    assert child["expiry_horizon_days"] is None
    assert child["effective_expiry_horizon_days"] == 180


def test_clearing_the_window_goes_back_to_inheriting(
    client, db, seeded_company, product_admin_headers
):
    """An explicit null is a different request from omitting the field, and it
    has to stay that way or a category can be set but never unset."""
    _ensure_all_root(db, seeded_company.id)
    cat = _post_category(client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}")
    client.put(
        f"/products/categories/{cat['id']}",
        json={"expiry_horizon_days": 7},
        headers=product_admin_headers,
    )

    resp = client.put(
        f"/products/categories/{cat['id']}",
        json={"expiry_horizon_days": None},
        headers=product_admin_headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["expiry_horizon_days"] is None
    assert resp.json()["effective_expiry_horizon_days"] == 30


def test_a_window_nobody_meant_to_type_is_refused(
    client, db, seeded_company, product_admin_headers
):
    """Ten years is not a warning window; it is the point past which somebody
    has typed into the wrong box."""
    _ensure_all_root(db, seeded_company.id)

    resp = client.post(
        "/products/categories",
        json={"name": f"C{uuid.uuid4().hex[:6]}", "expiry_horizon_days": 9999},
        headers=product_admin_headers,
    )

    assert resp.status_code == 422, resp.text


def test_a_negative_window_is_refused(
    client, db, seeded_company, product_admin_headers
):
    _ensure_all_root(db, seeded_company.id)

    resp = client.post(
        "/products/categories",
        json={"name": f"C{uuid.uuid4().hex[:6]}", "expiry_horizon_days": -1},
        headers=product_admin_headers,
    )

    assert resp.status_code == 422, resp.text


# ── Does an expiry window belong on this category at all? (NAP-208) ───────────
#
# Only a product tracked by batch or serial can carry an expiry date. A
# category holding none is one where the setting is a field answering a
# question nobody in it can ask, and a brand-new category holds nothing at all
# — so the form is told, rather than every category having to explain itself.


def _product_in(client, headers, categ_id, tracking):
    resp = client.post(
        "/products",
        json={
            "name": f"P{uuid.uuid4().hex[:6]}",
            "type": "consu",
            "is_storable": True,
            "tracking": tracking,
            "categ_id": str(categ_id),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _category(client, headers, cat_id):
    resp = client.get(f"/products/categories/{cat_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_new_category_has_nothing_to_warn_about(
    client, db, seeded_company, product_admin_headers
):
    _ensure_all_root(db, seeded_company.id)
    cat = _post_category(client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}")

    assert (
        _category(client, product_admin_headers, cat["id"])["has_tracked_products"]
        is False
    )


def test_a_batch_tracked_product_earns_the_window(
    client, db, seeded_company, product_admin_headers
):
    _ensure_all_root(db, seeded_company.id)
    cat = _post_category(client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}")
    _product_in(client, product_admin_headers, cat["id"], "lot")

    assert (
        _category(client, product_admin_headers, cat["id"])["has_tracked_products"]
        is True
    )


def test_a_by_quantity_product_does_not(
    client, db, seeded_company, product_admin_headers
):
    """The control. Stock that is not tracked has no batch to hold a date, so a
    category full of it still has nothing to warn about."""
    _ensure_all_root(db, seeded_company.id)
    cat = _post_category(client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}")
    _product_in(client, product_admin_headers, cat["id"], "none")

    body = _category(client, product_admin_headers, cat["id"])

    assert body["product_count"] == 1
    assert body["has_tracked_products"] is False


def test_a_parent_counts_what_its_children_hold(
    client, db, seeded_company, product_admin_headers
):
    """Setting the window on "Consumables" once is the whole point of putting it
    on a category, so a parent whose own shelf is empty but whose children are
    batch-tracked has to earn the field too."""
    _ensure_all_root(db, seeded_company.id)
    parent = _post_category(client, product_admin_headers, f"P{uuid.uuid4().hex[:6]}")
    child = _post_category(
        client, product_admin_headers, f"C{uuid.uuid4().hex[:6]}", parent["id"]
    )
    _product_in(client, product_admin_headers, child["id"], "lot")

    assert (
        _category(client, product_admin_headers, parent["id"])["has_tracked_products"]
        is True
    )
