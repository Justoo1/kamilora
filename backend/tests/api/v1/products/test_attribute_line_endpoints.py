"""PROD-206b: declarative attribute-line + exclusion mutation endpoints
(D-6b — replaces Odoo x2many command lists; §4.6, §4.7, §4.8, §5.1).

`PUT /products/{id}/attribute-lines` takes the full desired set of
`{attribute_id, value_ids}` lines, diffs against current state
(create/reactivate/archive/unlink), runs `regenerate_variants()` in the same
transaction, and returns the refreshed template with its variants. Exclusion
writes are PTAV-scoped (the ticket's allowed alternative to line-scoped
routes — the exclusion owner IS a PTAV, §4.8) and trigger regeneration
(product_attribute.py:470-473). Guards use the merged `products` app
for line edits AND the exclusion editor (206b resolution).
"""

import datetime
import uuid

from api.v1.products.models import (
    ProductTemplateAttributeLine,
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


def _post_template(client, db, headers, company_id):
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json()


def _put_lines(client, headers, template_id, lines, expect=200):
    resp = client.put(
        f"/products/{template_id}/attribute-lines",
        json={"lines": lines},
        headers=headers,
    )
    assert resp.status_code == expect, resp.text
    return resp.json()


def _line_payload(attr, value_names=None):
    values = attr["values"]
    if value_names is not None:
        values = [v for v in values if v["name"] in value_names]
    return {"attribute_id": attr["id"], "value_ids": [v["id"] for v in values]}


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


def _db_lines(db, template_id):
    return (
        db.query(ProductTemplateAttributeLine)
        .filter_by(product_tmpl_id=template_id)
        .all()
    )


def _db_variants(db, template_id):
    return db.query(ProductVariant).filter_by(product_tmpl_id=template_id).all()


# ── PUT /products/{id}/attribute-lines ────────────────────────────────────────


def test_put_attribute_lines_creates_lines_and_variants(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    attr_b = _post_attribute(client, product_admin_headers, values=("S", "M"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)

    body = _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [_line_payload(attr_a), _line_payload(attr_b)],
    )

    # Refreshed template WITH its variants.
    assert body["id"] == template["id"]
    assert len(body["variants"]) == 4
    assert body["product_variant_count"] == 4
    assert body["has_configurable_attributes"] is True


def test_put_attribute_lines_removed_line_regenerates(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    attr_b = _post_attribute(client, product_admin_headers, values=("S", "M"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [_line_payload(attr_a), _line_payload(attr_b)],
    )

    body = _put_lines(
        client, product_admin_headers, template["id"], [_line_payload(attr_a)]
    )

    assert len(body["variants"]) == 2
    # Unreferenced variants/line were deletable → hard-deleted.
    assert len(_db_variants(db, template["id"])) == 2
    assert len(_db_lines(db, template["id"])) == 1


def test_put_attribute_lines_value_shrink_updates_line(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], [_line_payload(attr_a)])

    body = _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [_line_payload(attr_a, value_names=("Red",))],
    )

    assert len(body["variants"]) == 1
    assert body["has_configurable_attributes"] is False


def test_put_attribute_lines_empty_values_422(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers)
    template = _post_template(client, db, product_admin_headers, seeded_company.id)

    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [{"attribute_id": attr_a["id"], "value_ids": []}],
        expect=422,
    )


def test_put_attribute_lines_foreign_value_422(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers)
    attr_b = _post_attribute(client, product_admin_headers)
    template = _post_template(client, db, product_admin_headers, seeded_company.id)

    # A value of B on A's line — §4.6 "do not match" (product_attribute.py:
    # 185-199).
    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [
            {
                "attribute_id": attr_a["id"],
                "value_ids": [attr_b["values"][0]["id"]],
            }
        ],
        expect=422,
    )


def test_put_attribute_lines_is_open_to_an_inventory_user(
    client, db, seeded_company, product_user_headers, product_admin_headers
):
    """Attributes are cataloguing, not warehouse configuration (NAP-218).

    This used to assert 403 against a read-only Product User. That tier is
    gone, and the lowest one now holds `update` because it is operational.
    `test_attribute_lines_are_still_guarded` below is what keeps the guard
    itself covered.
    """
    attr_a = _post_attribute(client, product_admin_headers)
    template = _post_template(client, db, product_admin_headers, seeded_company.id)

    resp = client.put(
        f"/products/{template['id']}/attribute-lines",
        json={"lines": [_line_payload(attr_a)]},
        headers=product_user_headers,
    )
    assert resp.status_code == 200, resp.text


def test_attribute_lines_are_still_guarded(
    client, db, seeded_company, product_admin_headers
):
    """Open to an inventory tier is not open to everyone.

    A user holding an unrelated app's rights is refused — the control for the
    test above, which would otherwise read as "this endpoint stopped checking".
    """
    from tests.api.v1.products.conftest import _login, _make_role_user

    attr_a = _post_attribute(client, product_admin_headers)
    template = _post_template(client, db, product_admin_headers, seeded_company.id)

    creds = _make_role_user(
        client, db, seeded_company, groups=[("partners", "Contact Admin")]
    )
    headers = _login(client, creds)

    resp = client.put(
        f"/products/{template['id']}/attribute-lines",
        json={"lines": [_line_payload(attr_a)]},
        headers=headers,
    )
    assert resp.status_code == 403, resp.text


# ── Identity-preservation reactivation (§4.6, product_attribute.py:201-235) ───


def test_config_flip_flop_preserves_line_ptav_and_variant_identity(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], [_line_payload(attr_a)])

    line_before = _db_lines(db, template["id"])[0]
    line_id = line_before.id
    ptavs_before = {
        p.product_attribute_value_id: p.id
        for p in db.query(ProductTemplateAttributeValue).filter_by(
            attribute_line_id=line_id
        )
    }
    variants_before = _db_variants(db, template["id"])
    referenced = variants_before[0]
    referenced_id = referenced.id
    referenced_key = referenced.combination_indices
    _reference_with_sale_line(db, referenced.id, seeded_company.id)

    # Remove the line: referenced variant archives, so the line archives too
    # (clearing value_ids) instead of being deleted.
    _put_lines(client, product_admin_headers, template["id"], [])
    db.expire_all()
    line = db.get(ProductTemplateAttributeLine, line_id)
    assert line is not None
    assert line.active is False
    assert line.values == []  # archiving clears value_ids (§4.6)
    assert db.get(ProductVariant, referenced_id).active is False

    # Re-add the same attribute+values: the SAME line row reactivates, its
    # archived PTAV reactivates, and the archived variant row comes back.
    _put_lines(client, product_admin_headers, template["id"], [_line_payload(attr_a)])
    db.expire_all()

    lines = _db_lines(db, template["id"])
    assert len(lines) == 1
    assert lines[0].id == line_id
    assert lines[0].active is True

    referenced_variant = db.get(ProductVariant, referenced_id)
    assert referenced_variant is not None
    assert referenced_variant.active is True
    assert referenced_variant.combination_indices == referenced_key

    # The PTAV that survived archived (it was referenced by the archived
    # variant) is the exact same row again.
    ptavs_after = {
        p.product_attribute_value_id: p.id
        for p in db.query(ProductTemplateAttributeValue).filter_by(
            attribute_line_id=line_id
        )
    }
    referenced_pav_ids = set(referenced_key.split(","))
    for pav_id, ptav_id in ptavs_after.items():
        if str(ptavs_before[pav_id]) in referenced_pav_ids:
            assert ptav_id == ptavs_before[pav_id]


def test_attribute_line_reactivation(client, db, seeded_company, product_admin_headers):
    # §4.6 (product_attribute.py:201-235): CREATING a line for a (template,
    # attribute) that has an archived line REACTIVATES that exact row instead
    # of inserting a new one — via the plain POST path too.
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], [_line_payload(attr_a)])

    variants = _db_variants(db, template["id"])
    _reference_with_sale_line(db, variants[0].id, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], [])
    db.expire_all()
    line = _db_lines(db, template["id"])[0]
    line_id = line.id
    assert line.active is False

    resp = client.post(
        f"/products/{template['id']}/attribute-lines",
        json=_line_payload(attr_a),
        headers=product_admin_headers,
    )
    assert resp.status_code == 204, resp.text
    db.expire_all()

    lines = _db_lines(db, template["id"])
    assert len(lines) == 1
    assert lines[0].id == line_id
    assert lines[0].active is True


# ── Exclusions (§4.8) ─────────────────────────────────────────────────────────


def _template_ptavs(db, template_id):
    return (
        db.query(ProductTemplateAttributeValue)
        .filter_by(product_tmpl_id=template_id)
        .all()
    )


def test_exclusion_write_triggers_regeneration_and_delete_restores(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    attr_b = _post_attribute(client, product_admin_headers, values=("S", "M"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [_line_payload(attr_a), _line_payload(attr_b)],
    )
    assert len(_db_variants(db, template["id"])) == 4

    ptavs = _template_ptavs(db, template["id"])
    red = next(p for p in ptavs if p.product_attribute_value.name == "Red")
    small = next(p for p in ptavs if p.product_attribute_value.name == "S")

    # Red excludes S → the (Red, S) variant disappears.
    resp = client.post(
        f"/products/{template['id']}/attribute-values/{red.id}/exclusions",
        json={"value_ids": [str(small.id)]},
        headers=product_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    exclusion_id = resp.json()["id"]
    db.expire_all()
    assert len([v for v in _db_variants(db, template["id"]) if v.active]) == 3

    # Removing the exclusion restores the pruned combination.
    resp = client.delete(
        f"/products/{template['id']}/attribute-values/{red.id}"
        f"/exclusions/{exclusion_id}",
        headers=product_admin_headers,
    )
    assert resp.status_code == 204, resp.text
    db.expire_all()
    assert len([v for v in _db_variants(db, template["id"]) if v.active]) == 4


def test_last_variant_exclusion_rolls_back_whole_mutation(
    client, db, seeded_company, product_admin_headers
):
    attr_a = _post_attribute(client, product_admin_headers, values=("Red",))
    attr_b = _post_attribute(client, product_admin_headers, values=("S",))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [_line_payload(attr_a), _line_payload(attr_b)],
    )
    assert len(_db_variants(db, template["id"])) == 1

    ptavs = _template_ptavs(db, template["id"])
    red = next(p for p in ptavs if p.product_attribute_value.name == "Red")
    small = next(p for p in ptavs if p.product_attribute_value.name == "S")

    # Excluding the only combination would leave a variantless non-dynamic
    # template → 422, and the exclusion write itself rolls back.
    resp = client.post(
        f"/products/{template['id']}/attribute-values/{red.id}/exclusions",
        json={"value_ids": [str(small.id)]},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "no possible variant" in resp.json()["message"]

    db.expire_all()
    variants = _db_variants(db, template["id"])
    assert len(variants) == 1
    assert variants[0].active is True
    red_after = db.get(ProductTemplateAttributeValue, red.id)
    assert red_after.exclude_for == []  # nothing persisted


def test_exclusions_are_open_to_an_inventory_user(
    client, db, seeded_company, product_admin_headers, product_user_headers
):
    """Same reasoning as the attribute lines above (NAP-218)."""
    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(client, product_admin_headers, template["id"], [_line_payload(attr_a)])
    ptav = _template_ptavs(db, template["id"])[0]

    resp = client.post(
        f"/products/{template['id']}/attribute-values/{ptav.id}/exclusions",
        json={"value_ids": []},
        headers=product_user_headers,
    )
    assert resp.status_code == 201, resp.text


# ── OpenAPI smoke ─────────────────────────────────────────────────────────────


def test_openapi_smoke_line_and_exclusion_routes(client):
    paths = route_paths(client.app)
    assert "/products/{template_id}/attribute-lines" in paths
    assert "put" in paths["/products/{template_id}/attribute-lines"]
    assert "/products/{template_id}/attribute-values/{ptav_id}/exclusions" in paths
    assert (
        "/products/{template_id}/attribute-values/{ptav_id}"
        "/exclusions/{exclusion_id}" in paths
    )
