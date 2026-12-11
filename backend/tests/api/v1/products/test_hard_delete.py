"""DELETE /products/{id}?hard=true — permanent delete, blocked (409) when the
product is referenced elsewhere (D-5 registry). Archive (no flag) stays soft."""

import uuid
from datetime import date

from api.v1.partners.models import Partner
from api.v1.products.models import ProductTemplate, ProductVariant, UoM, UoMCategory
from api.v1.sales.models import SaleOrder, SaleOrderLine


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


def _tmpl(db, company_id):
    uom = _uom(db, company_id)
    t = ProductTemplate(
        company_id=company_id,
        name=f"Del {uuid.uuid4().hex[:8]}",
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(t)
    db.flush()
    v = ProductVariant(
        company_id=company_id, product_tmpl_id=t.id, combination_indices=""
    )
    db.add(v)
    db.commit()
    db.refresh(t)
    db.refresh(v)
    return t, v


def test_hard_delete_unreferenced_removes_row(
    client, db, seeded_company, product_admin_headers
):
    t, _v = _tmpl(db, seeded_company.id)
    r = client.delete(f"/products/{t.id}?hard=true", headers=product_admin_headers)
    assert r.status_code == 204, r.text
    assert (
        client.get(f"/products/{t.id}", headers=product_admin_headers).status_code
        == 404
    )
    # API used a separate session; drop this session's identity-map cache and
    # re-query fresh so we see the committed delete.
    tid = t.id
    db.expunge_all()
    assert db.query(ProductTemplate).filter_by(id=tid).first() is None


def test_hard_delete_referenced_409(client, db, seeded_company, product_admin_headers):
    t, v = _tmpl(db, seeded_company.id)
    partner = Partner(company_id=seeded_company.id, name="Ref Co")
    db.add(partner)
    db.flush()
    order = SaleOrder(
        company_id=seeded_company.id, partner_id=partner.id, date_order=date(2026, 1, 1)
    )
    db.add(order)
    db.flush()
    db.add(
        SaleOrderLine(
            company_id=seeded_company.id,
            order_id=order.id,
            product_id=v.id,
            description="ref",
        )
    )
    db.commit()

    r = client.delete(f"/products/{t.id}?hard=true", headers=product_admin_headers)
    assert r.status_code == 409, r.text
    assert db.get(ProductTemplate, t.id) is not None  # still there


def test_archive_without_hard_flag_soft_archives(
    client, db, seeded_company, product_admin_headers
):
    t, v = _tmpl(db, seeded_company.id)
    r = client.delete(f"/products/{t.id}", headers=product_admin_headers)
    assert r.status_code == 204, r.text
    db.expire_all()
    row = db.get(ProductTemplate, t.id)
    assert row is not None and row.active is False
    assert db.get(ProductVariant, v.id).active is False


def test_refusal_says_what_holds_the_product(
    client, db, seeded_company, product_admin_headers
):
    """The 409 names what is holding the product, counted as documents — two
    lines on one order is one sales order — and carries a code the screen can
    offer Archive on, instead of a bare "referenced elsewhere"."""
    t, v = _tmpl(db, seeded_company.id)
    partner = Partner(company_id=seeded_company.id, name="Ref Co")
    db.add(partner)
    db.flush()
    order = SaleOrder(
        company_id=seeded_company.id, partner_id=partner.id, date_order=date(2026, 1, 1)
    )
    db.add(order)
    db.flush()
    for desc in ("first", "second"):
        db.add(
            SaleOrderLine(
                company_id=seeded_company.id,
                order_id=order.id,
                product_id=v.id,
                description=desc,
            )
        )
    db.commit()

    r = client.delete(f"/products/{t.id}?hard=true", headers=product_admin_headers)

    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "product_referenced"
    assert body["details"]["references"] == [{"what": "sales order", "count": 1}]
    assert t.name in body["message"]
    assert "1 sales order" in body["message"]
    assert "Archive it instead" in body["message"]
