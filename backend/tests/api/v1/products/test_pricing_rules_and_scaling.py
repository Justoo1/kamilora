"""PROD-303c: the remaining §14 pins in one module —

- float_round 2595 case through a REAL rule (D-9);
- min/max margin clamps → 10010 / 10090;
- unit-price UoM scaling (dozen = 12 × unit; kg = tonne/1000, step 9);
- datetime windows: hour precision, both ends INCLUSIVE (§4.13);
- chained pricelists recurse; A→B→A cycle → 400 (D-8);
- template duality (Q9): a variant rule prices a single-variant template
  but never a multi-variant one;
- ordering (most specific wins; highest quantity break wins);
- no matching rule → plain list price, rule_id None.
"""

import datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.v1.products import variant_engine
from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeValue,
    ProductTemplateAttributeLine,
)
from api.v1.products.pricing import compute_price_rule

from ._pricing_helpers import (
    make_item,
    make_pricelist,
    make_template,
    make_uom_pair,
)


def _price(db, company_id, pl, product, **kw):
    return compute_price_rule(
        db, company_id=company_id, pricelist=pl, products=[product], **kw
    )[product.id]


def test_float_round_2595_through_rule(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(
        db, fresh_company.id, units, list_price="4500", currency="USD"
    )
    pl = make_pricelist(db, fresh_company.id)
    make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        compute_price="formula",
        base="list_price",
        price_discount=Decimal("42.328745867"),
        price_round=Decimal("1.00"),
    )

    price, _ = _price(db, fresh_company.id, pl, variant, quantity=Decimal("1"))
    # 4500 − 42.328745867% = 2595.206 → float_round(1.00) HALF-UP → 2595.
    assert price == Decimal("2595")


def test_margin_clamps_10010_and_10090(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(
        db, fresh_company.id, units, list_price="10000", currency="USD"
    )
    pl = make_pricelist(db, fresh_company.id)
    # 10 000 base; 50% discount → 5000; min margin +10 clamps UP to 10010.
    item = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        compute_price="formula",
        base="list_price",
        price_discount=Decimal("50"),
        price_min_margin=Decimal("10"),
        price_max_margin=Decimal("100"),
    )
    price, _ = _price(db, fresh_company.id, pl, variant, quantity=Decimal("1"))
    assert price == Decimal("10010")

    # Surcharge 500 (no discount) → 10500; max margin +90 clamps DOWN 10090.
    item.price_discount = Decimal("0")
    item.price_min_margin = Decimal("10")
    item.price_max_margin = Decimal("90")
    item.price_surcharge = Decimal("500")
    db.commit()
    price, _ = _price(db, fresh_company.id, pl, variant, quantity=Decimal("1"))
    assert price == Decimal("10090")


def test_unit_price_uom_scaling(db, fresh_company):
    units, dozen = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units, list_price="10")
    pl = make_pricelist(db, fresh_company.id)

    # Dozen price = 12 × unit price (§5.3 step 9).
    price, _ = _price(
        db, fresh_company.id, pl, variant, quantity=Decimal("1"), uom_id=dozen.id
    )
    assert price == Decimal("120")

    # kg of a tonne-priced product = tonne_price / 1000.
    kg, tonne = make_uom_pair(
        db, fresh_company.id, ref_name="kg", big_name="Tonne", factor12=False
    )
    tmpl2, variant2 = make_template(db, fresh_company.id, tonne, list_price="2000")
    price2, _ = _price(
        db, fresh_company.id, pl, variant2, quantity=Decimal("1"), uom_id=kg.id
    )
    assert price2 == Decimal("2")


def test_datetime_window_inclusive_both_ends(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units, list_price="10")
    pl = make_pricelist(db, fresh_company.id)
    start = datetime.datetime(2026, 7, 1, 9, 0, tzinfo=datetime.UTC)
    end = datetime.datetime(2026, 7, 31, 18, 0, tzinfo=datetime.UTC)
    rule = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        compute_price="fixed",
        fixed_price=Decimal("5"),
        date_start=start,
        date_end=end,
    )

    def rule_at(when):
        return _price(
            db, fresh_company.id, pl, variant, quantity=Decimal("1"), date=when
        )[1]

    assert rule_at(start) == rule.id  # start inclusive, to the hour
    assert rule_at(end) == rule.id  # end inclusive
    assert rule_at(start - datetime.timedelta(hours=1)) is None
    assert rule_at(end + datetime.timedelta(hours=1)) is None


def test_chained_pricelist_recurses(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units, list_price="100")
    base_pl = make_pricelist(db, fresh_company.id, name="Base")
    make_item(
        db,
        fresh_company.id,
        base_pl,
        applied_on="3_global",
        compute_price="formula",
        base="list_price",
        price_discount=Decimal("10"),
    )  # 90
    consumer = make_pricelist(db, fresh_company.id, name="Consumer")
    make_item(
        db,
        fresh_company.id,
        consumer,
        applied_on="3_global",
        compute_price="formula",
        base="pricelist",
        base_pricelist_id=base_pl.id,
        price_surcharge=Decimal("5"),
    )  # 90 + 5

    price, _ = _price(db, fresh_company.id, consumer, variant, quantity=Decimal("1"))
    assert price == Decimal("95")


def test_pricing_cycle_detection_400(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units)
    pl_a = make_pricelist(db, fresh_company.id, name="A")
    pl_b = make_pricelist(db, fresh_company.id, name="B")
    make_item(
        db,
        fresh_company.id,
        pl_a,
        applied_on="3_global",
        compute_price="formula",
        base="pricelist",
        base_pricelist_id=pl_b.id,
    )
    make_item(
        db,
        fresh_company.id,
        pl_b,
        applied_on="3_global",
        compute_price="formula",
        base="pricelist",
        base_pricelist_id=pl_a.id,
    )

    with pytest.raises(HTTPException) as exc:
        _price(db, fresh_company.id, pl_a, variant, quantity=Decimal("1"))
    assert exc.value.status_code == 400
    db.rollback()


def _two_variant_template(db, company_id, units):
    tmpl, first_variant = make_template(db, company_id, units, list_price="100")
    attr = ProductAttribute(
        company_id=company_id,
        name=f"A {tmpl.id.hex[:6]}",
        create_variant=CreateVariantMode.always,
    )
    db.add(attr)
    db.flush()
    values = [
        ProductAttributeValue(
            company_id=company_id, attribute_id=attr.id, name=n, sequence=i
        )
        for i, n in enumerate(("Red", "Blue"))
    ]
    db.add_all(values)
    db.flush()
    line = ProductTemplateAttributeLine(
        company_id=company_id, product_tmpl_id=tmpl.id, attribute_id=attr.id
    )
    line.values = values
    db.add(line)
    db.flush()
    variant_engine.regenerate_variants(db, tmpl)
    db.commit()
    db.refresh(tmpl)
    return tmpl


def test_pricing_template_duality(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    pl = make_pricelist(db, fresh_company.id)

    # Single-variant template: a variant-scoped rule prices the TEMPLATE.
    single_tmpl, single_variant = make_template(
        db, fresh_company.id, units, list_price="100"
    )
    rule = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="0_product_variant",
        product_id=single_variant.id,
        product_tmpl_id=single_tmpl.id,
        compute_price="fixed",
        fixed_price=Decimal("42"),
    )
    got = _price(db, fresh_company.id, pl, single_tmpl, quantity=Decimal("1"))
    assert got == (Decimal("42"), rule.id)

    # Multi-variant template: the same shape of rule does NOT price it.
    multi_tmpl = _two_variant_template(db, fresh_company.id, units)
    target = [v for v in multi_tmpl.variants if v.active][0]
    make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="0_product_variant",
        product_id=target.id,
        product_tmpl_id=multi_tmpl.id,
        compute_price="fixed",
        fixed_price=Decimal("42"),
    )
    got = _price(db, fresh_company.id, pl, multi_tmpl, quantity=Decimal("1"))
    assert got[1] is None  # falls through to plain list price


def test_pricing_ordering_most_specific_wins(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units, list_price="100")
    pl = make_pricelist(db, fresh_company.id)
    make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        compute_price="fixed",
        fixed_price=Decimal("90"),
    )
    variant_rule = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="0_product_variant",
        product_id=variant.id,
        product_tmpl_id=tmpl.id,
        compute_price="fixed",
        fixed_price=Decimal("70"),
    )

    got = _price(db, fresh_company.id, pl, variant, quantity=Decimal("1"))
    assert got == (Decimal("70"), variant_rule.id)


def test_pricing_min_quantity_highest_break_wins(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units, list_price="100")
    pl = make_pricelist(db, fresh_company.id)
    make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        min_quantity=Decimal("5"),
        compute_price="fixed",
        fixed_price=Decimal("80"),
    )
    ten_break = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        min_quantity=Decimal("10"),
        compute_price="fixed",
        fixed_price=Decimal("60"),
    )

    got = _price(db, fresh_company.id, pl, variant, quantity=Decimal("12"))
    assert got == (Decimal("60"), ten_break.id)


def test_pricing_no_rule_falls_back_to_list_price(db, fresh_company):
    units, _ = make_uom_pair(db, fresh_company.id)
    tmpl, variant = make_template(db, fresh_company.id, units, list_price="123")
    pl = make_pricelist(db, fresh_company.id)

    got = _price(db, fresh_company.id, pl, variant, quantity=Decimal("1"))
    assert got == (Decimal("123"), None)
