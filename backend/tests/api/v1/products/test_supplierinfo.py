"""PROD-211: `product.supplierinfo` port (§4.11, D-16 name→partner_id).

Ordering is the Odoo model order `sequence, min_qty DESC, price, id`; if
both template and variant are set the variant must belong to the template
(product.py:796-800 → 422); with a `partner_id` read param, matching
supplierinfo product_code/product_name override the variant's displayed
code/name — variant-specific entries preferred over template-level
(product.py:457-523, D-7).
"""

import uuid
from decimal import Decimal

from api.v1.products.models import ProductSupplier, ProductVariant, UoM, UoMCategory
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


def _partner(db, company_id, name=None, parent_id=None, is_active=True):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=company_id,
        name=name or f"Vendor {uuid.uuid4().hex[:6]}",
        parent_id=parent_id,
        is_active=is_active,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _post_template(client, db, headers, company_id):
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json()


def _post_attribute(client, headers, *, values=("Red", "Blue")):
    resp = client.post(
        "/products/attributes",
        json={"name": f"Attr {uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    attr = resp.json()
    for v in values:
        client.post(
            f"/products/attributes/{attr['id']}/values",
            json={"name": v},
            headers=headers,
        )
    return client.get(f"/products/attributes/{attr['id']}", headers=headers).json()


def _post_supplier(client, headers, template_id, partner_id, expect=201, **fields):
    resp = client.post(
        "/products/suppliers",
        json={
            "partner_id": str(partner_id),
            "product_tmpl_id": str(template_id),
            **{k: v for k, v in fields.items()},
        },
        headers=headers,
    )
    assert resp.status_code == expect, resp.text
    return resp.json()


def test_supplier_crud_round_trip(client, db, seeded_company, product_admin_headers):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    vendor = _partner(db, seeded_company.id)

    created = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        price="25.5",
        min_qty="10",
        product_code="V-SKU-1",
    )
    assert created["partner_id"] == str(vendor.id)
    # product_uom mirrors the template's uom_po_id (§4.11).
    assert created["product_uom"] == template["uom_po_id"]

    got = client.get(
        f"/products/suppliers/{created['id']}", headers=product_admin_headers
    )
    assert got.status_code == 200
    assert Decimal(got.json()["price"]) == Decimal("25.5")

    updated = client.put(
        f"/products/suppliers/{created['id']}",
        json={"delay": 5},
        headers=product_admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["delay"] == 5

    resp = client.delete(
        f"/products/suppliers/{created['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 204
    assert (
        client.get(
            f"/products/suppliers/{created['id']}", headers=product_admin_headers
        ).status_code
        == 404
    )


def test_a_vendor_price_below_zero_is_refused(
    client, db, seeded_company, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    vendor = _partner(db, seeded_company.id)

    refused = _post_supplier(
        client, product_admin_headers, template["id"], vendor.id, expect=422, price="-2"
    )
    assert "Vendor price cannot be negative." in refused["message"]

    created = _post_supplier(
        client, product_admin_headers, template["id"], vendor.id, price="0"
    )
    resp = client.put(
        f"/products/suppliers/{created['id']}",
        json={"price": "-2"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_both_set_variant_must_belong_to_template(
    client, db, seeded_company, product_admin_headers
):
    template_a = _post_template(client, db, product_admin_headers, seeded_company.id)
    template_b = _post_template(client, db, product_admin_headers, seeded_company.id)
    vendor = _partner(db, seeded_company.id)
    foreign_variant = (
        db.query(ProductVariant).filter_by(product_tmpl_id=template_b["id"]).first()
    )

    _post_supplier(
        client,
        product_admin_headers,
        template_a["id"],
        vendor.id,
        product_id=str(foreign_variant.id),
        expect=422,
    )


def test_order_is_sequence_minqty_price_id(
    client, db, seeded_company, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    vendor = _partner(db, seeded_company.id)

    low_seq = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        sequence=1,
        min_qty="1",
        price="50",
    )
    high_qty = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        sequence=5,
        min_qty="100",
        price="10",
    )
    low_qty = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        sequence=5,
        min_qty="1",
        price="10",
    )

    body = client.get(
        f"/products/suppliers?product_tmpl_id={template['id']}",
        headers=product_admin_headers,
    ).json()
    ids = [row["id"] for row in body["items"]]
    # sequence ASC first; within sequence 5, min_qty DESC.
    assert ids == [low_seq["id"], high_qty["id"], low_qty["id"]]


def test_display_name_override_with_partner_context(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    client.put(
        f"/products/{template['id']}/attribute-lines",
        json={
            "lines": [
                {
                    "attribute_id": attr["id"],
                    "value_ids": [v["id"] for v in attr["values"]],
                }
            ]
        },
        headers=product_admin_headers,
    )
    vendor = _partner(db, seeded_company.id)
    variants = db.query(ProductVariant).filter_by(product_tmpl_id=template["id"]).all()
    target = variants[0]

    # Template-level alias + variant-specific alias for the target variant.
    _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        product_name="Generic Alias",
        product_code="GEN-1",
    )
    _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        product_id=str(target.id),
        product_name="Specific Alias",
        product_code="SPEC-1",
    )

    with_partner = client.get(
        f"/products/variants/{target.id}?partner_id={vendor.id}",
        headers=product_admin_headers,
    ).json()
    # Variant-specific entry wins over template-level.
    assert with_partner["default_code"] == "SPEC-1"
    assert with_partner["display_name"].startswith("Specific Alias")

    sibling = next(v for v in variants if v.id != target.id)
    sibling_body = client.get(
        f"/products/variants/{sibling.id}?partner_id={vendor.id}",
        headers=product_admin_headers,
    ).json()
    assert sibling_body["default_code"] == "GEN-1"  # template-level fallback
    assert sibling_body["display_name"].startswith("Generic Alias")

    without_partner = client.get(
        f"/products/variants/{target.id}", headers=product_admin_headers
    ).json()
    assert without_partner["default_code"] != "SPEC-1"


def test_cross_tenant_supplier_404(client, db, fresh_company, product_admin_headers):
    from api.v1.products.models import ProductTemplate

    uom = _ensure_uom(db, fresh_company.id)
    tmpl = ProductTemplate(
        company_id=fresh_company.id, name="Foreign", uom_id=uom.id, uom_po_id=uom.id
    )
    db.add(tmpl)
    db.flush()
    vendor = _partner(db, fresh_company.id)
    foreign = ProductSupplier(
        company_id=fresh_company.id,
        partner_id=vendor.id,
        product_tmpl_id=tmpl.id,
        currency="USD",
    )
    db.add(foreign)
    db.commit()

    resp = client.get(
        f"/products/suppliers/{foreign.id}", headers=product_admin_headers
    )
    assert resp.status_code == 404


def test_openapi_smoke_supplier_routes(client):
    paths = route_paths(client.app)
    assert "/products/suppliers" in paths
    assert "/products/suppliers/{supplier_id}" in paths
    assert "/products/{template_id}/seller" in paths
