"""PROD-203a: attribute/value models (§4.4, §4.5).

Model-level pins for the reshape: `create_variant` mode (the variant-engine
driver, §5.1), value `is_custom`/`html_color`, and the SQL unique constraint
"You cannot create two values with the same name for the same attribute."
(product_attribute.py:107-109). CRUD guards land in PROD-203b, API pins in
PROD-203c.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeValue,
)
from tests.helpers.routes import route_paths


def _mk_attr(db, company_id, **kw):
    attr = ProductAttribute(
        company_id=company_id, name=f"Attr {uuid.uuid4().hex[:6]}", **kw
    )
    db.add(attr)
    db.commit()
    db.refresh(attr)
    return attr


def test_create_variant_defaults_always(db, fresh_company):
    attr = _mk_attr(db, fresh_company.id)
    assert attr.create_variant == CreateVariantMode.always
    assert attr.sequence == 0


def test_create_variant_accepts_all_three_modes(db, fresh_company):
    for mode in (
        CreateVariantMode.always,
        CreateVariantMode.dynamic,
        CreateVariantMode.no_variant,
    ):
        attr = _mk_attr(db, fresh_company.id, create_variant=mode)
        assert attr.create_variant == mode


def test_value_name_unique_per_attribute(db, fresh_company):
    attr = _mk_attr(db, fresh_company.id)
    db.add(
        ProductAttributeValue(
            company_id=fresh_company.id, attribute_id=attr.id, name="Red"
        )
    )
    db.commit()

    db.add(
        ProductAttributeValue(
            company_id=fresh_company.id, attribute_id=attr.id, name="Red"
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Same name under a DIFFERENT attribute is fine.
    other = _mk_attr(db, fresh_company.id)
    db.add(
        ProductAttributeValue(
            company_id=fresh_company.id, attribute_id=other.id, name="Red"
        )
    )
    db.commit()


def test_value_html_color_and_is_custom_round_trip(db, fresh_company):
    attr = _mk_attr(db, fresh_company.id)
    val = ProductAttributeValue(
        company_id=fresh_company.id,
        attribute_id=attr.id,
        name="Custom Red",
        html_color="#ff0000",
        is_custom=True,
    )
    db.add(val)
    db.commit()
    db.refresh(val)

    assert val.html_color == "#ff0000"
    assert val.is_custom is True


def test_value_is_custom_defaults_false(db, fresh_company):
    attr = _mk_attr(db, fresh_company.id)
    val = ProductAttributeValue(
        company_id=fresh_company.id, attribute_id=attr.id, name="Plain"
    )
    db.add(val)
    db.commit()
    db.refresh(val)

    assert val.is_custom is False
    assert val.html_color is None


# ── PROD-203b/c: CRUD + immutability & delete guards (§4.4, §4.5) ────────────
#
# NOTE (deferred pins): usage must count ARCHIVED attribute lines too
# (product_attribute.py:38-46, active_test=False). PTAL gains its `active`
# column in PROD-205a — the archived-line variants of these pins
# (test_create_variant_immutable_via_archived_line,
# test_is_used_on_products_counts_archived_lines) are owned by PROD-206c once
# lines can actually be archived. `_attribute_template_ids` already queries
# without an active filter, so the behavior is in place ahead of the pin.


def _ensure_uom(db, company_id):
    from api.v1.products.models import UoM, UoMCategory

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
    got = client.get(f"/products/attributes/{attr['id']}", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()


def _use_attribute_on_template(client, db, headers, company_id, attr):
    """Create a template and put the attribute on it via an attribute line."""
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    template = tr.json()
    lr = client.post(
        f"/products/{template['id']}/attribute-lines",
        json={
            "attribute_id": attr["id"],
            "value_ids": [v["id"] for v in attr["values"]],
        },
        headers=headers,
    )
    assert lr.status_code in (200, 204), lr.text
    return template


def test_attribute_get_by_id_and_usage_fields(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers)
    assert attr["is_used_on_products"] is False
    assert attr["product_tmpl_ids"] == []

    template = _use_attribute_on_template(
        client, db, product_admin_headers, seeded_company.id, attr
    )

    got = client.get(
        f"/products/attributes/{attr['id']}", headers=product_admin_headers
    ).json()
    assert got["is_used_on_products"] is True
    assert got["product_tmpl_ids"] == [template["id"]]


def test_create_variant_immutable_once_used(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers)

    # Unused: switching the mode is allowed.
    ok = client.put(
        f"/products/attributes/{attr['id']}",
        json={"create_variant": "dynamic"},
        headers=product_admin_headers,
    )
    assert ok.status_code == 200, ok.text

    _use_attribute_on_template(
        client, db, product_admin_headers, seeded_company.id, attr
    )

    blocked = client.put(
        f"/products/attributes/{attr['id']}",
        json={"create_variant": "no_variant"},
        headers=product_admin_headers,
    )
    assert blocked.status_code == 422
    assert "variants creation mode" in blocked.json()["message"].lower()

    # Writing the SAME mode back is a no-op Odoo allows (vals unchanged).
    same = client.put(
        f"/products/attributes/{attr['id']}",
        json={"create_variant": "dynamic"},
        headers=product_admin_headers,
    )
    assert same.status_code == 200, same.text


def test_attribute_used_cannot_be_deleted(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers)
    _use_attribute_on_template(
        client, db, product_admin_headers, seeded_company.id, attr
    )

    blocked = client.delete(
        f"/products/attributes/{attr['id']}", headers=product_admin_headers
    )
    assert blocked.status_code in (409, 422)

    unused = _post_attribute(client, product_admin_headers)
    gone = client.delete(
        f"/products/attributes/{unused['id']}", headers=product_admin_headers
    )
    assert gone.status_code == 204
    assert (
        client.get(
            f"/products/attributes/{unused['id']}", headers=product_admin_headers
        ).status_code
        == 404
    )


def test_value_attribute_id_immutable_once_used(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers)
    other = _post_attribute(client, product_admin_headers, values=())
    value_id = attr["values"][0]["id"]

    # Unused: renaming and even re-homing the value is allowed.
    ok = client.put(
        f"/products/attributes/{attr['id']}/values/{value_id}",
        json={"name": "Crimson"},
        headers=product_admin_headers,
    )
    assert ok.status_code == 200, ok.text

    _use_attribute_on_template(
        client, db, product_admin_headers, seeded_company.id, attr
    )

    blocked = client.put(
        f"/products/attributes/{attr['id']}/values/{value_id}",
        json={"attribute_id": other["id"]},
        headers=product_admin_headers,
    )
    assert blocked.status_code == 422


def test_value_used_cannot_be_deleted(
    client, db, seeded_company, product_admin_headers
):
    attr = _post_attribute(client, product_admin_headers)
    value_id = attr["values"][0]["id"]
    _use_attribute_on_template(
        client, db, product_admin_headers, seeded_company.id, attr
    )

    blocked = client.delete(
        f"/products/attributes/{attr['id']}/values/{value_id}",
        headers=product_admin_headers,
    )
    assert blocked.status_code in (409, 422)

    spare = _post_attribute(client, product_admin_headers, values=("Loose",))
    loose_id = spare["values"][0]["id"]
    gone = client.delete(
        f"/products/attributes/{spare['id']}/values/{loose_id}",
        headers=product_admin_headers,
    )
    assert gone.status_code == 204


def test_value_name_unique_per_attribute_via_api(client, product_admin_headers):
    attr = _post_attribute(client, product_admin_headers, values=("Solo",))
    dup = client.post(
        f"/products/attributes/{attr['id']}/values",
        json={"name": "Solo"},
        headers=product_admin_headers,
    )
    assert dup.status_code == 422


def test_an_inventory_user_can_create_an_attribute(client, product_user_headers):
    """Attributes live under Products, not Configuration (NAP-218).

    Products is a module inside Inventory and cataloguing is an operator's
    job, so the lowest tier does it. Only the warehouse's own setup — UoM,
    unit categories, settings, warehouses, locations, operation types — is
    behind `configure`.

    This used to assert 403 against a read-only Product User. That role is
    gone, and inventing one to keep the assertion alive would have been
    testing a boundary the system does not have.
    """
    resp = client.post(
        "/products/attributes",
        json={"name": f"Colour {uuid.uuid4().hex[:5]}"},
        headers=product_user_headers,
    )
    assert resp.status_code == 201, resp.text


def test_an_inventory_user_cannot_configure_units(client, product_user_headers):
    """The boundary that DOES exist, asserted next to the one that does not.

    Without this, the test above would read as "the lowest tier can do
    anything", which is the opposite of the point — Configuration is still
    shut, and the sidebar has always said so.
    """
    resp = client.post(
        "/products/uom-categories",
        json={
            "name": f"Weight {uuid.uuid4().hex[:5]}",
            "reference_uom": {"name": "kg"},
        },
        headers=product_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_cross_tenant_attribute_404(client, db, product_admin_headers):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    foreign = ProductAttribute(company_id=other.id, name="Foreign")
    db.add(foreign)
    db.commit()

    resp = client.get(
        f"/products/attributes/{foreign.id}", headers=product_admin_headers
    )
    assert resp.status_code == 404


def test_openapi_smoke_attributes(client):
    paths = route_paths(client.app)
    assert "/products/attributes" in paths
    assert "/products/attributes/{attr_id}" in paths
    assert "/products/attributes/{attr_id}/values" in paths
    assert "put" in paths["/products/attributes/{attr_id}"]
    assert "delete" in paths["/products/attributes/{attr_id}"]
    assert "patch" not in paths["/products/attributes/{attr_id}"]
