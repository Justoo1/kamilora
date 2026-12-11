"""PROD-211: `_select_seller` (§5.4, product.py:609-639) pins.

Order `(sequence, -min_qty, price, id)`; vendor must be active; date-window
and partner/parent filters; `min_qty` compared AFTER converting the
requested quantity into the seller's UoM (template `uom_po_id`);
variant-specific sellers only match their variant; accumulate only sellers
of the SAME vendor as the first match; return the single cheapest.
"""

import datetime
import uuid
from decimal import Decimal

from api.v1.products.models import ProductVariant, UoM, UoMCategory
from api.v1.products.services import select_seller


def _uoms(db, company_id):
    """(Units reference, Dozen bigger) in one category."""
    cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
    db.add(cat)
    db.flush()
    unit = UoM(company_id=company_id, category_id=cat.id, name="Units")
    dozen = UoM(
        company_id=company_id,
        category_id=cat.id,
        name="Dozen",
        uom_type="bigger",
        factor=Decimal(1) / Decimal(12),
    )
    db.add_all([unit, dozen])
    db.commit()
    return unit, dozen


def _partner(db, company_id, name=None, parent_id=None, is_active=True):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=company_id,
        name=name or f"Vendor {uuid.uuid4().hex[:6]}",
        parent_id=parent_id,
        is_active=is_active,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _post_template(client, db, headers, company_id, uom):
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json()


def _post_supplier(client, headers, template_id, partner_id, **fields):
    resp = client.post(
        "/products/suppliers",
        json={
            "partner_id": str(partner_id),
            "product_tmpl_id": str(template_id),
            **fields,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _select(db, company_id, template_id, **kw):
    return select_seller(db, company_id, uuid.UUID(template_id), **kw)


def test_seller_skipped_outside_date_window(
    client, db, seeded_company, product_admin_headers
):
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    vendor = _partner(db, seeded_company.id)
    expired = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        price="5",
        date_end="2026-01-01",
    )
    current = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        price="9",
        date_start="2026-01-01",
    )

    got = _select(
        db, seeded_company.id, template["id"], date=datetime.date(2026, 7, 16)
    )
    assert got is not None
    assert str(got.id) == current["id"]
    assert str(got.id) != expired["id"]


def test_seller_matches_partner_or_its_parent(
    client, db, seeded_company, product_admin_headers
):
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    parent_company = _partner(db, seeded_company.id, name="Acme Corp")
    child_contact = _partner(
        db, seeded_company.id, name="Acme Buyer", parent_id=parent_company.id
    )
    other_vendor = _partner(db, seeded_company.id)
    _post_supplier(
        client, product_admin_headers, template["id"], other_vendor.id, price="1"
    )
    keyed_on_parent = _post_supplier(
        client, product_admin_headers, template["id"], parent_company.id, price="7"
    )

    got = _select(db, seeded_company.id, template["id"], partner_id=child_contact.id)
    assert got is not None
    assert str(got.id) == keyed_on_parent["id"]

    unrelated = _partner(db, seeded_company.id, name="Stranger")
    assert (
        _select(db, seeded_company.id, template["id"], partner_id=unrelated.id) is None
    )


def test_min_qty_compared_in_seller_uom(
    client, db, seeded_company, product_admin_headers
):
    # Seller UoM = template uom_po (Units). Requesting 1 Dozen converts to
    # 12 Units BEFORE the min_qty comparison.
    unit, dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    vendor = _partner(db, seeded_company.id)
    bulk = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        min_qty="12",
        price="3",
    )

    got = _select(
        db, seeded_company.id, template["id"], quantity=Decimal("1"), uom_id=dozen.id
    )
    assert got is not None
    assert str(got.id) == bulk["id"]

    assert (
        _select(
            db,
            seeded_company.id,
            template["id"],
            quantity=Decimal("11"),
            uom_id=unit.id,
        )
        is None
    )


def test_variant_specific_seller_only_matches_variant(
    client, db, seeded_company, product_admin_headers
):
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    variant = db.query(ProductVariant).filter_by(product_tmpl_id=template["id"]).first()
    vendor = _partner(db, seeded_company.id)
    specific = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        product_id=str(variant.id),
        price="4",
    )

    got = _select(db, seeded_company.id, template["id"], variant_id=variant.id)
    assert got is not None and str(got.id) == specific["id"]

    # Without a variant, the variant-specific seller cannot match.
    assert _select(db, seeded_company.id, template["id"]) is None


def test_same_vendor_accumulation_from_first_match(
    client, db, seeded_company, product_admin_headers
):
    # The first match fixes the vendor; a CHEAPER seller of another vendor
    # further down the sequence is ignored (product.py:637-638).
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    vendor_a = _partner(db, seeded_company.id, name="Vendor A")
    vendor_b = _partner(db, seeded_company.id, name="Vendor B")
    _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor_a.id,
        sequence=1,
        price="10",
    )
    a_cheap = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor_a.id,
        sequence=3,
        price="8",
    )
    _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor_b.id,
        sequence=2,
        price="1",
    )

    got = _select(db, seeded_company.id, template["id"])
    assert got is not None
    # Cheapest WITHIN vendor A (the first match), not vendor B's 1.
    assert str(got.id) == a_cheap["id"]


def test_returns_single_cheapest_by_price(
    client, db, seeded_company, product_admin_headers
):
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    vendor = _partner(db, seeded_company.id)
    _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        sequence=1,
        price="10",
    )
    cheapest = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        sequence=2,
        price="2",
    )

    got = _select(db, seeded_company.id, template["id"])
    assert got is not None and str(got.id) == cheapest["id"]


def test_inactive_vendor_skipped(client, db, seeded_company, product_admin_headers):
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    ghost = _partner(db, seeded_company.id, is_active=False)
    _post_supplier(client, product_admin_headers, template["id"], ghost.id, price="1")

    assert _select(db, seeded_company.id, template["id"]) is None


def test_seller_endpoint_returns_selected_or_null(
    client, db, seeded_company, product_admin_headers
):
    unit, _dozen = _uoms(db, seeded_company.id)
    template = _post_template(
        client, db, product_admin_headers, seeded_company.id, unit
    )
    vendor = _partner(db, seeded_company.id)
    created = _post_supplier(
        client,
        product_admin_headers,
        template["id"],
        vendor.id,
        price="6",
        min_qty="10",
    )

    resp = client.get(
        f"/products/{template['id']}/seller?quantity=10",
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == created["id"]

    # Below the vendor's quantity break → no seller.
    none_resp = client.get(
        f"/products/{template['id']}/seller?quantity=1",
        headers=product_admin_headers,
    )
    assert none_resp.status_code == 200
    assert none_resp.json() is None
