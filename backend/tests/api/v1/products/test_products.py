"""The catalogue list's filters (NAP-216).

The Archived filter is the one worth a test. It used to send
``include_archived``, which stops HIDING archived products — so ticking a box
labelled "Archived" returned every product plus the archived ones. A filter
that adds rows instead of removing them.
"""

import uuid

import pytest

from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    UoM,
    UoMCategory,
)


@pytest.fixture
def uom(db, seeded_company):
    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


def _template(db, company_id, uom, *, name, active=True):
    row = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
        active=active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _names(resp) -> set[str]:
    assert resp.status_code == 200, resp.text
    return {r["name"] for r in resp.json()["items"]}


def _tag() -> str:
    """A token shared by one test's two products and by nothing else.

    This module's tenant is shared and grows, and the page size caps at 100 —
    reading a page of everything is how a test starts passing or failing on
    what other tests happened to create. Each test searches for its own rows.
    """
    return uuid.uuid4().hex[:8]


def test_archived_only_returns_just_the_archived_ones(
    client, product_admin_headers, db, seeded_company, uom
):
    """A filter labelled "Archived" means "show me the archived ones".

    Reverting `archived_only` in `list_product_templates` makes this fail: the
    live product comes back alongside the archived one, which is exactly the
    behaviour that made the filter look broken.
    """
    tag = _tag()
    live = _template(db, seeded_company.id, uom, name=f"Live {tag}")
    gone = _template(db, seeded_company.id, uom, name=f"Gone {tag}", active=False)

    names = _names(
        client.get(
            f"/products?archived_only=true&q={tag}&size=100",
            headers=product_admin_headers,
        )
    )

    assert gone.name in names
    # The control, and the whole point: the live one must be absent.
    assert live.name not in names


def test_include_archived_still_widens(
    client, product_admin_headers, db, seeded_company, uom
):
    """The other flag keeps its meaning — active AND archived, for the export
    case. Two different questions, which is why they stayed two flags."""
    tag = _tag()
    live = _template(db, seeded_company.id, uom, name=f"Live {tag}")
    gone = _template(db, seeded_company.id, uom, name=f"Gone {tag}", active=False)

    names = _names(
        client.get(
            f"/products?include_archived=true&q={tag}&size=100",
            headers=product_admin_headers,
        )
    )

    assert live.name in names
    assert gone.name in names


def test_the_default_list_hides_archived_products(
    client, product_admin_headers, db, seeded_company, uom
):
    """Neither flag set is the everyday case, and it must not have moved."""
    tag = _tag()
    live = _template(db, seeded_company.id, uom, name=f"Live {tag}")
    gone = _template(db, seeded_company.id, uom, name=f"Gone {tag}", active=False)

    names = _names(
        client.get(f"/products?q={tag}&size=100", headers=product_admin_headers)
    )

    assert live.name in names
    assert gone.name not in names


# ── "Everything under this category" means the subtree (NAP-220) ─────────────


def test_categ_id_returns_the_whole_subtree(
    client, product_admin_headers, db, seeded_company, uom
):
    """A parent brings its children's products with it.

    `product_count` on the category screen has always counted the subtree, and
    that is the number somebody clicks. The filter behind it matched exactly,
    so a row reading "Products: 2" opened a list of 1 — a visible arithmetic
    lie on arrival.

    Reverting `_descendant_category_ids` in `list_product_templates` makes this
    fail: the child's product disappears.
    """
    from api.v1.products.models import ProductCategory

    tag = _tag()
    parent = ProductCategory(company_id=seeded_company.id, name=f"Reagents {tag}")
    db.add(parent)
    db.flush()
    child = ProductCategory(
        company_id=seeded_company.id, name=f"Solvents {tag}", parent_id=parent.id
    )
    db.add(child)
    db.commit()

    in_parent = _template(db, seeded_company.id, uom, name=f"Buffer {tag}")
    in_parent.categ_id = parent.id
    in_child = _template(db, seeded_company.id, uom, name=f"Acetone {tag}")
    in_child.categ_id = child.id
    db.commit()

    names = _names(
        client.get(
            f"/products?categ_id={parent.id}&size=100", headers=product_admin_headers
        )
    )

    assert in_parent.name in names
    assert in_child.name in names, "a child's product must come with its parent"


def test_the_filter_agrees_with_the_count_people_click(
    client, product_admin_headers, db, seeded_company, uom
):
    """The two numbers are the same number.

    The count is the contract — it is what the screen advertises and what a
    person clicks — so the filter has to meet it rather than the other way
    round.
    """
    from api.v1.products.models import ProductCategory

    tag = _tag()
    parent = ProductCategory(company_id=seeded_company.id, name=f"Kit {tag}")
    db.add(parent)
    db.flush()
    child = ProductCategory(
        company_id=seeded_company.id, name=f"Parts {tag}", parent_id=parent.id
    )
    db.add(child)
    db.commit()

    for name, categ in ((f"A {tag}", parent), (f"B {tag}", child), (f"C {tag}", child)):
        row = _template(db, seeded_company.id, uom, name=name)
        row.categ_id = categ.id
    db.commit()

    listed = client.get(
        f"/products?categ_id={parent.id}&size=100", headers=product_admin_headers
    )
    assert listed.status_code == 200, listed.text

    # Narrowed to this test's category: the suite shares one tenant, and once
    # other tests have made more than a page of categories an unfiltered first
    # page no longer contains it.
    counted = client.get(
        f"/products/categories?q=Kit {tag}&size=100", headers=product_admin_headers
    )
    assert counted.status_code == 200, counted.text
    row = next(c for c in counted.json()["items"] if c["id"] == str(parent.id))

    assert row["product_count"] == 3
    assert len(listed.json()["items"]) == row["product_count"]


def test_another_tenants_category_returns_nothing(
    client, product_admin_headers, db, fresh_company, uom
):
    """Not their products, and not everyone's either.

    A category id from another tenant resolves to an empty subtree, so the
    filter matches nothing — rather than falling through to an unfiltered list,
    which is how a scoping bug usually shows up.
    """
    from api.v1.products.models import ProductCategory

    theirs = ProductCategory(
        company_id=fresh_company.id, name=f"Theirs {uuid.uuid4().hex[:6]}"
    )
    db.add(theirs)
    db.commit()

    mine = _template(db, seeded_company_id_of(db), uom, name=f"Mine {_tag()}")

    resp = client.get(
        f"/products?categ_id={theirs.id}&size=100", headers=product_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert mine.name not in _names(resp)


def seeded_company_id_of(db):
    """The tenant these fixtures build in."""
    from api.v1.company.models import Company

    return db.query(Company).first().id
