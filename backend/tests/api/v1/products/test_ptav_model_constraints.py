"""PROD-206c: PTAV-family model-level pins deferred from PROD-205a
(§4.7-§4.9 SQL constraints + the custom-value round trip).

Unique (line, value); value-belongs-to-line at the service layer; RESTRICT
FKs from `product_attribute_custom_values` and `product_variant_combination`
to PTAVs — a materialized/consumed PTAV can never be hard-deleted out from
under its references (archive instead, D-5).
"""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from api.v1.products import variant_engine as engine
from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeCustomValue,
    ProductAttributeValue,
    ProductTemplate,
    ProductTemplateAttributeLine,
    ProductTemplateAttributeValue,
    UoM,
    UoMCategory,
)
from api.v1.products.schemas import AttributeLineSet, AttributeLinesPut
from api.v1.products.services import set_attribute_lines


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


def _attr(db, company_id, name, value_names, mode="always", seq=0, is_custom=False):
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
            company_id=company_id,
            attribute_id=attr.id,
            name=vname,
            sequence=i,
            is_custom=is_custom,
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


def _ptavs(db, tmpl):
    return (
        db.query(ProductTemplateAttributeValue).filter_by(product_tmpl_id=tmpl.id).all()
    )


def test_ptav_unique_constraint(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Color", ["Red"])
    line = _line(db, tmpl, attr, vals)
    _regen(db, tmpl)
    existing = _ptavs(db, tmpl)[0]

    db.add(
        ProductTemplateAttributeValue(
            company_id=fresh_company.id,
            product_attribute_value_id=existing.product_attribute_value_id,
            attribute_line_id=line.id,
            product_tmpl_id=tmpl.id,
            attribute_id=attr.id,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_ptav_value_must_belong_to_line(db, fresh_company):
    # §4.6/§4.7 — materializing a value under an attribute it does not belong
    # to is rejected (422) by the mutation path that owns PTAV creation.
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, _vals_a = _attr(db, fresh_company.id, "Color", ["Red"])
    _attr_b, vals_b = _attr(db, fresh_company.id, "Size", ["S"])

    with pytest.raises(HTTPException) as exc:
        set_attribute_lines(
            db,
            fresh_company.id,
            tmpl.id,
            AttributeLinesPut(
                lines=[
                    AttributeLineSet(attribute_id=attr_a.id, value_ids=[vals_b[0].id])
                ]
            ),
        )
    assert exc.value.status_code == 422
    db.rollback()


def test_custom_value_restrict_fk(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Note", ["Custom"], is_custom=True)
    _line(db, tmpl, attr, vals)
    _regen(db, tmpl)
    ptav = _ptavs(db, tmpl)[0]

    db.add(
        ProductAttributeCustomValue(
            company_id=fresh_company.id,
            custom_product_template_attribute_value_id=ptav.id,
            custom_value="engraved: Amelia",
        )
    )
    db.commit()

    db.delete(db.get(ProductTemplateAttributeValue, ptav.id))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_combination_junction_restrict(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr, vals)
    _regen(db, tmpl)
    ptav = _ptavs(db, tmpl)[0]  # materialized on a variant via the junction

    db.delete(db.get(ProductTemplateAttributeValue, ptav.id))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_custom_value_store_read_round_trip(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Note", ["Custom"], is_custom=True)
    _line(db, tmpl, attr, vals)
    _regen(db, tmpl)
    ptav = _ptavs(db, tmpl)[0]
    assert ptav.product_attribute_value.is_custom is True

    row = ProductAttributeCustomValue(
        company_id=fresh_company.id,
        custom_product_template_attribute_value_id=ptav.id,
        custom_value="engraved: 42",
    )
    db.add(row)
    db.commit()
    db.expire_all()

    got = db.get(ProductAttributeCustomValue, row.id)
    assert got.custom_value == "engraved: 42"
    assert got.custom_ptav.id == ptav.id
