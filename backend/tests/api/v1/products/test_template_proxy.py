"""PROD-204b/c: the D-1 proxy layer (§4.2, §4.3).

The six single-variant proxy fields read/write through the ONE variant only
when ``product_variant_count == 1`` (product_template.py:222-240); barcode
falls back to the single archived variant when 0 active (266-290); create
values are re-applied to the first variant (414-431); uom_po_id must share
the UoM category with uom_id — 422 on create, silently coerced on write
(386-390, 435-440); ``lst_price`` is a writable alias of ``list_price``.
"""

import uuid

from api.v1.products.models import ProductVariant, UoM, UoMCategory
from tests.helpers.routes import route_paths


def _uom_pair(db, company_id):
    """Two UoMs in the same category + one in a different category."""
    cat = UoMCategory(company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}")
    other_cat = UoMCategory(company_id=company_id, name=f"Oth {uuid.uuid4().hex[:6]}")
    db.add_all([cat, other_cat])
    db.flush()
    a = UoM(company_id=company_id, category_id=cat.id, name=f"A{uuid.uuid4().hex[:4]}")
    b = UoM(
        company_id=company_id,
        category_id=cat.id,
        name=f"B{uuid.uuid4().hex[:4]}",
        uom_type="smaller",
        factor=2,
    )
    c = UoM(
        company_id=company_id, category_id=other_cat.id, name=f"C{uuid.uuid4().hex[:4]}"
    )
    db.add_all([a, b, c])
    db.commit()
    return a, b, c


def _post_template(client, headers, **payload):
    resp = client.post("/products", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_values_reapplied_to_first_variant(
    client, db, seeded_company, product_admin_headers
):
    a, _, _ = _uom_pair(db, seeded_company.id)
    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
        barcode=f"BC{uuid.uuid4().hex[:8]}",
        default_code="SKU-1",
        standard_price="7.5",
        volume=2.0,
        weight=0.5,
    )

    variant = (
        db.query(ProductVariant).filter_by(product_tmpl_id=uuid.UUID(body["id"])).one()
    )
    assert variant.barcode == body["barcode"]
    assert variant.default_code == "SKU-1"
    assert float(variant.standard_price) == 7.5
    assert variant.volume == 2.0
    assert variant.weight == 0.5
    # And the template response proxies them back.
    assert body["default_code"] == "SKU-1"
    assert body["display_name"] == f"[SKU-1] {body['name']}"


def test_proxy_writes_only_when_single_variant(
    client, db, seeded_company, product_admin_headers
):
    a, _, _ = _uom_pair(db, seeded_company.id)
    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
    )
    tmpl_id = uuid.UUID(body["id"])

    put = client.put(
        f"/products/{body['id']}",
        json={"standard_price": "9.99", "default_code": "ONE"},
        headers=product_admin_headers,
    )
    assert put.status_code == 200, put.text
    variant = db.query(ProductVariant).filter_by(product_tmpl_id=tmpl_id).one()
    db.refresh(variant)
    assert float(variant.standard_price) == 9.99

    # Add a second variant directly — proxy writes must stop propagating.
    db.add(
        ProductVariant(
            company_id=seeded_company.id,
            product_tmpl_id=tmpl_id,
            combination_indices="zz",
        )
    )
    db.commit()

    put2 = client.put(
        f"/products/{body['id']}",
        json={"standard_price": "42.0"},
        headers=product_admin_headers,
    )
    assert put2.status_code == 200, put2.text
    db.refresh(variant)
    assert float(variant.standard_price) == 9.99  # unchanged
    # With >1 variant, template-level standard_price reads 0.0.
    got = client.get(f"/products/{body['id']}", headers=product_admin_headers).json()
    assert float(got["standard_price"]) == 0.0


def test_barcode_archived_fallback(client, db, seeded_company, product_admin_headers):
    a, _, _ = _uom_pair(db, seeded_company.id)
    barcode = f"BC{uuid.uuid4().hex[:8]}"
    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
        barcode=barcode,
    )
    variant = (
        db.query(ProductVariant).filter_by(product_tmpl_id=uuid.UUID(body["id"])).one()
    )
    variant.active = False
    db.commit()

    # 0 active + exactly 1 archived → the archived variant's barcode is read.
    got = client.get(f"/products/{body['id']}", headers=product_admin_headers).json()
    assert got["barcode"] == barcode


def test_uom_po_must_share_category_on_create(
    client, db, seeded_company, product_admin_headers
):
    a, _, c = _uom_pair(db, seeded_company.id)
    resp = client.post(
        "/products",
        json={
            "name": f"P {uuid.uuid4().hex[:6]}",
            "uom_id": str(a.id),
            "uom_po_id": str(c.id),
        },
        headers=product_admin_headers,
    )
    assert resp.status_code == 422
    assert resp.json()["message"]


def test_write_coerces_uom_po_on_mismatch(
    client, db, seeded_company, product_admin_headers
):
    a, b, c = _uom_pair(db, seeded_company.id)
    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
        uom_po_id=str(b.id),
    )

    put = client.put(
        f"/products/{body['id']}",
        json={"uom_po_id": str(c.id)},
        headers=product_admin_headers,
    )
    assert put.status_code == 200, put.text
    # Silently coerced back to uom_id (product_template.py:435-440).
    assert put.json()["uom_po_id"] == str(a.id)


def test_lst_price_alias(client, db, seeded_company, product_admin_headers):
    a, _, _ = _uom_pair(db, seeded_company.id)
    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
        lst_price="33.5",
    )
    assert float(body["list_price"]) == 33.5

    put = client.put(
        f"/products/{body['id']}",
        json={"lst_price": "44.25"},
        headers=product_admin_headers,
    )
    assert put.status_code == 200
    assert float(put.json()["list_price"]) == 44.25


def test_a_price_or_cost_below_zero_is_refused(
    client, db, seeded_company, product_admin_headers
):
    """Zero is allowed — a free sample is real — but nothing below it."""
    a, _, _ = _uom_pair(db, seeded_company.id)
    refused = (
        ("list_price", "Sales Price"),
        ("lst_price", "Sales Price"),
        ("standard_price", "Cost"),
    )
    for field, label in refused:
        resp = client.post(
            "/products",
            json={
                "name": f"P {uuid.uuid4().hex[:6]}",
                "uom_id": str(a.id),
                field: "-1",
            },
            headers=product_admin_headers,
        )
        assert resp.status_code == 422, resp.text
        assert f"{label} cannot be negative." in resp.text

    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
        list_price="0",
        standard_price="0",
    )
    for field, _ in refused:
        resp = client.put(
            f"/products/{body['id']}",
            json={field: "-0.01"},
            headers=product_admin_headers,
        )
        assert resp.status_code == 422, resp.text

    variant = (
        db.query(ProductVariant).filter_by(product_tmpl_id=uuid.UUID(body["id"])).one()
    )
    for field in ("lst_price", "standard_price"):
        resp = client.patch(
            f"/products/variants/{variant.id}",
            json={field: "-5"},
            headers=product_admin_headers,
        )
        assert resp.status_code == 422, resp.text


def test_no_attribute_lines_yields_one_empty_variant(
    client, db, seeded_company, product_admin_headers
):
    a, _, _ = _uom_pair(db, seeded_company.id)
    body = _post_template(
        client,
        product_admin_headers,
        name=f"P {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
    )
    variants = (
        db.query(ProductVariant).filter_by(product_tmpl_id=uuid.UUID(body["id"])).all()
    )
    assert len(variants) == 1
    assert variants[0].combination_indices == ""
    assert body["product_variant_count"] == 1


def test_copy_appends_copy_suffix(client, db, seeded_company, product_admin_headers):
    a, _, _ = _uom_pair(db, seeded_company.id)
    body = _post_template(
        client,
        product_admin_headers,
        name=f"Chair {uuid.uuid4().hex[:6]}",
        uom_id=str(a.id),
        barcode=f"BC{uuid.uuid4().hex[:8]}",
    )

    copy = client.post(f"/products/{body['id']}/copy", headers=product_admin_headers)
    assert copy.status_code == 201, copy.text
    copied = copy.json()
    assert copied["name"] == f"{body['name']} (copy)"
    assert copied["id"] != body["id"]
    # Barcode is copy=False (§4.3) — the copy must not steal/duplicate it.
    assert copied["barcode"] is None


def test_openapi_smoke_templates_root(client):
    paths = route_paths(client.app)
    assert "/products" in paths
    assert "/products/{template_id}" in paths
    assert "/products/{template_id}/copy" in paths
