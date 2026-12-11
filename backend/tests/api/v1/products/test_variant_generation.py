"""PROD-206a: the §5.1 `regenerate_variants` pipeline (variant_engine.py).

Engine-level pins for the central variant-generation service: cartesian
generation in the PTAV layer (junction `product_variant_combination`, NOT the
retired raw-value m2m), no_variant exclusion, dynamic → zero-upfront,
archive-instead-of-recreate identity preservation, delete-or-archive of
unmatched variants (D-5), the 1000-variant hard cap, the no-possible-variant
guard, `has_configurable_attributes` recompute, and on-demand creation
(product_template.py:589-668, 945-990). The full §14 matrix lands in
PROD-206c; these are the engine's own TDD pins.
"""

import datetime
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from api.v1.products import variant_engine as engine
from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeValue,
    ProductTemplate,
    ProductTemplateAttributeExclusion,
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


def _variants(db, tmpl):
    return (
        db.query(ProductVariant)
        .filter_by(product_tmpl_id=tmpl.id)
        .order_by(ProductVariant.combination_indices)
        .all()
    )


def _ptavs(db, tmpl):
    return (
        db.query(ProductTemplateAttributeValue).filter_by(product_tmpl_id=tmpl.id).all()
    )


def _junction_ptav_ids(db, variant):
    rows = db.execute(
        select(product_variant_combination.c.product_template_attribute_value_id).where(
            product_variant_combination.c.product_product_id == variant.id
        )
    ).fetchall()
    return {r[0] for r in rows}


def _reference_with_sale_line(db, variant):
    """A variant referenced by a sale order line is not deletable (D-5)."""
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


# ── Steps 3 (cartesian) + idempotence ─────────────────────────────────────────


def test_no_attribute_lines_one_empty_combination_variant(db, fresh_company):
    # product_template.py:618-619 — no lines ⇒ exactly 1 valueless variant.
    tmpl = _tmpl(db, fresh_company.id)
    _regen(db, tmpl)

    variants = _variants(db, tmpl)
    assert len(variants) == 1
    assert variants[0].active is True
    assert (variants[0].combination_indices or "") == ""
    assert _junction_ptav_ids(db, variants[0]) == set()


def test_matrix_generation_creates_cartesian_variants(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"], seq=0)
    attr_b, vals_b = _attr(db, fresh_company.id, "Size", ["S", "M"], seq=1)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_b, vals_b, seq=1)
    _regen(db, tmpl)

    variants = _variants(db, tmpl)
    assert len(variants) == 4
    ptavs = _ptavs(db, tmpl)
    assert len(ptavs) == 4  # sync materialized one PTAV per (line, value)
    for v in variants:
        ids = _junction_ptav_ids(db, v)
        assert len(ids) == 2
        # combination_indices = comma-joined sorted PTAV ids (D-4).
        assert v.combination_indices == ",".join(sorted(str(i) for i in ids))
        assert v.active is True


def test_regeneration_is_idempotent(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    first = {(v.id, v.active, v.combination_indices) for v in _variants(db, tmpl)}
    first_ptavs = {p.id for p in _ptavs(db, tmpl)}

    _regen(db, tmpl)

    assert {
        (v.id, v.active, v.combination_indices) for v in _variants(db, tmpl)
    } == first
    assert {p.id for p in _ptavs(db, tmpl)} == first_ptavs


# ── Step 1: no_variant exclusion ──────────────────────────────────────────────


def test_mixed_no_variant_matrix_counts(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"], seq=0)
    attr_n, vals_n = _attr(
        db,
        fresh_company.id,
        "Gift Wrap",
        ["None", "Paper", "Box"],
        mode="no_variant",
        seq=1,
    )
    _line(db, tmpl, attr_a, vals_a, seq=0)
    line_n = _line(db, tmpl, attr_n, vals_n, seq=1)
    _regen(db, tmpl)

    # Combinations exclude the no_variant line entirely (589, 942).
    variants = _variants(db, tmpl)
    assert len(variants) == 2

    # Its PTAVs are still materialized, but never appear on variants.
    no_variant_ptav_ids = {
        p.id for p in _ptavs(db, tmpl) if p.attribute_line_id == line_n.id
    }
    assert len(no_variant_ptav_ids) == 3
    for v in variants:
        assert _junction_ptav_ids(db, v).isdisjoint(no_variant_ptav_ids)


# ── Step 4: dynamic ⇒ zero upfront ────────────────────────────────────────────


def test_any_dynamic_attribute_yields_zero_upfront_variants(db, fresh_company):
    # Even `always` lines on the same template create nothing (648-656).
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"], seq=0)
    attr_d, vals_d = _attr(
        db, fresh_company.id, "Length", ["1m", "2m"], mode="dynamic", seq=1
    )
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_d, vals_d, seq=1)
    _regen(db, tmpl)

    assert _variants(db, tmpl) == []
    # PTAVs are still synced for the configurator.
    assert len(_ptavs(db, tmpl)) == 4


# ── Step 2: single-value lines write in place ─────────────────────────────────


def test_single_value_line_writes_ptav_in_place(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"], seq=0)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _regen(db, tmpl)
    before = {v.id for v in _variants(db, tmpl)}
    assert len(before) == 2

    attr_s, vals_s = _attr(db, fresh_company.id, "Material", ["Steel"], seq=1)
    _line(db, tmpl, attr_s, vals_s, seq=1)
    _regen(db, tmpl)

    variants = _variants(db, tmpl)
    # 596-608: same variant rows, the single PTAV written onto each.
    assert {v.id for v in variants} == before
    steel_ptav = next(p for p in _ptavs(db, tmpl) if p.attribute_id == attr_s.id)
    for v in variants:
        assert v.active is True
        assert steel_ptav.id in _junction_ptav_ids(db, v)
        assert len(_junction_ptav_ids(db, v)) == 2


# ── Step 3: archive-reactivate identity ───────────────────────────────────────


def test_archived_matching_variant_reactivated_not_recreated(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    variants = _variants(db, tmpl)
    archived = variants[0]
    archived_id = archived.id
    archived.active = False
    db.commit()

    _regen(db, tmpl)

    after = _variants(db, tmpl)
    assert {v.id for v in after} == {v.id for v in variants}
    reactivated = next(v for v in after if v.id == archived_id)
    assert reactivated.active is True


# ── Step 5: delete_or_archive (D-5) ───────────────────────────────────────────


def test_unmatched_unreferenced_variants_deleted(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue", "Green"])
    line = _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    assert len(_variants(db, tmpl)) == 3

    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = vals_a[:2]  # drop Green
    db.flush()
    _regen(db, tmpl)

    variants = _variants(db, tmpl)
    assert len(variants) == 2  # Green's variant row is GONE, not archived
    assert all(v.active for v in variants)


def test_unmatched_referenced_variant_archived(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue", "Green"])
    line = _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    variants = _variants(db, tmpl)
    assert len(variants) == 3
    green_ptav = next(
        p for p in _ptavs(db, tmpl) if p.product_attribute_value_id == vals_a[2].id
    )
    green_variant = next(
        v for v in variants if green_ptav.id in _junction_ptav_ids(db, v)
    )
    _reference_with_sale_line(db, green_variant)

    line = db.get(ProductTemplateAttributeLine, line.id)
    line.values = [v for v in line.values if v.id != vals_a[2].id]
    db.flush()
    _regen(db, tmpl)

    survivor = db.get(ProductVariant, green_variant.id)
    assert survivor is not None  # archived, not deleted
    assert survivor.active is False
    assert len([v for v in _variants(db, tmpl) if v.active]) == 2


# ── Step 6: 1000-variant hard cap ─────────────────────────────────────────────


def test_1000_variant_cap(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "A", [f"a{i}" for i in range(11)])
    attr_b, vals_b = _attr(db, fresh_company.id, "B", [f"b{i}" for i in range(10)])
    attr_c, vals_c = _attr(db, fresh_company.id, "C", [f"c{i}" for i in range(10)])
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_b, vals_b, seq=1)
    _line(db, tmpl, attr_c, vals_c, seq=2)

    with pytest.raises(HTTPException) as exc:
        engine.regenerate_variants(db, tmpl)
    assert exc.value.status_code == 422
    assert "Create Variants" in exc.value.detail  # mode-switch message (640-644)

    db.rollback()
    assert _variants(db, tmpl) == []


# ── Step 7: no-possible-variant guard ─────────────────────────────────────────


def test_all_variants_excluded_in_one_write_yields_variantless_template_error(
    db, fresh_company
):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "A", ["a1"], seq=0)
    attr_b, vals_b = _attr(db, fresh_company.id, "B", ["b1"], seq=1)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_b, vals_b, seq=1)
    _regen(db, tmpl)
    assert len(_variants(db, tmpl)) == 1

    ptavs = _ptavs(db, tmpl)
    ptav_a = next(p for p in ptavs if p.attribute_id == attr_a.id)
    ptav_b = next(p for p in ptavs if p.attribute_id == attr_b.id)
    exclusion = ProductTemplateAttributeExclusion(
        company_id=fresh_company.id,
        product_template_attribute_value_id=ptav_a.id,
        product_tmpl_id=tmpl.id,
    )
    exclusion.value_ids = [ptav_b]
    db.add(exclusion)
    db.flush()

    with pytest.raises(HTTPException) as exc:
        engine.regenerate_variants(db, tmpl)
    assert exc.value.status_code == 422
    assert "no possible variant" in exc.value.detail  # 666-668
    db.rollback()


# ── Config flip-flop + last-variant exclusion (PROD-206c pins) ────────────────


def test_all_no_variant_template_yields_one_valueless_variant(db, fresh_company):
    # Every line no_variant ⇒ generation sees no lines ⇒ 1 empty variant.
    tmpl = _tmpl(db, fresh_company.id)
    attr_x, vals_x = _attr(
        db, fresh_company.id, "Wrap", ["Plain", "Gift"], mode="no_variant", seq=0
    )
    attr_y, vals_y = _attr(
        db, fresh_company.id, "Note", ["None"], mode="no_variant", seq=1
    )
    _line(db, tmpl, attr_x, vals_x, seq=0)
    _line(db, tmpl, attr_y, vals_y, seq=1)
    _regen(db, tmpl)

    variants = _variants(db, tmpl)
    assert len(variants) == 1
    assert variants[0].active is True
    assert (variants[0].combination_indices or "") == ""
    assert _junction_ptav_ids(db, variants[0]) == set()
    assert len(_ptavs(db, tmpl)) == 3  # PTAVs still materialized


def test_variant_identity_preserved_across_config_flip_flops(db, fresh_company):
    # Remove then re-add the same line → the EXACT same variant rows come
    # back (archived-line + archived-PTAV + archived-variant reactivation).
    from api.v1.products.schemas import AttributeLineSet, AttributeLinesPut
    from api.v1.products.services import set_attribute_lines

    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    before = _variants(db, tmpl)
    assert len(before) == 2
    before_ids = {v.id for v in before}
    before_keys = {v.id: v.combination_indices for v in before}
    for v in before:
        _reference_with_sale_line(db, v)  # not deletable → archives survive

    line_payload = AttributeLinesPut(
        lines=[
            AttributeLineSet(attribute_id=attr_a.id, value_ids=[v.id for v in vals_a])
        ]
    )
    set_attribute_lines(db, fresh_company.id, tmpl.id, AttributeLinesPut(lines=[]))
    db.expire_all()
    archived = [v for v in _variants(db, tmpl) if v.id in before_ids]
    assert all(not v.active for v in archived)
    assert len(archived) == 2

    set_attribute_lines(db, fresh_company.id, tmpl.id, line_payload)
    db.expire_all()

    after = {v.id: v for v in _variants(db, tmpl)}
    assert set(after) == before_ids  # no new rows, empty variant gone
    for vid in before_ids:
        assert after[vid].active is True
        assert after[vid].combination_indices == before_keys[vid]


def test_last_variant_exclusion_errors(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "A", ["a1", "a2"], seq=0)
    attr_b, vals_b = _attr(db, fresh_company.id, "B", ["b1"], seq=1)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_b, vals_b, seq=1)
    _regen(db, tmpl)
    assert len(_variants(db, tmpl)) == 2

    ptavs = _ptavs(db, tmpl)
    ptav_a1 = next(p for p in ptavs if p.product_attribute_value_id == vals_a[0].id)
    ptav_a2 = next(p for p in ptavs if p.product_attribute_value_id == vals_a[1].id)
    ptav_b1 = next(p for p in ptavs if p.attribute_id == attr_b.id)

    # First exclusion prunes one combination — fine.
    exclusion = ProductTemplateAttributeExclusion(
        company_id=fresh_company.id, product_tmpl_id=tmpl.id
    )
    exclusion.value_ids = [ptav_b1]
    ptav_a1.exclude_for.append(exclusion)
    db.flush()
    _regen(db, tmpl)
    assert len(_variants(db, tmpl)) == 1

    # Excluding the LAST remaining variant errors.
    ptav_a2 = db.get(ProductTemplateAttributeValue, ptav_a2.id)
    ptav_b1 = db.get(ProductTemplateAttributeValue, ptav_b1.id)
    exclusion2 = ProductTemplateAttributeExclusion(
        company_id=fresh_company.id, product_tmpl_id=tmpl.id
    )
    exclusion2.value_ids = [ptav_b1]
    ptav_a2.exclude_for.append(exclusion2)
    db.flush()

    tmpl = db.get(ProductTemplate, tmpl.id)
    with pytest.raises(HTTPException) as exc:
        engine.regenerate_variants(db, tmpl)
    assert exc.value.status_code == 422
    assert "no possible variant" in exc.value.detail
    db.rollback()


# ── create_variant_on_demand (945-990) ────────────────────────────────────────


def test_on_demand_creates_variant_for_dynamic_template(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_d, vals_d = _attr(db, fresh_company.id, "Length", ["1m", "2m"], mode="dynamic")
    _line(db, tmpl, attr_d, vals_d)
    _regen(db, tmpl)
    assert _variants(db, tmpl) == []

    ptav_1m = next(
        p for p in _ptavs(db, tmpl) if p.product_attribute_value_id == vals_d[0].id
    )
    variant = engine.create_variant_on_demand(db, tmpl, [ptav_1m.id])
    db.commit()

    assert variant is not None
    assert variant.active is True
    assert _junction_ptav_ids(db, variant) == {ptav_1m.id}

    # Second call returns the SAME variant, no duplicate.
    again = engine.create_variant_on_demand(db, tmpl, [ptav_1m.id])
    assert again.id == variant.id
    assert len(_variants(db, tmpl)) == 1


def test_on_demand_archived_dynamic_variant_stays_archived(db, fresh_company):
    # §5.6 pin: a deliberately archived dynamic variant is returned as-is,
    # NOT silently reactivated (_is_combination_possible sees the archived
    # variant and answers False — product_template.py:908-913, 968-971).
    tmpl = _tmpl(db, fresh_company.id)
    attr_d, vals_d = _attr(db, fresh_company.id, "Length", ["1m", "2m"], mode="dynamic")
    _line(db, tmpl, attr_d, vals_d)
    _regen(db, tmpl)
    ptav_1m = next(
        p for p in _ptavs(db, tmpl) if p.product_attribute_value_id == vals_d[0].id
    )
    variant = engine.create_variant_on_demand(db, tmpl, [ptav_1m.id])
    variant.active = False
    db.commit()

    got = engine.create_variant_on_demand(db, tmpl, [ptav_1m.id])
    assert got.id == variant.id
    assert got.active is False


def test_on_demand_returns_none_for_non_dynamic_template(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    variants = _variants(db, tmpl)
    deleted_indices = variants[0].combination_indices
    db.delete(variants[0])
    db.commit()

    missing_ptav_ids = [uuid.UUID(x) for x in deleted_indices.split(",")]
    assert engine.create_variant_on_demand(db, tmpl, missing_ptav_ids) is None


def test_on_demand_strips_no_variant_ptavs(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_d, vals_d = _attr(db, fresh_company.id, "Length", ["1m", "2m"], mode="dynamic")
    attr_n, vals_n = _attr(
        db, fresh_company.id, "Wrap", ["Plain"], mode="no_variant", seq=1
    )
    _line(db, tmpl, attr_d, vals_d, seq=0)
    _line(db, tmpl, attr_n, vals_n, seq=1)
    _regen(db, tmpl)

    ptavs = _ptavs(db, tmpl)
    ptav_1m = next(p for p in ptavs if p.product_attribute_value_id == vals_d[0].id)
    ptav_wrap = next(p for p in ptavs if p.attribute_id == attr_n.id)

    variant = engine.create_variant_on_demand(db, tmpl, [ptav_1m.id, ptav_wrap.id])
    db.commit()

    assert variant is not None
    assert _junction_ptav_ids(db, variant) == {ptav_1m.id}
    assert variant.combination_indices == str(ptav_1m.id)
