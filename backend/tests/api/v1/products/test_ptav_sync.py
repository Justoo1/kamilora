"""PROD-206a: §4.7 PTAV sync (`_update_product_template_attribute_values`,
product_attribute.py:307-370) — the step-0 half of the §5.1 pipeline.

Values removed from a line → PTAV unlinked, or archived when referenced;
values re-added → the SAME archived PTAV row reactivated (searched across
recreated lines by template+attribute+value); single-value-line PTAV unlink
detaches the value from variants first (475-505). The endpoint-level trigger
pins (exclude_for write, declarative line PUT) land with PROD-206b/c.
"""

import datetime
import uuid

from sqlalchemy import select

from api.v1.products import variant_engine as engine
from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeValue,
    ProductTemplate,
    ProductTemplateAttributeLine,
    ProductTemplateAttributeValue,
    ProductVariant,
    UoM,
    UoMCategory,
    product_variant_combination,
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


def _ptavs(db, tmpl):
    return (
        db.query(ProductTemplateAttributeValue).filter_by(product_tmpl_id=tmpl.id).all()
    )


def _reference_with_sale_line(db, variant):
    from api.v1.partners.models import Partner
    from api.v1.sales.models import SaleOrder, SaleOrderLine

    partner = Partner(
        company_id=variant.company_id, name=f"Buyer {uuid.uuid4().hex[:6]}"
    )
    db.add(partner)
    db.flush()
    order = SaleOrder(
        company_id=variant.company_id,
        partner_id=partner.id,
        date_order=datetime.date(2026, 7, 16),
    )
    db.add(order)
    db.flush()
    line = SaleOrderLine(
        company_id=variant.company_id, order_id=order.id, product_id=variant.id
    )
    db.add(line)
    db.commit()
    return line


def test_new_values_materialize_ptavs(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    line = _line(db, tmpl, attr, vals)
    _regen(db, tmpl)

    ptavs = _ptavs(db, tmpl)
    assert len(ptavs) == 2
    assert {p.product_attribute_value_id for p in ptavs} == {v.id for v in vals}
    assert all(p.ptav_active for p in ptavs)
    assert all(p.attribute_line_id == line.id for p in ptavs)
    # Related stored fields (§4.7).
    assert all(p.attribute_id == attr.id for p in ptavs)


def test_removed_value_unlinks_unreferenced_ptav(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Color", ["Red", "Blue", "Green"])
    line = _line(db, tmpl, attr, vals)
    _regen(db, tmpl)
    assert len(_ptavs(db, tmpl)) == 3

    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = vals[:2]
    db.flush()
    _regen(db, tmpl)

    # Green's variant was deletable → its PTAV row is deleted outright.
    ptavs = _ptavs(db, tmpl)
    assert len(ptavs) == 2
    assert vals[2].id not in {p.product_attribute_value_id for p in ptavs}


def test_ptav_archived_when_referenced_on_value_removal(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Color", ["Red", "Blue", "Green"])
    line = _line(db, tmpl, attr, vals)
    _regen(db, tmpl)

    green_ptav = next(
        p for p in _ptavs(db, tmpl) if p.product_attribute_value_id == vals[2].id
    )
    junction = db.execute(
        select(product_variant_combination.c.product_product_id).where(
            product_variant_combination.c.product_template_attribute_value_id
            == green_ptav.id
        )
    ).fetchall()
    green_variant = db.get(ProductVariant, junction[0][0])
    _reference_with_sale_line(db, green_variant)

    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = [v for v in line.values if v.id != vals[2].id]
    db.flush()
    _regen(db, tmpl)

    # The variant survives archived, so its PTAV cannot be deleted (junction
    # RESTRICT) → archived instead of unlinked.
    survivor = db.get(ProductTemplateAttributeValue, green_ptav.id)
    assert survivor is not None
    assert survivor.ptav_active is False


def test_ptav_reactivated_on_value_readd(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr, vals = _attr(db, fresh_company.id, "Color", ["Red", "Blue", "Green"])
    line = _line(db, tmpl, attr, vals)
    _regen(db, tmpl)

    green_ptav = next(
        p for p in _ptavs(db, tmpl) if p.product_attribute_value_id == vals[2].id
    )
    junction = db.execute(
        select(product_variant_combination.c.product_product_id).where(
            product_variant_combination.c.product_template_attribute_value_id
            == green_ptav.id
        )
    ).fetchall()
    _reference_with_sale_line(db, db.get(ProductVariant, junction[0][0]))

    # Remove Green → PTAV archived (referenced), then re-add it.
    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = [v for v in line.values if v.id != vals[2].id]
    db.flush()
    _regen(db, tmpl)
    assert db.get(ProductTemplateAttributeValue, green_ptav.id).ptav_active is False

    line = db.get(ProductTemplateAttributeLine, line.id)
    vals = [db.get(ProductAttributeValue, v.id) for v in vals]
    line.values = list(line.values) + [vals[2]]
    db.flush()
    _regen(db, tmpl)

    # The SAME PTAV row comes back — no duplicate materialization (§4.7).
    ptavs = _ptavs(db, tmpl)
    green_rows = [p for p in ptavs if p.product_attribute_value_id == vals[2].id]
    assert len(green_rows) == 1
    assert green_rows[0].id == green_ptav.id
    assert green_rows[0].ptav_active is True


def test_exclude_for_write_triggers_regeneration(db, fresh_company):
    # product_attribute.py:470-473 — writing exclude_for on a PTAV runs the
    # §5.1 pipeline on the owner's template without any explicit regenerate.
    from api.v1.products.schemas import PTAVExclusionCreate
    from api.v1.products.services import add_ptav_exclusion

    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"], seq=0)
    attr_b, vals_b = _attr(db, fresh_company.id, "Size", ["S", "M"], seq=1)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_b, vals_b, seq=1)
    _regen(db, tmpl)
    assert (
        db.query(ProductVariant).filter_by(product_tmpl_id=tmpl.id, active=True).count()
        == 4
    )

    ptavs = _ptavs(db, tmpl)
    red = next(p for p in ptavs if p.product_attribute_value_id == vals_a[0].id)
    small = next(p for p in ptavs if p.product_attribute_value_id == vals_b[0].id)

    add_ptav_exclusion(
        db,
        fresh_company.id,
        tmpl.id,
        red.id,
        PTAVExclusionCreate(value_ids=[small.id]),
    )
    db.expire_all()

    assert (
        db.query(ProductVariant).filter_by(product_tmpl_id=tmpl.id, active=True).count()
        == 3
    )


def test_single_value_line_ptav_unlink_detaches_from_variants(db, fresh_company):
    # 475-505: unlinking the PTAV of a single-value line first strips the
    # value from the variants in place (they are NOT deleted/archived).
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"], seq=0)
    attr_s, vals_s = _attr(db, fresh_company.id, "Material", ["Steel"], seq=1)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    line_s = _line(db, tmpl, attr_s, vals_s, seq=1)
    _regen(db, tmpl)
    before = {v.id for v in db.query(ProductVariant).filter_by(product_tmpl_id=tmpl.id)}
    assert len(before) == 2

    # Drop the single-value line entirely (unlink path).
    line_s = db.get(ProductTemplateAttributeLine, line_s.id)
    engine.unlink_attribute_lines(db, [line_s])
    db.commit()
    db.expire_all()

    variants = db.query(ProductVariant).filter_by(product_tmpl_id=tmpl.id).all()
    assert {v.id for v in variants} == before  # same rows, value stripped
    steel_ptavs = [p for p in _ptavs(db, tmpl) if p.attribute_id == attr_s.id]
    assert steel_ptavs == []  # nothing referenced it after the detach
    for v in variants:
        assert v.active is True
        rows = db.execute(
            select(
                product_variant_combination.c.product_template_attribute_value_id
            ).where(product_variant_combination.c.product_product_id == v.id)
        ).fetchall()
        assert len(rows) == 1  # only the Color PTAV remains
