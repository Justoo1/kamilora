"""PROD-209a/b: variant-level pricing computes (§4.3).

``price_extra`` = sum of the variant's PTAVs' ``price_extra``
(product.py:280-282). Variant ``lst_price`` = template ``list_price``
(uom-converted) + ``price_extra``, with an INVERSE that subtracts
``price_extra`` before writing ``list_price`` back through the template
(product.py:271-296) — distinct from the template-level alias (PROD-204b).
§5.3 step 5 (pricelists, Phase 2) relies on ``list_price + price_extra``.
"""

import uuid
from decimal import Decimal

from api.v1.products.models import (
    ProductTemplate,
    ProductTemplateAttributeValue,
    ProductVariant,
    UoM,
    UoMCategory,
)


def _ensure_uom(db, company_id):
    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


def _post_attribute(client, headers, *, values=("Red", "Blue")):
    resp = client.post(
        "/products/attributes",
        json={"name": f"Attr {uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    attr = resp.json()
    for v in values:
        client.post(
            f"/products/attributes/{attr['id']}/values",
            json={"name": v},
            headers=headers,
        )
    return client.get(f"/products/attributes/{attr['id']}", headers=headers).json()


def _priced_variant(client, db, headers, company_id):
    """A 2-variant template (list_price 100) with price_extra 10 on Red."""
    uom = _ensure_uom(db, company_id)
    attr = _post_attribute(client, headers)
    template = client.post(
        "/products",
        json={
            "name": f"Tmpl {uuid.uuid4().hex[:6]}",
            "uom_id": str(uom.id),
            "list_price": "100",
        },
        headers=headers,
    ).json()
    client.put(
        f"/products/{template['id']}/attribute-lines",
        json={
            "lines": [
                {
                    "attribute_id": attr["id"],
                    "value_ids": [v["id"] for v in attr["values"]],
                }
            ]
        },
        headers=headers,
    )
    red_ptav = next(
        p
        for p in db.query(ProductTemplateAttributeValue).filter_by(
            product_tmpl_id=template["id"]
        )
        if p.product_attribute_value.name == "Red"
    )
    red_ptav.price_extra = Decimal("10")
    db.commit()
    red_variant = (
        db.query(ProductVariant)
        .filter_by(product_tmpl_id=template["id"], combination_indices=str(red_ptav.id))
        .one()
    )
    blue_variant = (
        db.query(ProductVariant)
        .filter(
            ProductVariant.product_tmpl_id == uuid.UUID(template["id"]),
            ProductVariant.id != red_variant.id,
        )
        .one()
    )
    return template, red_variant, blue_variant


def test_variant_price_extra_sums_ptav_price_extra(
    client, db, seeded_company, product_admin_headers
):
    _template, red, blue = _priced_variant(
        client, db, product_admin_headers, seeded_company.id
    )

    red_body = client.get(
        f"/products/variants/{red.id}", headers=product_admin_headers
    ).json()
    blue_body = client.get(
        f"/products/variants/{blue.id}", headers=product_admin_headers
    ).json()

    assert Decimal(red_body["price_extra"]) == Decimal("10")
    assert Decimal(blue_body["price_extra"]) == Decimal("0")


def test_variant_lst_price_compute(client, db, seeded_company, product_admin_headers):
    _template, red, blue = _priced_variant(
        client, db, product_admin_headers, seeded_company.id
    )

    red_body = client.get(
        f"/products/variants/{red.id}", headers=product_admin_headers
    ).json()
    blue_body = client.get(
        f"/products/variants/{blue.id}", headers=product_admin_headers
    ).json()

    assert Decimal(red_body["lst_price"]) == Decimal("110")  # 100 + 10
    assert Decimal(blue_body["lst_price"]) == Decimal("100")


def test_variant_lst_price_inverse_subtracts_price_extra(
    client, db, seeded_company, product_admin_headers
):
    template, red, _blue = _priced_variant(
        client, db, product_admin_headers, seeded_company.id
    )

    # Writing lst_price=150 on the Red variant writes list_price=140 back
    # through the TEMPLATE (150 − price_extra 10).
    resp = client.put(
        f"/products/variants/{red.id}",
        json={"lst_price": "150"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()
    assert db.get(ProductTemplate, uuid.UUID(template["id"])).list_price == Decimal(
        "140"
    )

    red_body = client.get(
        f"/products/variants/{red.id}", headers=product_admin_headers
    ).json()
    assert Decimal(red_body["lst_price"]) == Decimal("150")
