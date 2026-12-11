"""PROD-207b: §5.2 combination possibility, pruning iteration, and closest
completion (test_product_attribute_value_config.py ports).

The performance budget pins the Odoo source shape exactly
(test_product_attribute_value_config.py:456-510, 554-594): 10 dynamic
attributes × 50 values with exclusions — FIRST possible combination < 0.5 s
(full consumption of 50^10 is mathematically impossible; the Odoo pin times
the first-combination pull, which is what forces early pruning), plus
closest-combination completion on a 10×10 template with mid-sequence values.
"""

import time
import uuid

from api.v1.products import combinations as combos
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


def _ptav_for(db, tmpl, pav):
    return (
        db.query(ProductTemplateAttributeValue)
        .filter_by(product_tmpl_id=tmpl.id, product_attribute_value_id=pav.id)
        .one()
    )


def _exclude(db, owner_ptav, target_tmpl, excluded_ptavs):
    exclusion = ProductTemplateAttributeExclusion(
        company_id=owner_ptav.company_id, product_tmpl_id=target_tmpl.id
    )
    exclusion.value_ids = list(excluded_ptavs)
    owner_ptav.exclude_for.append(exclusion)
    db.flush()


def _computer(db, company_id, mode="always"):
    """The Odoo test fixture: ssd(2) × ram(3) × hdd(3) = 18 combinations."""
    tmpl = _tmpl(db, company_id)
    attr_ssd, ssd = _attr(db, company_id, "SSD", ["256", "512"], mode=mode, seq=0)
    attr_ram, ram = _attr(db, company_id, "RAM", ["8", "16", "32"], mode=mode, seq=1)
    attr_hdd, hdd = _attr(db, company_id, "HDD", ["1", "2", "4"], mode=mode, seq=2)
    _line(db, tmpl, attr_ssd, ssd, seq=0)
    _line(db, tmpl, attr_ram, ram, seq=1)
    _line(db, tmpl, attr_hdd, hdd, seq=2)
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)
    return tmpl, ssd, ram, hdd


def test_18_to_16_combination_pruning(db, fresh_company):
    tmpl, ssd, ram, hdd = _computer(db, fresh_company.id)
    assert len(list(combos.iter_possible_combinations(db, tmpl))) == 18

    # ram16 excludes hdd1 → the two (ssd*, ram16, hdd1) combinations vanish.
    ram16 = _ptav_for(db, tmpl, ram[1])
    hdd1 = _ptav_for(db, tmpl, hdd[0])
    _exclude(db, ram16, tmpl, [hdd1])
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)

    assert len(list(combos.iter_possible_combinations(db, tmpl))) == 16


def test_combination_iteration_exact_order(db, fresh_company):
    # Attribute-sequence then value-sequence (product_template.py:1042-1171).
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "A", ["a1", "a2"], seq=0)
    attr_b, vals_b = _attr(db, fresh_company.id, "B", ["b1", "b2"], seq=1)
    _line(db, tmpl, attr_a, vals_a, seq=0)
    _line(db, tmpl, attr_b, vals_b, seq=1)
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)

    a1, a2 = (_ptav_for(db, tmpl, v).id for v in vals_a)
    b1, b2 = (_ptav_for(db, tmpl, v).id for v in vals_b)

    yielded = [
        tuple(p.id for p in c) for c in combos.iter_possible_combinations(db, tmpl)
    ]
    assert yielded == [(a1, b1), (a1, b2), (a2, b1), (a2, b2)]


def test_combination_iteration_order_after_resequencing(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "A", ["a1", "a2"], seq=0)
    attr_b, vals_b = _attr(db, fresh_company.id, "B", ["b1", "b2"], seq=1)
    line_a = _line(db, tmpl, attr_a, vals_a, seq=0)
    line_b = _line(db, tmpl, attr_b, vals_b, seq=1)
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)

    # Resequence: B before A, and b2 before b1.
    db.get(ProductTemplateAttributeLine, line_a.id).sequence = 10
    db.get(ProductTemplateAttributeLine, line_b.id).sequence = 5
    db.get(ProductAttributeValue, vals_b[0].id).sequence = 9
    db.get(ProductAttributeValue, vals_b[1].id).sequence = 1
    db.commit()
    db.expire_all()
    tmpl = db.get(ProductTemplate, tmpl.id)

    a1, a2 = (_ptav_for(db, tmpl, v).id for v in vals_a)
    b1, b2 = (_ptav_for(db, tmpl, v).id for v in vals_b)

    yielded = [
        tuple(p.id for p in c) for c in combos.iter_possible_combinations(db, tmpl)
    ]
    assert yielded == [(b2, a1), (b2, a2), (b1, a1), (b1, a2)]


def test_exclusion_directionality(db, fresh_company):
    # Same-template exclusions are SYMMETRIC; cross-template (parent)
    # exclusions are DIRECTIONAL (§4.8, product_template.py:756-813).
    tmpl, ssd, ram, hdd = _computer(db, fresh_company.id)
    ram16 = _ptav_for(db, tmpl, ram[1])
    ram8 = _ptav_for(db, tmpl, ram[0])
    hdd1 = _ptav_for(db, tmpl, hdd[0])
    hdd2 = _ptav_for(db, tmpl, hdd[1])
    ssd256 = _ptav_for(db, tmpl, ssd[0])
    _exclude(db, ram16, tmpl, [hdd1])
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)
    ram16, ram8, hdd1, hdd2, ssd256 = (
        db.get(ProductTemplateAttributeValue, p.id)
        for p in (ram16, ram8, hdd1, hdd2, ssd256)
    )

    # Symmetric: the pair is impossible no matter which value "owns" the rule.
    assert not combos.is_combination_possible(db, tmpl, [ssd256, ram16, hdd1])
    assert combos.is_combination_possible(db, tmpl, [ssd256, ram16, hdd2])
    assert combos.is_combination_possible(db, tmpl, [ssd256, ram8, hdd1])

    # Cross-template: a PARENT value excluding hdd2 on this template kills
    # combinations containing hdd2 only UNDER that parent.
    parent, p_vals = _tmpl(db, fresh_company.id), None
    attr_p, p_vals = _attr(db, fresh_company.id, "Mount", ["Rack"], seq=0)
    _line(db, parent, attr_p, p_vals, seq=0)
    _regen(db, parent)
    parent = db.get(ProductTemplate, parent.id)
    rack = _ptav_for(db, parent, p_vals[0])
    hdd2 = db.get(ProductTemplateAttributeValue, hdd2.id)
    _exclude(db, rack, tmpl, [hdd2])
    db.commit()
    db.expire_all()
    tmpl = db.get(ProductTemplate, tmpl.id)
    rack = db.get(ProductTemplateAttributeValue, rack.id)
    ssd256, ram8, hdd1, hdd2 = (
        db.get(ProductTemplateAttributeValue, p.id) for p in (ssd256, ram8, hdd1, hdd2)
    )

    combination = [ssd256, ram8, hdd2]
    assert combos.is_combination_possible(db, tmpl, combination) is True  # no parent
    assert (
        combos.is_combination_possible(db, tmpl, combination, parent_combination=[rack])
        is False
    )
    # One-way: the child value does NOT exclude anything on the parent.
    assert combos.is_combination_possible(db, parent, [rack]) is True


def test_archived_template_yields_no_combinations(db, fresh_company):
    tmpl, _ssd, _ram, _hdd = _computer(db, fresh_company.id)
    tmpl.active = False
    db.commit()
    tmpl = db.get(ProductTemplate, tmpl.id)

    assert list(combos.iter_possible_combinations(db, tmpl)) == []


def test_closest_combination_drops_last_value(db, fresh_company):
    tmpl, ssd, ram, hdd = _computer(db, fresh_company.id)
    ram16 = _ptav_for(db, tmpl, ram[1])
    hdd1 = _ptav_for(db, tmpl, hdd[0])
    _exclude(db, ram16, tmpl, [hdd1])
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)
    ssd256 = _ptav_for(db, tmpl, ssd[0])
    ram8 = _ptav_for(db, tmpl, ram[0])
    ram16 = db.get(ProductTemplateAttributeValue, ram16.id)
    hdd1 = db.get(ProductTemplateAttributeValue, hdd1.id)
    hdd2 = _ptav_for(db, tmpl, hdd[1])

    # Complete a partial combination (first in sequence order wins).
    got = combos.get_closest_combination(db, tmpl, [hdd2])
    assert {p.id for p in got} == {ssd256.id, ram8.id, hdd2.id}

    # Invalid pair (hdd1 + ram16 excluded): the LAST value is dropped first,
    # so hdd1 survives and ram16 goes (product_template.py:1186-1217).
    got = combos.get_closest_combination(db, tmpl, [hdd1, ram16])
    assert {p.id for p in got} == {ssd256.id, ram8.id, hdd1.id}


def test_combination_lookup_prefers_active(db, fresh_company):
    # Both an archived AND an active variant exist for the combination →
    # the active one is returned and the combination IS possible (§5.2,
    # lookup orders active DESC).
    tmpl = _tmpl(db, fresh_company.id)
    attr_a, vals_a = _attr(db, fresh_company.id, "Color", ["Red", "Blue"])
    _line(db, tmpl, attr_a, vals_a)
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)
    red = _ptav_for(db, tmpl, vals_a[0])
    active_variant = (
        db.query(ProductVariant)
        .filter_by(product_tmpl_id=tmpl.id, combination_indices=str(red.id))
        .one()
    )

    # Plant an archived duplicate of the same combination (allowed by the
    # partial unique index — D-4).
    dup = ProductVariant(
        company_id=fresh_company.id,
        product_tmpl_id=tmpl.id,
        active=False,
        combination_indices=str(red.id),
    )
    db.add(dup)
    db.commit()
    tmpl = db.get(ProductTemplate, tmpl.id)
    red = db.get(ProductTemplateAttributeValue, red.id)
    blue = _ptav_for(db, tmpl, vals_a[1])

    got = combos.get_variant_for_combination(db, tmpl, [red])
    assert got.id == active_variant.id
    assert got.active is True
    assert combos.is_combination_possible(db, tmpl, [red]) is True

    # Over/under-defined combinations return nothing.
    assert combos.get_variant_for_combination(db, tmpl, [red, blue]) is None
    assert combos.get_variant_for_combination(db, tmpl, []) is None


def test_possible_combination_iteration_under_half_second(db, fresh_company):
    # 10 dynamic attributes × 50 values + exclusions between the first two
    # lines (test_product_attribute_value_config.py:456-510). The first
    # possible combination must be found near-instantly — brute force over
    # 50^10 dies here.
    tmpl = _tmpl(db, fresh_company.id)
    lines = []
    for i in range(10):
        attr, vals = _attr(
            db,
            fresh_company.id,
            f"att {i}",
            [f"val {j}" for j in range(50)],
            mode="dynamic",
            seq=i,
        )
        lines.append((_line(db, tmpl, attr, vals, seq=i), vals))
    _regen(db, tmpl)
    tmpl = db.get(ProductTemplate, tmpl.id)

    # line1.val0 excludes line0.val0; line0.val0 excludes line1.val1.
    l0v0 = _ptav_for(db, tmpl, lines[0][1][0])
    l1v0 = _ptav_for(db, tmpl, lines[1][1][0])
    l1v1 = _ptav_for(db, tmpl, lines[1][1][1])
    _exclude(db, l1v0, tmpl, [l0v0])
    _exclude(db, l0v0, tmpl, [l1v1])
    db.commit()
    db.expire_all()
    tmpl = db.get(ProductTemplate, tmpl.id)

    # Expected first combination: val0 everywhere except line 1 → val2.
    expected = []
    for idx, (_line_row, vals) in enumerate(lines):
        pick = vals[2] if idx == 1 else vals[0]
        expected.append(_ptav_for(db, tmpl, pick).id)

    # Warm the ORM collections once so the timed pull measures the pruning
    # algorithm, not cold lazy-load latency on a contended test DB (the pin
    # guards against brute force over 50^10, which stays hours-slow warm).
    next(combos.iter_possible_combinations(db, tmpl), None)

    started_at = time.time()
    first = next(combos.iter_possible_combinations(db, tmpl), None)
    elapsed = time.time() - started_at
    assert first is not None
    assert [p.id for p in first] == expected
    assert elapsed < 0.5

    # Closest-combination completion budget: 10×10, mid-sequence values
    # (test_product_attribute_value_config.py:554-594).
    tmpl2 = _tmpl(db, fresh_company.id)
    combination = []
    for i in range(10):
        attr, vals = _attr(
            db,
            fresh_company.id,
            f"batt {i}",
            [f"bval {j}" for j in range(10)],
            mode="dynamic",
            seq=i,
        )
        _line(db, tmpl2, attr, vals, seq=i)
        combination.append(vals[5])
    _regen(db, tmpl2)
    tmpl2 = db.get(ProductTemplate, tmpl2.id)
    wanted = [_ptav_for(db, tmpl2, v) for v in combination]

    combos.get_closest_combination(db, tmpl2, wanted)  # warm-up (same rationale)

    started_at = time.time()
    got = combos.get_closest_combination(db, tmpl2, wanted)
    elapsed = time.time() - started_at
    assert {p.id for p in got} == {p.id for p in wanted}
    assert elapsed < 0.5


# ── D-6 configurator endpoints ────────────────────────────────────────────────


def test_possible_combinations_endpoint(
    client, db, seeded_company, product_user_headers, product_admin_headers
):
    from tests.api.v1.products.test_attribute_line_endpoints import (
        _post_attribute,
        _post_template,
        _put_lines,
    )

    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [
            {
                "attribute_id": attr_a["id"],
                "value_ids": [v["id"] for v in attr_a["values"]],
            }
        ],
    )

    # Guarded by require_products_read — plain users can drive a configurator.
    resp = client.get(
        f"/products/{template['id']}/possible-combinations",
        headers=product_user_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["combinations"]) == 2
    assert all(len(c) == 1 for c in body["combinations"])

    paged = client.get(
        f"/products/{template['id']}/possible-combinations?offset=1&limit=1",
        headers=product_user_headers,
    ).json()
    assert len(paged["combinations"]) == 1
    assert paged["combinations"][0] == body["combinations"][1]
    assert paged["has_more"] is False


def test_closest_combination_endpoint(
    client, db, seeded_company, product_user_headers, product_admin_headers
):
    from tests.api.v1.products.test_attribute_line_endpoints import (
        _post_attribute,
        _post_template,
        _put_lines,
    )

    attr_a = _post_attribute(client, product_admin_headers, values=("Red", "Blue"))
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    _put_lines(
        client,
        product_admin_headers,
        template["id"],
        [
            {
                "attribute_id": attr_a["id"],
                "value_ids": [v["id"] for v in attr_a["values"]],
            }
        ],
    )
    ptavs = (
        db.query(ProductTemplateAttributeValue)
        .filter_by(product_tmpl_id=template["id"])
        .all()
    )
    blue = next(p for p in ptavs if p.product_attribute_value.name == "Blue")

    resp = client.post(
        f"/products/{template['id']}/closest-combination",
        json={"ptav_ids": [str(blue.id)]},
        headers=product_user_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["combination"] == [str(blue.id)]
