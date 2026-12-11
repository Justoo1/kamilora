"""PROD-209a/b: variant endpoints — delete-or-archive (D-5), on-demand
create, copy-copies-template, identity readonly (D-1), concurrency stamp
(D-19), cost masking (D-13), cross-tenant 404.

Variant-specific delete rules (§4.3, product.py:353-374): deleting the LAST
variant of a non-dynamic template deletes the template; dynamic templates
survive with 0 variants. Copying a variant is disabled — it copies the whole
TEMPLATE and returns the copy's first variant (product.py:419-432).
"""

import datetime
import uuid

from api.v1.products.models import (
    ProductTemplate,
    ProductTemplateAttributeValue,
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


def _post_attribute(client, headers, *, values=("Red", "Blue"), **fields):
    resp = client.post(
        "/products/attributes",
        json={"name": f"Attr {uuid.uuid4().hex[:6]}", **fields},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    attr = resp.json()
    for v in values:
        vr = client.post(
            f"/products/attributes/{attr['id']}/values",
            json={"name": v},
            headers=headers,
        )
        assert vr.status_code == 201, vr.text
    return client.get(f"/products/attributes/{attr['id']}", headers=headers).json()


def _post_template(client, db, headers, company_id, **extra):
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id), **extra},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json()


def _put_lines(client, headers, template_id, attr):
    resp = client.put(
        f"/products/{template_id}/attribute-lines",
        json={
            "lines": [
                {
                    "attribute_id": attr["id"],
                    "value_ids": [v["id"] for v in attr["values"]],
                }
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _reference_with_sale_line(db, variant_id, company_id):
    from api.v1.partners.models import Partner
    from api.v1.sales.models import SaleOrder, SaleOrderLine

    partner = Partner(company_id=company_id, name=f"Buyer {uuid.uuid4().hex[:6]}")
    db.add(partner)
    db.flush()
    order = SaleOrder(
        company_id=company_id,
        partner_id=partner.id,
        date_order=datetime.date(2026, 7, 16),
    )
    db.add(order)
    db.flush()
    db.add(
        SaleOrderLine(company_id=company_id, order_id=order.id, product_id=variant_id)
    )
    db.commit()


def _db_variants(db, template_id):
    return db.query(ProductVariant).filter_by(product_tmpl_id=template_id).all()


# ── List / GET ────────────────────────────────────────────────────────────────


def test_variant_list_paginated_with_include_archived(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    variants = _db_variants(db, template["id"])
    variants[0].active = False
    db.commit()

    body = client.get(
        f"/products/{template['id']}/variants", headers=product_admin_headers
    ).json()
    assert body["total"] == 1  # Page shape, active only by default

    body = client.get(
        f"/products/{template['id']}/variants?include_archived=true",
        headers=product_admin_headers,
    ).json()
    assert body["total"] == 2
    # D-1: each variant embeds the template block.
    assert body["items"][0]["template"]["id"] == template["id"]


def test_cross_tenant_variant_404(client, db, fresh_company, product_admin_headers):
    # A variant of ANOTHER tenant is invisible.
    uom = _ensure_uom(db, fresh_company.id)
    tmpl = ProductTemplate(
        company_id=fresh_company.id,
        name="Foreign",
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(tmpl)
    db.flush()
    v = ProductVariant(
        company_id=fresh_company.id, product_tmpl_id=tmpl.id, combination_indices=""
    )
    db.add(v)
    db.commit()

    resp = client.get(f"/products/variants/{v.id}", headers=product_admin_headers)
    assert resp.status_code == 404


def test_variant_cost_masked_without_read_cost(
    client, db, seeded_company, product_admin_headers, cost_blind_headers
):
    # `cost_blind_headers`, not a tier: no standard role lacks read_cost since
    # NAP-217. The mask itself still works and is still reachable.
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = _db_variants(db, template["id"])[0]

    admin_view = client.get(
        f"/products/variants/{variant.id}", headers=product_admin_headers
    ).json()
    assert admin_view["standard_price"] is not None

    user_view = client.get(
        f"/products/variants/{variant.id}", headers=cost_blind_headers
    ).json()
    assert user_view["standard_price"] is None  # D-13 masked


# ── PUT (true variant fields only, D-1) ───────────────────────────────────────


def test_variant_update_rejects_identity_fields(
    client, db, seeded_company, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = _db_variants(db, template["id"])[0]

    resp = client.put(
        f"/products/variants/{variant.id}",
        json={
            "default_code": "SKU-1",
            "name": "hijacked",
            "product_tmpl_id": str(uuid.uuid4()),
        },
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()
    v = db.get(ProductVariant, variant.id)
    assert v.default_code == "SKU-1"
    assert v.product_tmpl_id == uuid.UUID(template["id"])  # identity untouched
    assert db.get(ProductTemplate, v.product_tmpl_id).name == template["name"]


def test_variant_cost_write_requires_update_cost(
    client, db, seeded_company, cost_blind_headers, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = _db_variants(db, template["id"])[0]

    resp = client.put(
        f"/products/variants/{variant.id}",
        json={"standard_price": "12.5"},
        headers=cost_blind_headers,
    )
    assert resp.status_code == 403, resp.text


def test_variant_concurrency_stamp(client, db, seeded_company, product_admin_headers):
    # D-19: effective stamp = max(variant.updated_at, template.updated_at);
    # a template write bumps the variant's stamp.
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = _db_variants(db, template["id"])[0]

    before = client.get(
        f"/products/variants/{variant.id}", headers=product_admin_headers
    ).json()

    resp = client.put(
        f"/products/{template['id']}",
        json={"name": f"Renamed {uuid.uuid4().hex[:6]}"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    after = client.get(
        f"/products/variants/{variant.id}", headers=product_admin_headers
    ).json()
    assert after["updated_at"] >= before["updated_at"]
    db.expire_all()
    v = db.get(ProductVariant, variant.id)
    t = db.get(ProductTemplate, v.product_tmpl_id)
    expected = max(x for x in (v.updated_at, t.updated_at) if x is not None)
    got = datetime.datetime.fromisoformat(after["updated_at"].replace("Z", "+00:00"))
    assert got == expected


# ── DELETE (D-5) ──────────────────────────────────────────────────────────────


def test_delete_unreferenced_variant_hard_deletes(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    v1, _v2 = _db_variants(db, template["id"])

    resp = client.delete(f"/products/variants/{v1.id}", headers=product_admin_headers)
    assert resp.status_code == 204, resp.text
    db.expunge_all()  # drop stale identity-map entries for the deleted row
    assert db.get(ProductVariant, v1.id) is None
    assert db.get(ProductTemplate, uuid.UUID(template["id"])) is not None


def test_delete_referenced_variant_archives(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    v1, _v2 = _db_variants(db, template["id"])
    _reference_with_sale_line(db, v1.id, seeded_company.id)

    resp = client.delete(f"/products/variants/{v1.id}", headers=product_admin_headers)
    assert resp.status_code == 204, resp.text
    db.expire_all()
    survivor = db.get(ProductVariant, v1.id)
    assert survivor is not None
    assert survivor.active is False


def test_delete_last_variant_of_non_dynamic_deletes_template(
    client, db, seeded_company, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = _db_variants(db, template["id"])[0]

    resp = client.delete(
        f"/products/variants/{variant.id}", headers=product_admin_headers
    )
    assert resp.status_code == 204, resp.text
    db.expunge_all()  # drop stale identity-map entries for the deleted rows
    assert db.get(ProductVariant, variant.id) is None
    assert db.get(ProductTemplate, uuid.UUID(template["id"])) is None


def test_dynamic_template_survives_zero_variants(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(
        client,
        product_admin_headers,
        values=("1m", "2m"),
        create_variant="dynamic",
    )
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    ptav = (
        db.query(ProductTemplateAttributeValue)
        .filter_by(product_tmpl_id=template["id"])
        .first()
    )
    created = client.post(
        f"/products/{template['id']}/create-variant",
        json={"ptav_ids": [str(ptav.id)]},
        headers=product_admin_headers,
    )
    assert created.status_code == 201, created.text
    variant_id = created.json()["id"]

    resp = client.delete(
        f"/products/variants/{variant_id}", headers=product_admin_headers
    )
    assert resp.status_code == 204, resp.text
    db.expire_all()
    assert _db_variants(db, template["id"]) == []
    assert db.get(ProductTemplate, uuid.UUID(template["id"])) is not None


# ── Copy (product.py:419-432) ─────────────────────────────────────────────────


def test_variant_copy_copies_template_and_returns_first_variant(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    variant = _db_variants(db, template["id"])[0]

    resp = client.post(
        f"/products/variants/{variant.id}/copy", headers=product_admin_headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["product_tmpl_id"] != template["id"]  # whole template copied
    copy_tmpl = db.get(ProductTemplate, uuid.UUID(body["product_tmpl_id"]))
    assert copy_tmpl.name == f"{template['name']} (copy)"
    assert len(_db_variants(db, copy_tmpl.id)) == 2  # variants regenerated


# ── On-demand create endpoint (§5.1, dynamic only) ────────────────────────────


def test_on_demand_create_reactivates_archived_when_possible(
    client, db, seeded_company, product_admin_headers
):
    # Non-dynamic template: archived variant for the combination is returned
    # as-is (the engine never duplicates), no new row.
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    v1, _v2 = _db_variants(db, template["id"])
    key = v1.combination_indices
    v1.active = False
    db.commit()

    resp = client.post(
        f"/products/{template['id']}/create-variant",
        json={"ptav_ids": key.split(",")},
        headers=product_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["id"] == str(v1.id)
    assert len(_db_variants(db, template["id"])) == 2  # nothing new


def test_on_demand_create_only_for_dynamic_and_possible(
    client, db, seeded_company, product_admin_headers
):
    # Non-dynamic + no matching variant ⇒ 422; dynamic + impossible ⇒ 422.
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], attr)
    v1, _v2 = _db_variants(db, template["id"])
    missing_key = v1.combination_indices
    resp = client.delete(f"/products/variants/{v1.id}", headers=product_admin_headers)
    assert resp.status_code == 204

    resp = client.post(
        f"/products/{template['id']}/create-variant",
        json={"ptav_ids": missing_key.split(",")},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text


# ── OpenAPI smoke ─────────────────────────────────────────────────────────────


def test_openapi_smoke_variant_routes(client):
    paths = route_paths(client.app)
    assert "put" in paths["/products/variants/{variant_id}"]
    assert "delete" in paths["/products/variants/{variant_id}"]
    assert "/products/variants/{variant_id}/copy" in paths
    assert "/products/{template_id}/create-variant" in paths
