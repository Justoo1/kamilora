"""PROD-208: §5.6 archive lifecycle on DYNAMIC templates
(test_variants.py:1055-1160 port — Odoo patches unlink to force archiving;
here D-5 archives because the variants are referenced by sale lines).

Adding a value never archives; removing a used value archives; adding a new
variant-creating line archives (the existing combination becomes
under-defined); adding a no_variant line doesn't; a second archived duplicate
of a combination stays archived on reactivation.
"""

import datetime
import uuid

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


def _attr(db, company_id, name, value_names, mode="dynamic", seq=0):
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


def _ptav_for(db, tmpl_id, pav):
    return (
        db.query(ProductTemplateAttributeValue)
        .filter_by(product_tmpl_id=tmpl_id, product_attribute_value_id=pav.id)
        .one()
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
    db.add(
        SaleOrderLine(
            company_id=variant.company_id, order_id=order.id, product_id=variant.id
        )
    )
    db.commit()


def _dynamic_with_white_variant(db, company_id):
    """test_variants.py:1092-1106 — dynamic color(white) template with the
    white variant created on demand and referenced (not deletable)."""
    tmpl = _tmpl(db, company_id)
    attr_color, colors = _attr(db, company_id, "color", ["white", "black"])
    line = _line(db, tmpl, attr_color, colors[:1])  # white only
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)
    ptav_white = _ptav_for(db, tmpl.id, colors[0])
    variant = engine.create_variant_on_demand(db, tmpl, [ptav_white.id])
    db.commit()
    _reference_with_sale_line(db, variant)
    return tmpl, line, colors, variant


def test_dynamic_add_value_no_archive(db, fresh_company):
    tmpl, line, colors, variant = _dynamic_with_white_variant(db, fresh_company.id)

    line = db.get(ProductTemplateAttributeLine, line.id)
    colors = [db.get(ProductAttributeValue, c.id) for c in colors]
    line.values = colors  # add black
    db.flush()
    _regen(db, tmpl)

    assert db.get(ProductVariant, variant.id).active is True


def test_dynamic_remove_used_value_archives(db, fresh_company):
    tmpl, line, colors, variant = _dynamic_with_white_variant(db, fresh_company.id)
    line = db.get(ProductTemplateAttributeLine, line.id)
    colors = [db.get(ProductAttributeValue, c.id) for c in colors]
    line.values = colors
    db.flush()
    _regen(db, tmpl)

    # Remove white — the used value.
    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = [colors[1]]
    db.flush()
    _regen(db, tmpl)

    survivor = db.get(ProductVariant, variant.id)
    assert survivor is not None  # referenced → archived, not deleted
    assert survivor.active is False


def test_second_archived_duplicate_stays_archived(db, fresh_company):
    # test_variants.py:1130-1143 — reactivating a combination brings back the
    # ORIGINAL row; a planted archived duplicate stays archived.
    tmpl, line, colors, variant = _dynamic_with_white_variant(db, fresh_company.id)
    ptav_white = _ptav_for(db, tmpl.id, colors[0])

    # Remove white → the referenced variant archives.
    line = db.get(ProductTemplateAttributeLine, line.id)
    colors = [db.get(ProductAttributeValue, c.id) for c in colors]
    line.values = [colors[1]]
    db.flush()
    _regen(db, tmpl)
    assert db.get(ProductVariant, variant.id).active is False

    ptav_white = db.get(ProductTemplateAttributeValue, ptav_white.id)
    duplicate = ProductVariant(
        company_id=fresh_company.id, product_tmpl_id=tmpl.id, active=False
    )
    duplicate.product_template_attribute_values = [ptav_white]
    duplicate.combination_indices = str(ptav_white.id)
    db.add(duplicate)
    db.commit()
    # The §5.6 pin presumes non-deletable variants (Odoo patches unlink) —
    # reference the duplicate so D-5 archives instead of deleting it.
    _reference_with_sale_line(db, duplicate)

    # Re-add white.
    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = [db.get(ProductAttributeValue, c.id) for c in colors]
    db.flush()
    tmpl = db.get(ProductTemplate, tmpl.id)
    _regen(db, tmpl)

    assert db.get(ProductVariant, variant.id).active is True  # original back
    assert db.get(ProductVariant, duplicate.id).active is False


def test_dynamic_add_variant_line_archives(db, fresh_company):
    # The existing combination becomes under-defined → config-impossible →
    # archived (test_variants.py:1145-1152).
    tmpl, _line_row, _colors, variant = _dynamic_with_white_variant(
        db, fresh_company.id
    )
    attr_size, sizes = _attr(db, fresh_company.id, "size", ["s", "m"], seq=1)
    tmpl = db.get(ProductTemplate, tmpl.id)
    _line(db, tmpl, attr_size, sizes, seq=1)
    _regen(db, tmpl)

    assert db.get(ProductVariant, variant.id).active is False


def test_dynamic_add_no_variant_line_no_archive(db, fresh_company):
    tmpl, _line_row, _colors, variant = _dynamic_with_white_variant(
        db, fresh_company.id
    )
    attr_wrap, wraps = _attr(
        db, fresh_company.id, "material", ["Wood"], mode="no_variant", seq=1
    )
    tmpl = db.get(ProductTemplate, tmpl.id)
    _line(db, tmpl, attr_wrap, wraps, seq=1)
    _regen(db, tmpl)

    assert db.get(ProductVariant, variant.id).active is True
