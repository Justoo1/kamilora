"""PROD-212: typeahead name-search cascade (D-6a, product.py:526-570).

Cascade: exact default_code → exact barcode → code-ilike → name-ilike →
`[CODE]`-pattern extraction → supplier-code fallback (partner_id param).
Negative operators include no-code records; templates with no active
variants (dynamic) stay findable via a plain-name UNION.
"""

import uuid

from api.v1.products.models import ProductVariant, UoM, UoMCategory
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


def _post_template(client, db, headers, company_id, name=None):
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": name or f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json()


def _set_variant(db, template_id, **fields):
    v = db.query(ProductVariant).filter_by(product_tmpl_id=template_id).first()
    for k, val in fields.items():
        setattr(v, k, val)
    db.commit()
    return v


def _search(client, headers, q, **params):
    query = "&".join([f"q={q}"] + [f"{k}={v}" for k, v in params.items()])
    resp = client.get(f"/products/search?{query}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_exact_default_code_wins(client, db, seeded_company, product_admin_headers):
    token = f"XC{uuid.uuid4().hex[:6].upper()}"
    named = _post_template(
        client, db, product_admin_headers, seeded_company.id, name=f"Thing {token}"
    )
    coded = _post_template(client, db, product_admin_headers, seeded_company.id)
    _set_variant(db, coded["id"], default_code=token)

    rows = _search(client, product_admin_headers, token)
    # Exact code match SHORT-CIRCUITS the cascade — only the coded product.
    assert [r["product_tmpl_id"] for r in rows] == [coded["id"]]
    assert named["id"] not in [r["product_tmpl_id"] for r in rows]


def test_exact_barcode_match(client, db, seeded_company, product_admin_headers):
    barcode = f"BR{uuid.uuid4().hex[:8]}"
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _set_variant(db, template["id"], barcode=barcode)

    rows = _search(client, product_admin_headers, barcode)
    assert [r["product_tmpl_id"] for r in rows] == [template["id"]]
    assert rows[0]["barcode"] == barcode


def test_code_ilike_then_name_ilike_order(
    client, db, seeded_company, product_admin_headers
):
    token = f"zq{uuid.uuid4().hex[:6]}"
    by_name = _post_template(
        client, db, product_admin_headers, seeded_company.id, name=f"Widget {token}x"
    )
    by_code = _post_template(client, db, product_admin_headers, seeded_company.id)
    _set_variant(db, by_code["id"], default_code=f"AA-{token}-BB")

    rows = _search(client, product_admin_headers, token)
    ids = [r["product_tmpl_id"] for r in rows]
    assert set(ids) == {by_code["id"], by_name["id"]}
    # code-ilike hits rank before name-ilike hits.
    assert ids.index(by_code["id"]) < ids.index(by_name["id"])


def test_bracket_code_pattern_extraction(
    client, db, seeded_company, product_admin_headers
):
    code = f"BK{uuid.uuid4().hex[:6].upper()}"
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _set_variant(db, template["id"], default_code=code)

    rows = _search(client, product_admin_headers, f"[{code}] Fancy Label")
    assert [r["product_tmpl_id"] for r in rows] == [template["id"]]


def test_supplier_code_fallback_with_partner(
    client, db, seeded_company, product_admin_headers
):
    from api.v1.partners.models import Partner

    vendor = Partner(
        company_id=seeded_company.id,
        name=f"Vendor {uuid.uuid4().hex[:6]}",
        is_vendor=True,
    )
    db.add(vendor)
    db.commit()
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    supplier_code = f"VSKU{uuid.uuid4().hex[:6].upper()}"
    resp = client.post(
        "/products/suppliers",
        json={
            "partner_id": str(vendor.id),
            "product_tmpl_id": template["id"],
            "product_code": supplier_code,
        },
        headers=product_admin_headers,
    )
    assert resp.status_code == 201, resp.text

    # Without a vendor context too (2026-11-05): a receipt or a vendor's
    # catalogue carries their number, so any vendor's code finds the product.
    rows = _search(client, product_admin_headers, supplier_code)
    assert [r["product_tmpl_id"] for r in rows] == [template["id"]]

    rows = _search(client, product_admin_headers, supplier_code, partner_id=vendor.id)
    assert template["id"] in [r["product_tmpl_id"] for r in rows]


def test_negative_operator_includes_no_code_records(
    client, db, seeded_company, product_admin_headers
):
    token = f"neg{uuid.uuid4().hex[:6]}"
    no_code = _post_template(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        name=f"Plain {uuid.uuid4().hex[:6]}",
    )
    excluded = _post_template(
        client, db, product_admin_headers, seeded_company.id, name=f"Bad {token}"
    )

    # Call the service with an uncapped limit: a negative operator matches
    # nearly the whole (shared, ever-growing) tenant, so the endpoint's
    # le=100 window would make this pin depend on how much data other tests
    # committed first. The semantics under test are inclusion/exclusion,
    # not the window.
    from api.v1.products.services import search_products

    rows = search_products(
        db,
        seeded_company.id,
        q=token,
        operator="not ilike",
        limit=100_000,
    )
    ids = [str(r.product_tmpl_id) for r in rows]
    assert no_code["id"] in ids  # no-code record included
    assert excluded["id"] not in ids


def test_dynamic_template_findable_by_name(
    client, db, seeded_company, product_admin_headers
):
    # Dynamic attribute ⇒ zero upfront variants; the template must still be
    # findable via the plain-name UNION (D-6a).
    resp = client.post(
        "/products/attributes",
        json={"name": f"Attr {uuid.uuid4().hex[:6]}", "create_variant": "dynamic"},
        headers=product_admin_headers,
    )
    attr = resp.json()
    for v in ("1m", "2m"):
        client.post(
            f"/products/attributes/{attr['id']}/values",
            json={"name": v},
            headers=product_admin_headers,
        )
    attr = client.get(
        f"/products/attributes/{attr['id']}", headers=product_admin_headers
    ).json()
    token = f"dyn{uuid.uuid4().hex[:6]}"
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, name=f"Cable {token}"
    )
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
    assert (
        db.query(ProductVariant).filter_by(product_tmpl_id=template["id"]).count() == 0
    )

    rows = _search(client, product_admin_headers, token)
    match = [r for r in rows if r["product_tmpl_id"] == template["id"]]
    assert match, rows
    assert match[0]["variant_id"] is None  # template-only entry


def test_search_respects_tenant_and_include_archived(
    client, db, seeded_company, fresh_company, product_admin_headers
):
    from api.v1.products.models import ProductTemplate

    # Foreign-tenant product with a matching name is invisible.
    token = f"iso{uuid.uuid4().hex[:6]}"
    uom = _ensure_uom(db, fresh_company.id)
    foreign = ProductTemplate(
        company_id=fresh_company.id,
        name=f"Foreign {token}",
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(foreign)
    db.commit()
    assert _search(client, product_admin_headers, token) == []

    # Archived products hidden by default, visible with include_archived.
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, name=f"Old {token}"
    )
    resp = client.put(
        f"/products/{template['id']}",
        json={"active": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert _search(client, product_admin_headers, token) == []
    rows = _search(client, product_admin_headers, token, include_archived="true")
    assert template["id"] in [r["product_tmpl_id"] for r in rows]


def test_openapi_smoke_search_route(client):
    paths = route_paths(client.app)
    assert "/products/search" in paths


def test_search_result_carries_description_fields_for_line_prefill(
    client, db, seeded_company, product_admin_headers
):
    """Accounting's invoice/bill line product picker reads these straight off
    a search row to prefill a line's description — no second fetch."""
    from api.v1.products.models import ProductTemplate

    token = f"desc{uuid.uuid4().hex[:6]}"
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, name=f"Thing {token}"
    )
    tmpl = db.query(ProductTemplate).filter_by(id=template["id"]).first()
    tmpl.description = "Generic description"
    tmpl.description_sale = "Sale description"
    tmpl.description_purchase = "Purchase description"
    db.commit()

    rows = _search(client, product_admin_headers, token)
    assert len(rows) == 1
    assert rows[0]["description"] == "Generic description"
    assert rows[0]["description_sale"] == "Sale description"
    assert rows[0]["description_purchase"] == "Purchase description"
