"""PROD-303b: the D-7 pricing endpoint — explicit params, §5.5 fallback when
`pricelist_id` is omitted, 404s, cost-safety for maskless callers, and the
`pricelist_item_count` computed fields (§4.2/§4.3).
"""

import uuid
from decimal import Decimal

from tests.helpers.routes import route_paths

from ._pricing_helpers import make_item, make_pricelist, make_template, make_uom_pair


def _partner(db, company_id, **kw):
    from api.v1.partners.models import Partner

    partner = Partner(company_id=company_id, name=f"P {uuid.uuid4().hex[:6]}", **kw)
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def test_pricing_endpoint_shape_and_rule(
    client, db, seeded_company, product_user_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, variant = make_template(db, seeded_company.id, units, list_price="100")
    pl = make_pricelist(db, seeded_company.id, sequence=1)
    rule = make_item(
        db,
        seeded_company.id,
        pl,
        applied_on="3_global",
        compute_price="fixed",
        fixed_price=Decimal("80"),
    )

    resp = client.get(
        f"/products/pricing?product_ids={variant.id}&pricelist_id={pl.id}",
        headers=product_user_headers,  # any product reader may price (§6.1)
    )
    assert resp.status_code == 200, resp.text
    [entry] = resp.json()
    assert entry["product_id"] == str(variant.id)
    assert Decimal(entry["price"]) == Decimal("80")
    assert entry["currency"] == "USD"
    assert entry["rule_id"] == str(rule.id)


def test_pricing_resolves_pricelist_from_partner(
    client, db, seeded_company, product_user_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, variant = make_template(db, seeded_company.id, units, list_price="100")
    partner_pl = make_pricelist(db, seeded_company.id, name="Partner PL")
    make_item(
        db,
        seeded_company.id,
        partner_pl,
        applied_on="3_global",
        compute_price="fixed",
        fixed_price=Decimal("77"),
    )
    partner = _partner(db, seeded_company.id, pricelist_id=partner_pl.id)

    resp = client.get(
        f"/products/pricing?product_ids={variant.id}&partner_id={partner.id}",
        headers=product_user_headers,
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()[0]["price"]) == Decimal("77")


def test_pricing_unknown_pricelist_404(
    client, db, seeded_company, product_user_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    _tmpl, variant = make_template(db, seeded_company.id, units)

    resp = client.get(
        f"/products/pricing?product_ids={variant.id}&pricelist_id={uuid.uuid4()}",
        headers=product_user_headers,
    )
    assert resp.status_code == 404


def test_pricing_standard_price_base_works_without_read_cost(
    client, db, seeded_company, cost_blind_headers
):
    # D-13: the engine reads cost with elevated privileges — a caller who
    # can NOT read costs still gets the derived sale price.
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, variant = make_template(db, seeded_company.id, units, list_price="999")
    variant.standard_price = Decimal("40")
    db.commit()
    pl = make_pricelist(db, seeded_company.id)
    make_item(
        db,
        seeded_company.id,
        pl,
        applied_on="3_global",
        compute_price="formula",
        base="standard_price",
        price_surcharge=Decimal("10"),
    )

    resp = client.get(
        f"/products/pricing?product_ids={variant.id}&pricelist_id={pl.id}",
        headers=cost_blind_headers,
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()[0]["price"]) == Decimal("50")

    # …while the caller's variant view keeps the cost masked (D-13).
    view = client.get(
        f"/products/variants/{variant.id}", headers=cost_blind_headers
    ).json()
    assert view["standard_price"] is None


def test_pricelist_item_count_on_template_and_variant(
    client, db, seeded_company, product_admin_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, variant = make_template(db, seeded_company.id, units)
    pl = make_pricelist(db, seeded_company.id)
    make_item(
        db,
        seeded_company.id,
        pl,
        applied_on="0_product_variant",
        product_id=variant.id,
        product_tmpl_id=tmpl.id,
    )
    make_item(
        db,
        seeded_company.id,
        pl,
        applied_on="1_product",
        product_tmpl_id=tmpl.id,
    )

    template_view = client.get(
        f"/products/{tmpl.id}", headers=product_admin_headers
    ).json()
    assert template_view["pricelist_item_count"] == 2  # template + variant rules

    variant_view = client.get(
        f"/products/variants/{variant.id}", headers=product_admin_headers
    ).json()
    assert variant_view["pricelist_item_count"] == 2  # own + template-wide


def test_openapi_smoke_pricing_route(client):
    paths = route_paths(client.app)
    assert "/products/pricing" in paths
