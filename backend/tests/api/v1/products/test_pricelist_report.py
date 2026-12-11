"""PROD-305: the D-20 pricelist report — grid structure, defaults, quantity
normalization (server-side port-hardening of the JS-only MAX_QTY affordance),
per-variant sub-rows, no-partner pricing, tenant scoping, read guard.
"""

import uuid
from decimal import Decimal

from api.v1.products import variant_engine
from api.v1.products.models import (
    CreateVariantMode,
    ProductAttribute,
    ProductAttributeValue,
    ProductTemplateAttributeLine,
)
from tests.helpers.routes import route_paths

from ._pricing_helpers import make_item, make_pricelist, make_template, make_uom_pair


def _report(client, headers, expect=200, **params):
    query = "&".join(
        f"{key}={value}"
        for key, values in params.items()
        for value in (values if isinstance(values, list) else [values])
    )
    resp = client.get(
        f"/products/pricelists/report{'?' + query if query else ''}", headers=headers
    )
    assert resp.status_code == expect, resp.text
    return resp.json()


def test_report_defaults_and_grid(client, db, seeded_company, pricelist_user_headers):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, _variant = make_template(db, seeded_company.id, units, list_price="100")
    not_saleable, _ = make_template(
        db, seeded_company.id, units, list_price="50", sale_ok=False
    )
    first = make_pricelist(db, seeded_company.id, name="First", sequence=1)
    make_pricelist(db, seeded_company.id, name="Second", sequence=99)

    body = _report(client, pricelist_user_headers)
    # Default pricelist = first by sequence; default quantities = [1].
    assert body["pricelist"]["id"] == str(first.id)
    assert body["columns"] == [1]
    row_ids = [row["product_tmpl_id"] for row in body["rows"]]
    assert str(tmpl.id) in row_ids
    assert str(not_saleable.id) not in row_ids  # sale_ok only by default


def test_quantities_normalized_positive_deduped_sorted_max5(
    client, db, seeded_company, pricelist_user_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, _v = make_template(db, seeded_company.id, units)
    make_pricelist(db, seeded_company.id, sequence=1)

    body = _report(
        client,
        pricelist_user_headers,
        product_ids=str(tmpl.id),
        quantities=[5, 1, 5, 3, 0, -2],
    )
    assert body["columns"] == [1, 3, 5]  # positive, deduped, sorted

    _report(
        client,
        pricelist_user_headers,
        expect=422,
        product_ids=str(tmpl.id),
        quantities=[1, 2, 3, 4, 5, 6],
    )


def test_multi_variant_template_has_subrows(
    client, db, seeded_company, pricelist_user_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, _first = make_template(db, seeded_company.id, units, list_price="100")
    attr = ProductAttribute(
        company_id=seeded_company.id,
        name=f"A {uuid.uuid4().hex[:6]}",
        create_variant=CreateVariantMode.always,
    )
    db.add(attr)
    db.flush()
    values = [
        ProductAttributeValue(
            company_id=seeded_company.id, attribute_id=attr.id, name=n, sequence=i
        )
        for i, n in enumerate(("Red", "Blue"))
    ]
    db.add_all(values)
    db.flush()
    line = ProductTemplateAttributeLine(
        company_id=seeded_company.id, product_tmpl_id=tmpl.id, attribute_id=attr.id
    )
    line.values = values
    db.add(line)
    db.flush()
    variant_engine.regenerate_variants(db, tmpl)
    db.commit()
    make_pricelist(db, seeded_company.id, sequence=1)

    body = _report(client, pricelist_user_headers, product_ids=str(tmpl.id))
    kinds = [row["kind"] for row in body["rows"]]
    assert kinds == ["template", "variant", "variant"]
    names = {row["name"] for row in body["rows"] if row["kind"] == "variant"}
    assert names == {"Red", "Blue"}


def test_prices_in_pricelist_currency_and_no_partner(
    client, db, seeded_company, pricelist_user_headers
):
    units, _ = make_uom_pair(db, seeded_company.id)
    tmpl, _v = make_template(db, seeded_company.id, units, list_price="100")
    code = f"Z{uuid.uuid4().hex[:2].upper()}"
    pl = make_pricelist(db, seeded_company.id, currency=code)
    make_item(
        db,
        seeded_company.id,
        pl,
        applied_on="3_global",
        compute_price="formula",
        base="list_price",
    )

    body = _report(
        client,
        pricelist_user_headers,
        pricelist_id=str(pl.id),
        product_ids=str(tmpl.id),
        quantities=[1],
    )
    assert body["pricelist"]["currency"] == code
    # Single-currency: the pricelist currency is echoed but no FX is applied.
    assert Decimal(body["rows"][0]["prices"][0]) == Decimal("100")


def test_cross_tenant_report_scoped(
    client, db, fresh_company, seeded_company, pricelist_user_headers
):
    units, _ = make_uom_pair(db, fresh_company.id)
    foreign_tmpl, _v = make_template(db, fresh_company.id, units)
    make_pricelist(db, seeded_company.id, sequence=1)

    body = _report(client, pricelist_user_headers)
    assert str(foreign_tmpl.id) not in [r["product_tmpl_id"] for r in body["rows"]]

    foreign_pl = make_pricelist(db, fresh_company.id)
    _report(client, pricelist_user_headers, expect=404, pricelist_id=str(foreign_pl.id))


def test_report_readable_by_product_user(
    client, db, seeded_company, product_user_headers
):
    # Pricelists merged into the products app: a Product User (read) can now pull
    # the report — no separate product_pricelists group required. Needs its own
    # pricelist (not just relying on another test having created one first) —
    # the no-pricelist_id path 404s on "No pricelist available" otherwise, and
    # seeded_company's contents are order-dependent across the shared session DB.
    make_pricelist(db, seeded_company.id)

    resp = client.get("/products/pricelists/report", headers=product_user_headers)
    assert resp.status_code == 200


def test_openapi_smoke_report_route(client):
    paths = route_paths(client.app)
    assert "/products/pricelists/report" in paths
