"""GET /products sort by type / category (by name) / cost (variant proxy).

Products are created in the shared seeded_company with a unique name prefix and
isolated via the ``q`` filter, so we can assert their RELATIVE order."""

import uuid
from decimal import Decimal

from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductType,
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


def _cat(db, company_id, complete_name):
    c = ProductCategory(
        company_id=company_id, name=complete_name, complete_name=complete_name
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _prod(db, company_id, prefix, suffix, *, ptype, categ_id, cost):
    uom = _uom(db, company_id)
    t = ProductTemplate(
        company_id=company_id,
        name=f"{prefix}-{suffix}",
        type=ptype,
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=categ_id,
    )
    db.add(t)
    db.flush()
    db.add(
        ProductVariant(
            company_id=company_id,
            product_tmpl_id=t.id,
            combination_indices="",
            standard_price=Decimal(str(cost)),
        )
    )
    db.commit()
    db.refresh(t)
    return t


def _names(client, headers, *, q, sort):
    r = client.get(f"/products?q={q}&sort={sort}&size=100", headers=headers)
    assert r.status_code == 200, r.text
    return [row["name"] for row in r.json()["items"]]


def test_sort_by_type(client, db, seeded_company, product_admin_headers):
    # Names are chosen so a plain NAME sort (the old fallback) would NOT produce
    # the type order — the service row is named to sort first alphabetically.
    p = f"ST{uuid.uuid4().hex[:6]}"
    _prod(
        db,
        seeded_company.id,
        p,
        "a-svc",
        ptype=ProductType.service,
        categ_id=None,
        cost=1,
    )
    _prod(
        db,
        seeded_company.id,
        p,
        "b-con",
        ptype=ProductType.consu,
        categ_id=None,
        cost=1,
    )
    _prod(
        db,
        seeded_company.id,
        p,
        "c-con",
        ptype=ProductType.consu,
        categ_id=None,
        cost=1,
    )

    # consu before service; secondary sort is name.
    asc = _names(client, product_admin_headers, q=p, sort="type")
    assert asc == [f"{p}-b-con", f"{p}-c-con", f"{p}-a-svc"]
    desc = _names(client, product_admin_headers, q=p, sort="-type")
    assert desc[0] == f"{p}-a-svc"


def test_sort_by_category_name(client, db, seeded_company, product_admin_headers):
    # Product NAME order is the inverse of CATEGORY order, so this only passes
    # when the sort is genuinely by category name.
    p = f"SC{uuid.uuid4().hex[:6]}"
    zeta = _cat(db, seeded_company.id, f"Zeta {p}")
    alpha = _cat(db, seeded_company.id, f"Alpha {p}")
    _prod(
        db, seeded_company.id, p, "a", ptype=ProductType.consu, categ_id=zeta.id, cost=1
    )
    _prod(
        db,
        seeded_company.id,
        p,
        "z",
        ptype=ProductType.consu,
        categ_id=alpha.id,
        cost=1,
    )

    # Alpha category before Zeta → the "z"-named product (Alpha) comes first.
    asc = _names(client, product_admin_headers, q=p, sort="category")
    assert asc == [f"{p}-z", f"{p}-a"]
    desc = _names(client, product_admin_headers, q=p, sort="-category")
    assert desc == [f"{p}-a", f"{p}-z"]


def test_sort_by_cost(client, db, seeded_company, product_admin_headers):
    p = f"SP{uuid.uuid4().hex[:6]}"
    _prod(
        db,
        seeded_company.id,
        p,
        "mid",
        ptype=ProductType.consu,
        categ_id=None,
        cost=200,
    )
    _prod(
        db,
        seeded_company.id,
        p,
        "low",
        ptype=ProductType.consu,
        categ_id=None,
        cost=100,
    )
    _prod(
        db, seeded_company.id, p, "hi", ptype=ProductType.consu, categ_id=None, cost=300
    )

    asc = _names(client, product_admin_headers, q=p, sort="cost")
    assert asc == [f"{p}-low", f"{p}-mid", f"{p}-hi"]
    desc = _names(client, product_admin_headers, q=p, sort="-cost")
    assert desc == [f"{p}-hi", f"{p}-mid", f"{p}-low"]
