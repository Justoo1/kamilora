"""PROD-303c: §5.3 steps 3-4a — min_quantity is compared in the product's
DEFAULT UoM. Pin: 2000 kg does NOT trigger a "min 3 tonnes" rule; 3500 kg
does (§14).
"""

from decimal import Decimal

from api.v1.products.pricing import compute_price_rule

from ._pricing_helpers import make_item, make_pricelist, make_template, make_uom_pair


def test_min_quantity_compared_in_default_uom(db, fresh_company):
    kg, tonne = make_uom_pair(
        db, fresh_company.id, ref_name="kg", big_name="Tonne", factor12=False
    )
    # Product default UoM = Tonne; rule min_quantity = 3 (tonnes).
    tmpl, variant = make_template(db, fresh_company.id, tonne, list_price="500")
    pl = make_pricelist(db, fresh_company.id)
    rule = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        min_quantity=Decimal("3"),
        compute_price="fixed",
        fixed_price=Decimal("400"),
    )

    # 2000 kg = 2 t < 3 t → rule NOT triggered (plain list price).
    below = compute_price_rule(
        db,
        company_id=fresh_company.id,
        pricelist=pl,
        products=[variant],
        quantity=Decimal("2000"),
        uom_id=kg.id,
    )[variant.id]
    assert below[1] is None

    # 3500 kg = 3.5 t ≥ 3 t → rule triggers.
    above = compute_price_rule(
        db,
        company_id=fresh_company.id,
        pricelist=pl,
        products=[variant],
        quantity=Decimal("3500"),
        uom_id=kg.id,
    )[variant.id]
    assert above[1] == rule.id


def test_incompatible_uom_error_swallowed(db, fresh_company):
    # §5.3 step 3: an incompatible context UoM is silently ignored — the raw
    # quantity is used against min_quantity.
    units, _dozen = make_uom_pair(db, fresh_company.id)
    other_ref, _ = make_uom_pair(
        db, fresh_company.id, ref_name="Hours", big_name="Days", factor12=False
    )
    tmpl, variant = make_template(db, fresh_company.id, units)
    pl = make_pricelist(db, fresh_company.id)
    rule = make_item(
        db,
        fresh_company.id,
        pl,
        applied_on="3_global",
        min_quantity=Decimal("5"),
        compute_price="fixed",
        fixed_price=Decimal("1"),
    )

    got = compute_price_rule(
        db,
        company_id=fresh_company.id,
        pricelist=pl,
        products=[variant],
        quantity=Decimal("5"),
        uom_id=other_ref.id,  # cross-category — swallowed, raw 5 used
    )[variant.id]
    assert got[1] == rule.id
