"""PROD-214: verification stub — the `/products/settings/` surface is OWNED
by foundations PROD-105b (routes, get_or_create singleton, §7 implication
graph, discount_per_line disable stub). These tests re-assert that contract
from the catalog tree before PROD-226/228 consume it; they do NOT redefine
the endpoint.
"""

import uuid


def test_get_settings_returns_singleton(client, product_admin_headers):
    first = client.get("/products/settings/", headers=product_admin_headers)
    assert first.status_code == 200, first.text
    body = first.json()
    # All §7 flags/labels present.
    for field in (
        "variants_enabled",
        "packaging_enabled",
        "pricelists_enabled",
        "discount_per_line_enabled",
        "pricelist_mode",
        "weight_in_lbs",
        "volume_in_cubic_feet",
        "digits_product_price",
    ):
        assert field in body, field

    # get_or_create: a second read returns the same singleton.
    second = client.get("/products/settings/", headers=product_admin_headers).json()
    assert second == body


def test_put_settings_enforces_implication_graph(client, product_admin_headers):
    # advanced pricelist mode with pricelists disabled → 422 (§7).
    resp = client.put(
        "/products/settings/",
        json={"pricelists_enabled": False, "pricelist_mode": "advanced"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text

    # ¬pricelists_enabled ⇒ mode auto-corrects to basic.
    client.put(
        "/products/settings/",
        json={"pricelists_enabled": True, "pricelist_mode": "advanced"},
        headers=product_admin_headers,
    )
    downgraded = client.put(
        "/products/settings/",
        json={"pricelists_enabled": False},
        headers=product_admin_headers,
    )
    assert downgraded.status_code == 200, downgraded.text
    assert downgraded.json()["pricelist_mode"] == "basic"


def test_disabling_discount_per_line_saves_cleanly(client, product_admin_headers):
    # The Phase-2 pricelist rewrite is a documented no-op stub — disabling
    # must simply save with no pricelist rows present (§7).
    resp = client.put(
        "/products/settings/",
        json={"discount_per_line_enabled": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["discount_per_line_enabled"] is False


def test_settings_write_requires_update(client, product_user_headers):
    resp = client.put(
        "/products/settings/",
        json={"packaging_enabled": True},
        headers=product_user_headers,
    )
    assert resp.status_code == 403, resp.text
    # Flag state never gates the READ API itself (§13).
    read = client.get("/products/settings/", headers=product_user_headers)
    assert read.status_code == 200


def test_cross_tenant_settings_isolation(
    db, client, fresh_company, seeded_company, product_admin_headers
):
    from api.v1.products.models import ProductSettings

    # A foreign tenant's singleton with a distinctive flag value.
    foreign = ProductSettings(company_id=fresh_company.id, packaging_enabled=True)
    db.add(foreign)
    db.commit()

    resp = client.put(
        "/products/settings/",
        json={"packaging_enabled": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()

    # The write touched ONLY the caller's tenant row.
    assert db.get(ProductSettings, foreign.id).packaging_enabled is True
    ours = db.query(ProductSettings).filter_by(company_id=seeded_company.id).one()
    assert ours.packaging_enabled is False


def test_settings_singleton_unique_per_company(db, client, product_admin_headers):
    from api.v1.products.models import ProductSettings

    client.get("/products/settings/", headers=product_admin_headers)
    counts: dict[uuid.UUID, int] = {}
    for row in db.query(ProductSettings).all():
        counts[row.company_id] = counts.get(row.company_id, 0) + 1
    assert all(n == 1 for n in counts.values())
