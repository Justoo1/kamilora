"""GET /products list-endpoint filters (group/filter UX backing).

Covers the `purchase_ok` filter added for the Odoo-style Filters dropdown
(Can be Purchased). `sale_ok`/`type`/`include_archived` are exercised elsewhere.
"""

import uuid

from api.v1.products.models import ProductTemplate, UoM, UoMCategory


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


def _mk(db, company_id, *, purchase_ok=True, token=""):
    uom = _uom(db, company_id)
    t = ProductTemplate(
        company_id=company_id,
        name=f"PF {token}{uuid.uuid4().hex[:8]}",
        uom_id=uom.id,
        uom_po_id=uom.id,
        purchase_ok=purchase_ok,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _ids(resp):
    assert resp.status_code == 200, resp.text
    return {row["id"] for row in resp.json()["items"]}


def test_list_filter_purchase_ok(client, db, seeded_company, product_admin_headers):
    # Both products carry one run token so the query can be narrowed to just
    # them. Without it this asserted against page 1 of every product in the
    # shared test tenant, and silently began failing once that tenant grew past
    # the page size — a truncated list, not a broken filter.
    token = f"{uuid.uuid4().hex[:8]}-"
    buyable = _mk(db, seeded_company.id, purchase_ok=True, token=token)
    not_buyable = _mk(db, seeded_company.id, purchase_ok=False, token=token)

    only_true = _ids(
        client.get(
            f"/products?purchase_ok=true&q={token}&size=100",
            headers=product_admin_headers,
        )
    )
    assert str(buyable.id) in only_true
    assert str(not_buyable.id) not in only_true

    only_false = _ids(
        client.get(
            f"/products?purchase_ok=false&q={token}&size=100",
            headers=product_admin_headers,
        )
    )
    assert str(not_buyable.id) in only_false
    assert str(buyable.id) not in only_false
