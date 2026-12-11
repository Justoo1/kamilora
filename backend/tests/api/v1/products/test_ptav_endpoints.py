"""PROD-223 (backend gap-fill): §8.3 Configure-Variants read/update surface —
GET attribute lines with PTAVs (price_extra, ptav_active, exclusions) and the
PTAV update endpoint (price_extra/ptav_active only; lifecycle stays
engine-managed). Flipping ptav_active regenerates so dependent variants
archive/reactivate.
"""

import uuid
from decimal import Decimal

from api.v1.products.models import ProductVariant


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


def _template_with_line(client, db, headers, company_id):
    from api.v1.products.models import UoM, UoMCategory

    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    attr = _post_attribute(client, headers)
    template = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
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
    return template, attr


def test_get_attribute_lines_exposes_ptavs(
    client, db, seeded_company, product_admin_headers
):
    template, attr = _template_with_line(
        client, db, product_admin_headers, seeded_company.id
    )

    resp = client.get(
        f"/products/{template['id']}/attribute-lines", headers=product_admin_headers
    )
    assert resp.status_code == 200, resp.text
    lines = resp.json()
    assert len(lines) == 1
    assert lines[0]["attribute_id"] == attr["id"]
    assert len(lines[0]["ptavs"]) == 2
    assert all(p["ptav_active"] for p in lines[0]["ptavs"])
    assert all(p["price_extra"] is not None for p in lines[0]["ptavs"])


def test_update_ptav_price_extra_reflects_in_variant_lst_price(
    client, db, seeded_company, product_admin_headers
):
    template, _attr = _template_with_line(
        client, db, product_admin_headers, seeded_company.id
    )
    lines = client.get(
        f"/products/{template['id']}/attribute-lines", headers=product_admin_headers
    ).json()
    ptav = lines[0]["ptavs"][0]

    resp = client.put(
        f"/products/{template['id']}/attribute-values/{ptav['id']}",
        json={"price_extra": "15"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["price_extra"]) == Decimal("15")

    variant = (
        db.query(ProductVariant)
        .filter_by(product_tmpl_id=template["id"], combination_indices=ptav["id"])
        .one()
    )
    body = client.get(
        f"/products/variants/{variant.id}", headers=product_admin_headers
    ).json()
    assert Decimal(body["price_extra"]) == Decimal("15")


def test_ptav_deactivate_regenerates_variants(
    client, db, seeded_company, product_admin_headers
):
    template, _attr = _template_with_line(
        client, db, product_admin_headers, seeded_company.id
    )
    lines = client.get(
        f"/products/{template['id']}/attribute-lines", headers=product_admin_headers
    ).json()
    ptav = lines[0]["ptavs"][0]

    resp = client.put(
        f"/products/{template['id']}/attribute-values/{ptav['id']}",
        json={"ptav_active": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()

    active = (
        db.query(ProductVariant)
        .filter_by(product_tmpl_id=template["id"], active=True)
        .all()
    )
    # The deactivated value's variant is gone from the active set.
    assert len(active) == 1
    assert ptav["id"] not in (active[0].combination_indices or "")


def test_update_ptav_is_open_to_an_inventory_user(
    client, db, seeded_company, product_admin_headers, product_user_headers
):
    """Attributes are cataloguing, not configuration (NAP-218)."""
    template, _attr = _template_with_line(
        client, db, product_admin_headers, seeded_company.id
    )
    lines = client.get(
        f"/products/{template['id']}/attribute-lines", headers=product_admin_headers
    ).json()
    ptav = lines[0]["ptavs"][0]

    resp = client.put(
        f"/products/{template['id']}/attribute-values/{ptav['id']}",
        json={"price_extra": "5"},
        headers=product_user_headers,
    )
    assert resp.status_code == 200, resp.text
