"""PROD-301: pricelist CRUD — item scope hygiene (product_pricelist.py:
541-568), per-level required targets (469-474), the base-pricelist delete
guard (350-357, sees ARCHIVED referencing items), items-not-independently-
archivable (576-577), ISO country validation (D-15), and the §6.2 role
matrix (delete = Product Admin only; pricelists merged into products).
"""

import uuid

import pytest

from api.v1.products.models import (
    Pricelist,
    PricelistItem,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.helpers.routes import route_paths


def _ensure_uom(db, company_id):
    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


def _post_pricelist(client, headers, expect=201, **fields):
    resp = client.post(
        "/products/pricelists",
        json={"name": f"PL {uuid.uuid4().hex[:6]}", **fields},
        headers=headers,
    )
    assert resp.status_code == expect, resp.text
    return resp.json()


def _post_item(client, headers, pricelist_id, expect=201, **fields):
    resp = client.post(
        f"/products/pricelists/{pricelist_id}/items",
        json=fields,
        headers=headers,
    )
    assert resp.status_code == expect, resp.text
    return resp.json()


def _catalog_bits(client, db, admin_headers, company_id):
    """(template, variant, category) built through the API."""
    uom = _ensure_uom(db, company_id)
    template = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=admin_headers,
    ).json()
    variant = db.query(ProductVariant).filter_by(product_tmpl_id=template["id"]).one()
    category = client.post(
        "/products/categories",
        json={"name": f"Cat {uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    ).json()
    return template, variant, category


def test_pricelist_crud_round_trip(client, pricelist_manager_headers):
    created = _post_pricelist(
        client, pricelist_manager_headers, sequence=5, currency="USD"
    )
    # Display string "Name (Currency)" is NOT stored — client rebuilds it.
    assert "(" not in created["name"]
    assert created["currency"] == "USD"

    got = client.get(
        f"/products/pricelists/{created['id']}", headers=pricelist_manager_headers
    )
    assert got.status_code == 200

    updated = client.put(
        f"/products/pricelists/{created['id']}",
        json={"sequence": 3},
        headers=pricelist_manager_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["sequence"] == 3

    listed = client.get(
        "/products/pricelists", headers=pricelist_manager_headers
    ).json()
    assert any(row["id"] == created["id"] for row in listed["items"])


@pytest.mark.parametrize(
    ("applied_on", "kept", "nulled"),
    [
        ("3_global", (), ("product_id", "product_tmpl_id", "categ_id")),
        ("2_product_category", ("categ_id",), ("product_id", "product_tmpl_id")),
        ("1_product", ("product_tmpl_id",), ("product_id", "categ_id")),
        # Variant level keeps product_tmpl_id too (product_pricelist.py:566).
        ("0_product_variant", ("product_id", "product_tmpl_id"), ("categ_id",)),
    ],
)
def test_scope_hygiene_nulls_out_of_scope_fields(
    client,
    db,
    seeded_company,
    product_admin_headers,
    pricelist_manager_headers,
    applied_on,
    kept,
    nulled,
):
    template, variant, category = _catalog_bits(
        client, db, product_admin_headers, seeded_company.id
    )
    pl = _post_pricelist(client, pricelist_manager_headers)

    item = _post_item(
        client,
        pricelist_manager_headers,
        pl["id"],
        applied_on=applied_on,
        product_id=str(variant.id),
        product_tmpl_id=template["id"],
        categ_id=category["id"],
    )
    for field in nulled:
        assert item[field] is None, field
    for field in kept:
        assert item[field] is not None, field


def test_required_target_per_level_422(client, pricelist_manager_headers):
    pl = _post_pricelist(client, pricelist_manager_headers)
    _post_item(
        client,
        pricelist_manager_headers,
        pl["id"],
        applied_on="1_product",
        expect=422,
    )
    _post_item(
        client,
        pricelist_manager_headers,
        pl["id"],
        applied_on="0_product_variant",
        expect=422,
    )
    _post_item(
        client,
        pricelist_manager_headers,
        pl["id"],
        applied_on="2_product_category",
        expect=422,
    )
    # 3_global needs no target.
    _post_item(client, pricelist_manager_headers, pl["id"], applied_on="3_global")


def test_delete_blocked_by_base_pricelist_reference(
    client, db, seeded_company, pricelist_admin_headers
):
    base = _post_pricelist(client, pricelist_admin_headers, name="Base PL")
    consumer = _post_pricelist(client, pricelist_admin_headers, name="Consumer PL")
    _post_item(
        client,
        pricelist_admin_headers,
        consumer["id"],
        applied_on="3_global",
        compute_price="formula",
        base="pricelist",
        base_pricelist_id=base["id"],
    )

    resp = client.delete(
        f"/products/pricelists/{base['id']}", headers=pricelist_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "Consumer PL" in resp.json()["message"]

    # Archive the CONSUMER — its (now inactive) item must still block
    # (product_pricelist.py:350-357 searches with active_test=False).
    client.put(
        f"/products/pricelists/{consumer['id']}",
        json={"active": False},
        headers=pricelist_admin_headers,
    )
    resp = client.delete(
        f"/products/pricelists/{base['id']}", headers=pricelist_admin_headers
    )
    assert resp.status_code == 409, resp.text


def test_item_cannot_be_archived_independently_422(client, pricelist_manager_headers):
    pl = _post_pricelist(client, pricelist_manager_headers)
    item = _post_item(
        client, pricelist_manager_headers, pl["id"], applied_on="3_global"
    )

    resp = client.put(
        f"/products/pricelists/{pl['id']}/items/{item['id']}",
        json={"active": False},
        headers=pricelist_manager_headers,
    )
    assert resp.status_code == 422, resp.text


def test_archiving_pricelist_deactivates_items(client, db, pricelist_manager_headers):
    pl = _post_pricelist(client, pricelist_manager_headers)
    item = _post_item(
        client, pricelist_manager_headers, pl["id"], applied_on="3_global"
    )

    resp = client.put(
        f"/products/pricelists/{pl['id']}",
        json={"active": False},
        headers=pricelist_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()
    assert db.get(PricelistItem, uuid.UUID(item["id"])).active is False

    # include_archived (D-6c): hidden by default, visible on request.
    default_list = client.get(
        "/products/pricelists", headers=pricelist_manager_headers
    ).json()
    assert pl["id"] not in [row["id"] for row in default_list["items"]]
    archived_list = client.get(
        "/products/pricelists?include_archived=true",
        headers=pricelist_manager_headers,
    ).json()
    assert pl["id"] in [row["id"] for row in archived_list["items"]]


def test_invalid_country_code_422(client, pricelist_manager_headers):
    _post_pricelist(client, pricelist_manager_headers, country_codes=["XX"], expect=422)
    created = _post_pricelist(
        client, pricelist_manager_headers, country_codes=["us", "GH", "GH"]
    )
    # Normalized upper-case + deduped.
    assert sorted(created["country_codes"]) == ["GH", "US"]


def test_an_inventory_user_can_create_a_pricelist(client, pricelist_user_headers):
    """Pricelists fold into the products rights, and those are an operator's
    (NAP-218). Not behind `configure`: they are not on the Configuration tab,
    nor anywhere in the sidebar yet.

    `test_manager_cannot_delete` below is the boundary that still holds —
    deleting is Admin-only, whatever tier can create."""
    _post_pricelist(client, pricelist_user_headers)


def test_manager_cannot_delete(
    client, pricelist_manager_headers, pricelist_admin_headers
):
    pl = _post_pricelist(client, pricelist_admin_headers)
    resp = client.delete(
        f"/products/pricelists/{pl['id']}", headers=pricelist_manager_headers
    )
    assert resp.status_code == 403, resp.text


def test_unauthenticated_blocked(client):
    assert client.get("/products/pricelists").status_code == 401


def test_cross_tenant_pricelist_404(
    client, db, fresh_company, pricelist_manager_headers
):
    foreign = Pricelist(company_id=fresh_company.id, name="Foreign PL")
    db.add(foreign)
    db.commit()

    resp = client.get(
        f"/products/pricelists/{foreign.id}", headers=pricelist_manager_headers
    )
    assert resp.status_code == 404


def test_openapi_smoke_pricelist_routes(client):
    paths = route_paths(client.app)
    assert "/products/pricelists" in paths
    assert "/products/pricelists/{pricelist_id}" in paths
    assert "/products/pricelists/{pricelist_id}/items" in paths
    assert "/products/pricelists/{pricelist_id}/items/{item_id}" in paths
