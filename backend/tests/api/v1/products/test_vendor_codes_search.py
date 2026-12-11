"""Finding and naming a product by its vendors' codes (2026-11-05).

Each vendor line on a product can carry that vendor's own code. A receipt or a
vendor's catalogue carries their number, so the product search and the
Products list find a product by any vendor's code, not only under that vendor.
A product with no internal reference of our own shows its preferred vendor's
code, labelled with the vendor, so it is never taken for ours.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.partners.models import Partner, PartnerType
from api.v1.products.models import ProductSupplier, ProductTemplate, ProductVariant
from api.v1.products.services import _default_category, _default_uom


@pytest.fixture(autouse=True)
def _product_defaults(db, seeded_company):
    from api.v1.products.seed import seed_products_defaults

    seed_products_defaults(db)
    db.commit()


def _vendor(db, company_id, name):
    partner = Partner(
        company_id=company_id,
        name=f"{name} {uuid.uuid4().hex[:6]}",
        partner_type=PartnerType.company,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _product(db, company_id, *, code=None, barcode=None):
    uom = _default_uom(db, company_id)
    category = _default_category(db, company_id)
    template = ProductTemplate(
        company_id=company_id,
        name=f"Probe {uuid.uuid4().hex[:8]}",
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=category.id if category else None,
        purchase_ok=True,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id,
        product_tmpl_id=template.id,
        default_code=code,
        barcode=barcode,
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _supplier(db, variant, vendor, code, *, sequence=1):
    db.add(
        ProductSupplier(
            company_id=variant.company_id,
            partner_id=vendor.id,
            product_tmpl_id=variant.product_tmpl_id,
            product_code=code,
            price=Decimal("5"),
            min_qty=Decimal("0"),
            sequence=sequence,
        )
    )
    db.commit()


def _unique(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


def _search(client, headers, q, **params):
    resp = client.get("/products/search", headers=headers, params={"q": q, **params})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _list(client, headers, q):
    resp = client.get("/products", headers=headers, params={"q": q, "size": 50})
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


class TestFindByVendorCode:
    def test_the_picker_finds_a_product_by_any_vendors_code(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id, code=_unique("TIP"))
        code = _unique("FSH")
        _supplier(db, tips, fisher, code)

        hits = _search(client, admin_auth_headers, code)
        assert [h["variant_id"] for h in hits] == [str(tips.id)]

    def test_the_products_list_finds_by_reference_barcode_or_vendor_code(
        self, client, db, admin_auth_headers, seeded_company
    ):
        """It used to match the name only."""
        fisher = _vendor(db, seeded_company.id, "Fisher")
        reference, barcode, vendor_code = _unique("REF"), _unique("BAR"), _unique("FSH")
        tips = _product(db, seeded_company.id, code=reference, barcode=barcode)
        _supplier(db, tips, fisher, vendor_code)

        for q in (reference, barcode, vendor_code):
            ids = [row["id"] for row in _list(client, admin_auth_headers, q)]
            assert ids == [str(tips.product_tmpl_id)], q

    def test_a_percent_sign_is_searched_for_literally(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        _supplier(db, tips, fisher, _unique("FSH"))
        assert _list(client, admin_auth_headers, "%") == []


class TestNoInternalReference:
    def test_shows_the_preferred_vendors_code_labelled_with_the_vendor(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        vwr = _vendor(db, seeded_company.id, "VWR")
        tips = _product(db, seeded_company.id)  # no internal reference
        code = _unique("FSH")
        _supplier(db, tips, vwr, _unique("VWR"), sequence=2)
        _supplier(db, tips, fisher, code, sequence=1)  # ordered first
        expected = f"{fisher.name}: {code}"

        detail = client.get(
            f"/products/{tips.product_tmpl_id}", headers=admin_auth_headers
        )
        assert detail.json()["vendor_reference"] == expected
        [row] = _list(client, admin_auth_headers, code)
        assert row["vendor_reference"] == expected
        [hit] = _search(client, admin_auth_headers, code)
        assert hit["vendor_reference"] == expected

    def test_a_product_with_its_own_reference_shows_only_that(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        reference = _unique("TIP")
        tips = _product(db, seeded_company.id, code=reference)
        _supplier(db, tips, fisher, _unique("FSH"))

        [row] = _list(client, admin_auth_headers, reference)
        assert row["default_code"] == reference
        assert row["vendor_reference"] is None
        [hit] = _search(client, admin_auth_headers, reference)
        assert hit["vendor_reference"] is None
