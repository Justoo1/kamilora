"""PROD-210a/b: `product.packaging` port (§4.10).

Packaging is per-variant config; `product_uom_id` mirrors the product's
UoM (related readonly); `sequence` orders (first = default); barcode is
copy=False (template copies do NOT duplicate packagings). The
`packaging_enabled` tenant flag (§7) gates the UI ONLY — the API stays
accessible (§13). Guards use the merged `products` app (§6.2 config surface).
"""

import uuid

from api.v1.products.models import ProductPackaging, ProductVariant, UoM, UoMCategory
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


def _post_template(client, db, headers, company_id):
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json(), uom


def _variant_of(db, template_id):
    return db.query(ProductVariant).filter_by(product_tmpl_id=template_id).first()


def _post_packaging(client, headers, variant_id, **fields):
    resp = client.post(
        "/products/packaging",
        json={
            "name": fields.pop("name", f"Box {uuid.uuid4().hex[:6]}"),
            "product_id": str(variant_id),
            "qty": fields.pop("qty", "12"),
            **fields,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_packaging_crud_round_trip(client, db, seeded_company, product_admin_headers):
    template, _uom = _post_template(
        client, db, product_admin_headers, seeded_company.id
    )
    variant = _variant_of(db, template["id"])

    created = _post_packaging(
        client, product_admin_headers, variant.id, barcode=f"PK{uuid.uuid4().hex[:8]}"
    )
    assert created["product_id"] == str(variant.id)

    got = client.get(
        f"/products/packaging/{created['id']}", headers=product_admin_headers
    ).json()
    assert got["name"] == created["name"]

    updated = client.put(
        f"/products/packaging/{created['id']}",
        json={"qty": "24"},
        headers=product_admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["qty"] == "24" or float(updated.json()["qty"]) == 24.0

    resp = client.delete(
        f"/products/packaging/{created['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 204
    assert (
        client.get(
            f"/products/packaging/{created['id']}", headers=product_admin_headers
        ).status_code
        == 404
    )


def test_product_uom_id_mirrors_variant_uom(
    client, db, seeded_company, product_admin_headers
):
    template, uom = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = _variant_of(db, template["id"])

    created = _post_packaging(client, product_admin_headers, variant.id)
    assert created["product_uom_id"] == str(uom.id)  # related readonly echo


def test_sequence_orders_default_first(
    client, db, seeded_company, product_admin_headers
):
    template, _uom = _post_template(
        client, db, product_admin_headers, seeded_company.id
    )
    variant = _variant_of(db, template["id"])
    second = _post_packaging(
        client, product_admin_headers, variant.id, name="Pallet", sequence=5
    )
    first = _post_packaging(
        client, product_admin_headers, variant.id, name="Box", sequence=1
    )

    body = client.get(
        f"/products/packaging?product_id={variant.id}",
        headers=product_admin_headers,
    ).json()
    names = [row["name"] for row in body["items"]]
    assert names.index(first["name"]) < names.index(second["name"])


def test_barcode_not_copied(client, db, seeded_company, product_admin_headers):
    # §4.10 barcode copy=False — duplicating the template does NOT duplicate
    # packagings (they belong to the source variants), so no barcode dup.
    template, _uom = _post_template(
        client, db, product_admin_headers, seeded_company.id
    )
    variant = _variant_of(db, template["id"])
    _post_packaging(
        client, product_admin_headers, variant.id, barcode=f"PK{uuid.uuid4().hex[:8]}"
    )

    copy = client.post(
        f"/products/{template['id']}/copy", headers=product_admin_headers
    )
    assert copy.status_code in (200, 201), copy.text
    copy_variants = (
        db.query(ProductVariant).filter_by(product_tmpl_id=copy.json()["id"]).all()
    )
    copy_packagings = (
        db.query(ProductPackaging)
        .filter(ProductPackaging.product_id.in_([v.id for v in copy_variants]))
        .all()
    )
    assert copy_packagings == []


def test_api_accessible_when_flag_off(
    client, db, seeded_company, product_admin_headers
):
    # §13: packaging_enabled gates the UI only.
    resp = client.put(
        "/products/settings/",
        json={"packaging_enabled": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    template, _uom = _post_template(
        client, db, product_admin_headers, seeded_company.id
    )
    variant = _variant_of(db, template["id"])
    created = _post_packaging(client, product_admin_headers, variant.id)

    listed = client.get("/products/packaging", headers=product_admin_headers)
    assert listed.status_code == 200
    assert any(row["id"] == created["id"] for row in listed.json()["items"])


def test_include_archived_param(client, db, seeded_company, product_admin_headers):
    # D-6c list convention — accepted as a documented no-op (§4.10 has no
    # active column, like attributes).
    resp = client.get(
        "/products/packaging?include_archived=true", headers=product_admin_headers
    )
    assert resp.status_code == 200


def test_cross_tenant_packaging_404(
    client, db, fresh_company, seeded_company, product_admin_headers
):
    uom = _ensure_uom(db, fresh_company.id)
    from api.v1.products.models import ProductTemplate

    tmpl = ProductTemplate(
        company_id=fresh_company.id, name="Foreign", uom_id=uom.id, uom_po_id=uom.id
    )
    db.add(tmpl)
    db.flush()
    v = ProductVariant(
        company_id=fresh_company.id, product_tmpl_id=tmpl.id, combination_indices=""
    )
    db.add(v)
    db.flush()
    foreign = ProductPackaging(
        company_id=fresh_company.id, name="Foreign Box", product_id=v.id
    )
    db.add(foreign)
    db.commit()

    resp = client.get(
        f"/products/packaging/{foreign.id}", headers=product_admin_headers
    )
    assert resp.status_code == 404


def test_openapi_smoke_packaging_routes(client):
    paths = route_paths(client.app)
    assert "/products/packaging" in paths
    assert "/products/packaging/{packaging_id}" in paths
    assert "put" in paths["/products/packaging/{packaging_id}"]
    assert "delete" in paths["/products/packaging/{packaging_id}"]
