"""PROD-208: §5.6 template↔variant archive lifecycle sync.

- ``template.archive`` ⇒ archive ALL variants, incl. already archived
  (product_template.py:444-445).
- ``variant.toggle_active`` (product.py:713-724): the template archives when
  no active variant remains, unarchives when a variant becomes active again;
  unarchiving ONE variant does NOT unarchive siblings.
- Line-shrink archiving through the §5.1 engine: multi-value line removal
  archives its (non-deletable) variants; re-adding the exact line reactivates
  the exact rows; single-value lines never archive (stripped in place);
  shrinking a 2-value line to 1 archives the removed value's variants.
- Barcode reads/writes reach the single archived variant when all variants
  are archived (PROD-204b behavior, cross-referenced here).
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
from api.v1.products.schemas import (
    AttributeLineSet,
    AttributeLinesPut,
    ProductTemplateUpdate,
    ProductVariantUpdate,
)
from api.v1.products.services import (
    archive_product_template,
    get_product_template,
    set_attribute_lines,
    update_product_template,
    update_product_variant,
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


def _variants(db, tmpl_id):
    return db.query(ProductVariant).filter_by(product_tmpl_id=tmpl_id).all()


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


def _two_variant_template(db, company_id):
    tmpl = _tmpl(db, company_id)
    attr, vals = _attr(db, company_id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr, vals)
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)
    return tmpl, attr, vals


def _set_variant_active(db, company_id, variant_id, active):
    update_product_variant(
        db, company_id, variant_id, ProductVariantUpdate(active=active)
    )
    db.expire_all()


# ── template.archive ⇒ archive ALL variants ───────────────────────────────────


def test_template_archive_archives_all_variants_incl_archived(db, fresh_company):
    tmpl, _attr_a, _vals = _two_variant_template(db, fresh_company.id)
    variants = _variants(db, tmpl.id)
    variants[0].active = False  # one already archived
    db.commit()

    archive_product_template(db, fresh_company.id, tmpl.id)
    db.expire_all()

    assert db.get(ProductTemplate, tmpl.id).active is False
    assert all(not v.active for v in _variants(db, tmpl.id))


# ── variant.toggle_active ⇒ template sync (product.py:713-724) ────────────────


def test_template_archived_when_no_active_variant(db, fresh_company):
    tmpl, _attr_a, _vals = _two_variant_template(db, fresh_company.id)
    v1, v2 = _variants(db, tmpl.id)

    _set_variant_active(db, fresh_company.id, v1.id, False)
    assert db.get(ProductTemplate, tmpl.id).active is True  # one still active

    _set_variant_active(db, fresh_company.id, v2.id, False)
    assert db.get(ProductTemplate, tmpl.id).active is False


def test_template_unarchived_when_variant_reactivated(db, fresh_company):
    tmpl, _attr_a, _vals = _two_variant_template(db, fresh_company.id)
    v1, v2 = _variants(db, tmpl.id)
    _set_variant_active(db, fresh_company.id, v1.id, False)
    _set_variant_active(db, fresh_company.id, v2.id, False)
    assert db.get(ProductTemplate, tmpl.id).active is False

    _set_variant_active(db, fresh_company.id, v1.id, True)

    assert db.get(ProductTemplate, tmpl.id).active is True
    assert db.get(ProductVariant, v1.id).active is True


def test_unarchiving_one_variant_does_not_unarchive_siblings(db, fresh_company):
    tmpl, _attr_a, _vals = _two_variant_template(db, fresh_company.id)
    v1, v2 = _variants(db, tmpl.id)
    _set_variant_active(db, fresh_company.id, v1.id, False)
    _set_variant_active(db, fresh_company.id, v2.id, False)

    _set_variant_active(db, fresh_company.id, v1.id, True)

    assert db.get(ProductVariant, v2.id).active is False


def test_template_unarchive_with_zero_variants_regenerates(db, fresh_company):
    # §5.1 trigger: template re-activation with 0 active variants
    # (product_template.py:442-443) — archived rows come back.
    tmpl, _attr_a, _vals = _two_variant_template(db, fresh_company.id)
    before = {v.id for v in _variants(db, tmpl.id)}
    for v in _variants(db, tmpl.id):
        _reference_with_sale_line(db, v)
    archive_product_template(db, fresh_company.id, tmpl.id)
    db.expire_all()

    update_product_template(
        db, fresh_company.id, tmpl.id, ProductTemplateUpdate(active=True)
    )
    db.expire_all()

    assert db.get(ProductTemplate, tmpl.id).active is True
    after = _variants(db, tmpl.id)
    assert {v.id for v in after} == before
    assert all(v.active for v in after)


# ── Line-shrink archiving through the engine ──────────────────────────────────


def test_multi_value_line_removal_archives_variants(db, fresh_company):
    tmpl, _attr_a, _vals = _two_variant_template(db, fresh_company.id)
    variants = _variants(db, tmpl.id)
    for v in variants:
        _reference_with_sale_line(db, v)

    set_attribute_lines(db, fresh_company.id, tmpl.id, AttributeLinesPut(lines=[]))
    db.expire_all()

    for v in variants:
        assert db.get(ProductVariant, v.id).active is False


def test_line_readd_reactivates_exact_rows(db, fresh_company):
    tmpl, attr_a, vals = _two_variant_template(db, fresh_company.id)
    before = {v.id for v in _variants(db, tmpl.id)}
    for v in _variants(db, tmpl.id):
        _reference_with_sale_line(db, v)

    set_attribute_lines(db, fresh_company.id, tmpl.id, AttributeLinesPut(lines=[]))
    db.expire_all()
    set_attribute_lines(
        db,
        fresh_company.id,
        tmpl.id,
        AttributeLinesPut(
            lines=[
                AttributeLineSet(attribute_id=attr_a.id, value_ids=[v.id for v in vals])
            ]
        ),
    )
    db.expire_all()

    after = {v.id for v in _variants(db, tmpl.id) if v.active}
    assert after == before  # identity preserved, empty variant gone


def test_single_value_line_never_archives(db, fresh_company):
    # The value is stripped/added in place — variants survive ACTIVE
    # (product_attribute.py:475-489).
    tmpl, attr_a, vals_a = _two_variant_template(db, fresh_company.id)
    attr_s, vals_s = _attr(db, fresh_company.id, "Material", ["Steel"], seq=1)
    tmpl = db.get(ProductTemplate, tmpl.id)
    _line(db, tmpl, attr_s, vals_s, seq=1)
    _regen(db, tmpl)
    variants = _variants(db, tmpl.id)
    for v in variants:
        _reference_with_sale_line(db, v)
    before = {v.id for v in variants}

    # Drop the single-value line only.
    set_attribute_lines(
        db,
        fresh_company.id,
        tmpl.id,
        AttributeLinesPut(
            lines=[
                AttributeLineSet(
                    attribute_id=attr_a.id, value_ids=[v.id for v in vals_a]
                )
            ]
        ),
    )
    db.expire_all()

    after = _variants(db, tmpl.id)
    assert {v.id for v in after} == before
    assert all(v.active for v in after)


def test_shrink_2value_to_1_archives_removed_value_variants(db, fresh_company):
    tmpl, attr_a, vals = _two_variant_template(db, fresh_company.id)
    variants = _variants(db, tmpl.id)
    for v in variants:
        _reference_with_sale_line(db, v)
    red_ptav = (
        db.query(ProductTemplateAttributeValue)
        .filter_by(product_tmpl_id=tmpl.id, product_attribute_value_id=vals[0].id)
        .one()
    )
    red_variant = next(v for v in variants if v.combination_indices == str(red_ptav.id))
    blue_variant = next(v for v in variants if v.id != red_variant.id)

    # Keep only Red.
    set_attribute_lines(
        db,
        fresh_company.id,
        tmpl.id,
        AttributeLinesPut(
            lines=[AttributeLineSet(attribute_id=attr_a.id, value_ids=[vals[0].id])]
        ),
    )
    db.expire_all()

    assert db.get(ProductVariant, blue_variant.id).active is False
    survivor = db.get(ProductVariant, red_variant.id)
    assert survivor.active is True  # single-value write in place, same row


# ── Barcode reach (PROD-204b cross-reference) ─────────────────────────────────


def test_barcode_reaches_archived_variant_when_all_archived(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    _regen(db, tmpl)
    variant = _variants(db, tmpl.id)[0]
    barcode = f"BC-{uuid.uuid4().hex[:8]}"
    update_product_variant(
        db, fresh_company.id, variant.id, ProductVariantUpdate(barcode=barcode)
    )
    _set_variant_active(db, fresh_company.id, variant.id, False)
    assert db.get(ProductTemplate, tmpl.id).active is False  # toggle sync

    got = get_product_template(db, fresh_company.id, tmpl.id)
    assert got.barcode == barcode  # read reaches the archived variant

    new_barcode = f"BC-{uuid.uuid4().hex[:8]}"
    update_product_template(
        db, fresh_company.id, tmpl.id, ProductTemplateUpdate(barcode=new_barcode)
    )
    db.expire_all()
    assert db.get(ProductVariant, variant.id).barcode == new_barcode
