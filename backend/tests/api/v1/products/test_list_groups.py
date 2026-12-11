"""The grouped product list: headings counted on the server, rows paged per group.

Grouping used to fetch the whole catalogue — every page of it — and bucket the
products in the browser, so "Group by Category" on a large catalogue was the
slowest thing the list could do. Now `/products/groups` returns each heading
and its count, and the rows under a heading are paged through the ordinary
list endpoint with `group_by` + `group_key`.

The property worth pinning is that the two agree: a heading reading "(3)" must
open onto three products, by the same filters, or the count is a lie on
arrival.

The tenant is shared and never rolled back, so every test narrows to its own
products with a run token in the name.
"""

import uuid

from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductType,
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


def _category(db, company_id, name):
    cat = ProductCategory(company_id=company_id, name=name, complete_name=name)
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


def _product(db, company_id, token, *, categ=None, type=ProductType.consu):
    uom = _uom(db, company_id)
    t = ProductTemplate(
        company_id=company_id,
        name=f"GRP {token} {uuid.uuid4().hex[:6]}",
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=categ.id if categ else None,
        type=type,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _get(client, headers, url):
    resp = client.get(url, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_headings_count_each_category_under_the_filters(
    client, db, seeded_company, product_admin_headers
):
    token = uuid.uuid4().hex[:8]
    reagents = _category(db, seeded_company.id, f"Reagents {token}")
    glass = _category(db, seeded_company.id, f"Glassware {token}")
    for _ in range(3):
        _product(db, seeded_company.id, token, categ=reagents)
    _product(db, seeded_company.id, token, categ=glass)
    _product(db, seeded_company.id, token)  # no category at all

    groups = _get(
        client,
        product_admin_headers,
        f"/products/groups?by=category&q={token}",
    )

    counts = {g["label"]: g["count"] for g in groups}
    assert counts == {
        f"Glassware {token}": 1,
        f"Reagents {token}": 3,
        "Uncategorized": 1,
    }
    # Ordered by heading, so the grouped list reads alphabetically.
    assert [g["label"] for g in groups] == sorted(counts, key=str.lower)
    assert {g["key"] for g in groups} >= {str(reagents.id), "none"}


def test_a_heading_opens_onto_the_products_it_counted_a_page_at_a_time(
    client, db, seeded_company, product_admin_headers
):
    token = uuid.uuid4().hex[:8]
    reagents = _category(db, seeded_company.id, f"Reagents {token}")
    made = {
        str(_product(db, seeded_company.id, token, categ=reagents).id) for _ in range(5)
    }
    _product(db, seeded_company.id, token)  # elsewhere; must not appear

    base = f"/products?group_by=category&group_key={reagents.id}&q={token}&size=2"
    pages = [_get(client, product_admin_headers, f"{base}&page={n}") for n in (1, 2, 3)]

    assert [p["total"] for p in pages] == [5, 5, 5]
    assert [len(p["items"]) for p in pages] == [2, 2, 1]
    seen = [row["id"] for p in pages for row in p["items"]]
    assert set(seen) == made and len(seen) == 5


def test_the_uncategorized_heading_is_a_key_like_any_other(
    client, db, seeded_company, product_admin_headers
):
    token = uuid.uuid4().hex[:8]
    loose = _product(db, seeded_company.id, token)
    _product(
        db, seeded_company.id, token, categ=_category(db, seeded_company.id, token)
    )

    page = _get(
        client,
        product_admin_headers,
        f"/products?group_by=category&group_key=none&q={token}",
    )

    assert [row["id"] for row in page["items"]] == [str(loose.id)]


def test_grouping_by_type(client, db, seeded_company, product_admin_headers):
    token = uuid.uuid4().hex[:8]
    _product(db, seeded_company.id, token, type=ProductType.consu)
    _product(db, seeded_company.id, token, type=ProductType.consu)
    service = _product(db, seeded_company.id, token, type=ProductType.service)

    groups = _get(client, product_admin_headers, f"/products/groups?by=type&q={token}")
    rows = _get(
        client,
        product_admin_headers,
        f"/products?group_by=type&group_key=service&q={token}",
    )

    assert {g["key"]: g["count"] for g in groups} == {"consu": 2, "service": 1}
    assert [row["id"] for row in rows["items"]] == [str(service.id)]


def test_a_key_that_is_not_a_group_matches_nothing(
    client, db, seeded_company, product_admin_headers
):
    """Rather than failing the list, or — worse — ignoring the key and
    returning every product under the wrong heading."""
    token = uuid.uuid4().hex[:8]
    _product(db, seeded_company.id, token)

    for key in ("not-a-uuid", str(uuid.uuid4())):
        page = _get(
            client,
            product_admin_headers,
            f"/products?group_by=category&group_key={key}&q={token}",
        )
        assert page["total"] == 0


def test_another_tenants_categories_are_not_headings(
    client, db, seeded_company, fresh_company, product_admin_headers
):
    token = uuid.uuid4().hex[:8]
    theirs = _category(db, fresh_company.id, f"Theirs {token}")
    _product(db, fresh_company.id, token, categ=theirs)

    groups = _get(
        client, product_admin_headers, f"/products/groups?by=category&q={token}"
    )

    assert groups == []
