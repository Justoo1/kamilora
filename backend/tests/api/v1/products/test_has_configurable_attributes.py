"""PROD-206c: `has_configurable_attributes` (§4.2 stored compute, owned by
the PROD-206a pipeline — product_template.py:157-164).

True iff the template has any dynamic attribute OR any attribute line with
≥2 values; recomputed on EVERY regeneration so attribute-line/value mutations
keep it consistent.
"""

import uuid

from api.v1.products import variant_engine as engine
from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeValue,
    ProductTemplate,
    ProductTemplateAttributeLine,
    UoM,
    UoMCategory,
)


def _uom(db, company_id):
    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


def _tmpl(db, company_id, **kw):
    uom = _uom(db, company_id)
    tmpl = ProductTemplate(
        company_id=company_id,
        name=f"Tmpl {uuid.uuid4().hex[:6]}",
        uom_id=kw.pop("uom_id", uom.id),
        uom_po_id=kw.pop("uom_po_id", uom.id),
        **kw,
    )
    db.add(tmpl)
    db.commit()
    db.refresh(tmpl)
    return tmpl


def _attr(db, company_id, name, value_names, mode="always", seq=0):
    attr = ProductAttribute(
        company_id=company_id,
        name=f"{name} {uuid.uuid4().hex[:6]}",
        sequence=seq,
        create_variant=CreateVariantMode(mode),
    )
    db.add(attr)
    db.flush()
    values = []
    for i, vname in enumerate(value_names):
        pav = ProductAttributeValue(
            company_id=company_id, attribute_id=attr.id, name=vname, sequence=i
        )
        db.add(pav)
        values.append(pav)
    db.flush()
    return attr, values


def _line(db, tmpl, attr, values, seq=0):
    line = ProductTemplateAttributeLine(
        company_id=tmpl.company_id,
        product_tmpl_id=tmpl.id,
        attribute_id=attr.id,
        sequence=seq,
    )
    line.values = list(values)
    db.add(line)
    db.flush()
    return line


def _regen(db, tmpl):
    engine.regenerate_variants(db, tmpl)
    db.commit()
    db.expire_all()


def test_has_configurable_attributes_true_for_two_value_line(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)

    assert db.get(ProductTemplate, tmpl.id).has_configurable_attributes is True


def test_has_configurable_attributes_true_for_dynamic_attribute(db, fresh_company):
    # Even a SINGLE-value dynamic line makes the template configurable.
    tmpl = _tmpl(db, fresh_company.id)
    attr_d, vals_d = _attr(db, fresh_company.id, "Length", ["1m"], mode="dynamic")
    _line(db, tmpl, attr_d, vals_d)
    _regen(db, tmpl)

    assert db.get(ProductTemplate, tmpl.id).has_configurable_attributes is True


def test_has_configurable_attributes_false_for_single_value_only(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_s, vals_s = _attr(db, fresh_company.id, "Material", ["Steel"])
    attr_n, vals_n = _attr(db, fresh_company.id, "Origin", ["Local"], seq=1)
    _line(db, tmpl, attr_s, vals_s, seq=0)
    _line(db, tmpl, attr_n, vals_n, seq=1)
    _regen(db, tmpl)

    assert db.get(ProductTemplate, tmpl.id).has_configurable_attributes is False


def test_has_configurable_attributes_recomputes_on_attribute_line_change(
    client, db, seeded_company, product_admin_headers
):
    # Through the PROD-206b mutation path: adding/removing values flips the
    # STORED field.
    resp = client.post(
        "/products/attributes",
        json={"name": f"Attr {uuid.uuid4().hex[:6]}"},
        headers=product_admin_headers,
    )
    attr = resp.json()
    value_ids = []
    for name in ("Red", "Blue"):
        vr = client.post(
            f"/products/attributes/{attr['id']}/values",
            json={"name": name},
            headers=product_admin_headers,
        )
        value_ids.append(vr.json()["id"])
    uom = _uom(db, seeded_company.id)
    template = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=product_admin_headers,
    ).json()
    assert template["has_configurable_attributes"] is False

    two = client.put(
        f"/products/{template['id']}/attribute-lines",
        json={"lines": [{"attribute_id": attr["id"], "value_ids": value_ids}]},
        headers=product_admin_headers,
    ).json()
    assert two["has_configurable_attributes"] is True

    one = client.put(
        f"/products/{template['id']}/attribute-lines",
        json={"lines": [{"attribute_id": attr["id"], "value_ids": value_ids[:1]}]},
        headers=product_admin_headers,
    ).json()
    assert one["has_configurable_attributes"] is False
