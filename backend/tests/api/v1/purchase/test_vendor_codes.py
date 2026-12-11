"""What the vendor calls a product, on the RFQ/PO they receive (2026-11-05).

A product keeps one internal reference of our own; each vendor line on it can
carry that vendor's own code. Anything addressed to a vendor uses that
vendor's code: a PO line stores it (`vendor_code`) and the printed RFQ/PO
shows it in its own column. While the RFQ is a draft the code follows the
product; Send or Confirm fixes it. Our internal reference never stands in
for it.
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from api.v1.partners.models import Partner, PartnerType
from api.v1.products.models import ProductSupplier, ProductTemplate, ProductVariant
from api.v1.products.services import _default_category, _default_uom
from api.v1.purchase.report_contexts import purchase_order_pdf_ctx
from core.report_engine import _env


@pytest.fixture(autouse=True)
def _product_defaults(db, seeded_company):
    """Units of measure and the default category, which products need."""
    from api.v1.products.seed import seed_products_defaults

    seed_products_defaults(db)
    db.commit()


def _vendor(db, company_id, name="Vendor"):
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


def _product(db, company_id, *, code=None, name="Pipette tips"):
    uom = _default_uom(db, company_id)
    category = _default_category(db, company_id)
    template = ProductTemplate(
        company_id=company_id,
        name=f"{name} {uuid.uuid4().hex[:6]}",
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=category.id if category else None,
        purchase_ok=True,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=template.id, default_code=code
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _supplier(db, variant, vendor, code, *, sequence=1, variant_only=False):
    row = ProductSupplier(
        company_id=variant.company_id,
        partner_id=vendor.id,
        product_tmpl_id=variant.product_tmpl_id,
        product_id=variant.id if variant_only else None,
        product_code=code,
        price=Decimal("5"),
        min_qty=Decimal("0"),
        sequence=sequence,
    )
    db.add(row)
    db.commit()
    return row


def _order(client, headers, vendor, variant, **extra):
    resp = client.post(
        "/purchase/orders",
        headers=headers,
        json={
            "vendor_id": str(vendor.id),
            "date_order": "2026-02-01",
            "lines": [
                {
                    "product_id": str(variant.id),
                    "description": "Tips",
                    "product_qty": "2",
                    "price_unit": "5",
                    **extra,
                }
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _code(order):
    [line] = order["lines"]
    return line["vendor_code"]


class TestTheLineCarriesTheVendorsCode:
    def test_each_vendor_gets_its_own_code_for_the_same_product(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        vwr = _vendor(db, seeded_company.id, "VWR")
        tips = _product(db, seeded_company.id, code="TIP-200")
        _supplier(db, tips, fisher, "FSH-1000")
        _supplier(db, tips, vwr, "VWR-77")

        assert _code(_order(client, admin_auth_headers, fisher, tips)) == "FSH-1000"
        assert _code(_order(client, admin_auth_headers, vwr, tips)) == "VWR-77"

    def test_our_internal_reference_is_never_taken_for_the_vendors_code(
        self, client, db, admin_auth_headers, seeded_company
    ):
        acme = _vendor(db, seeded_company.id, "Acme")
        tips = _product(db, seeded_company.id, code="TIP-200")
        _supplier(db, tips, acme, None)  # a vendor line with no code of theirs

        assert _code(_order(client, admin_auth_headers, acme, tips)) is None

    def test_a_variants_own_line_comes_before_the_products(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        _supplier(db, tips, fisher, "FSH-GENERIC")
        _supplier(db, tips, fisher, "FSH-THIS-SIZE", variant_only=True)

        assert (
            _code(_order(client, admin_auth_headers, fisher, tips)) == "FSH-THIS-SIZE"
        )

    def test_changing_a_draft_rfqs_vendor_changes_its_codes(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        vwr = _vendor(db, seeded_company.id, "VWR")
        tips = _product(db, seeded_company.id)
        _supplier(db, tips, fisher, "FSH-1000")
        _supplier(db, tips, vwr, "VWR-77")
        order = _order(client, admin_auth_headers, fisher, tips)

        resp = client.patch(
            f"/purchase/orders/{order['id']}",
            headers=admin_auth_headers,
            json={"vendor_id": str(vwr.id)},
        )
        assert resp.status_code == 200, resp.text
        assert _code(resp.json()) == "VWR-77"

    def test_changing_a_lines_product_changes_its_code(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        gloves = _product(db, seeded_company.id, name="Gloves")
        _supplier(db, tips, fisher, "FSH-1000")
        _supplier(db, gloves, fisher, "FSH-GLV")
        order = _order(client, admin_auth_headers, fisher, tips)
        [line] = order["lines"]

        resp = client.patch(
            f"/purchase/orders/{order['id']}/lines/{line['id']}",
            headers=admin_auth_headers,
            json={
                "product_id": str(gloves.id),
                "description": "Gloves",
                "product_qty": "2",
                "price_unit": "5",
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["line"]["vendor_code"] == "FSH-GLV"


def _printed(db, company_id, order_id) -> str:
    ctx = purchase_order_pdf_ctx(
        db, company_id=company_id, order_id=uuid.UUID(order_id)
    )
    return _env.get_template("purchase/purchase_order.html").render(**ctx)


def _get(client, headers, order):
    resp = client.get(f"/purchase/orders/{order['id']}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _act(client, headers, order, action):
    resp = client.post(f"/purchase/orders/{order['id']}/{action}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestADraftFollowsTheProductUntilSent:
    """While an RFQ is a draft its lines show the product's current vendor
    code; Send or Confirm fixes the code the vendor got."""

    def test_a_code_added_to_the_product_later_reaches_a_draft(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        row = _supplier(db, tips, fisher, None)  # no code yet
        order = _order(client, admin_auth_headers, fisher, tips)
        assert _code(order) is None

        row.product_code = "FSH-1000"
        db.commit()
        assert _code(_get(client, admin_auth_headers, order)) == "FSH-1000"
        assert "FSH-1000" in _printed(db, seeded_company.id, order["id"])

    def test_a_sent_rfq_keeps_the_code_it_was_sent_with(
        self, client, db, admin_auth_headers, seeded_company
    ):
        """A reprint shows what the vendor got, whatever the product says now."""
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        row = _supplier(db, tips, fisher, None)
        order = _order(client, admin_auth_headers, fisher, tips)
        row.product_code = "FSH-1000"
        db.commit()
        assert _code(_act(client, admin_auth_headers, order, "send")) == "FSH-1000"

        row.product_code = "FSH-2000"
        db.commit()
        assert _code(_get(client, admin_auth_headers, order)) == "FSH-1000"
        html = _printed(db, seeded_company.id, order["id"])
        assert "FSH-1000" in html and "FSH-2000" not in html

    def test_confirming_a_draft_keeps_the_code_it_showed(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        row = _supplier(db, tips, fisher, None)
        order = _order(client, admin_auth_headers, fisher, tips)
        row.product_code = "FSH-1000"
        db.commit()
        assert _code(_act(client, admin_auth_headers, order, "confirm")) == "FSH-1000"

        row.product_code = "FSH-2000"
        db.commit()
        assert _code(_get(client, admin_auth_headers, order)) == "FSH-1000"

    def test_a_draft_keeps_a_code_the_product_does_not_have(
        self, client, db, admin_auth_headers, seeded_company
    ):
        """A code typed on a Supply request, for a vendor with none on the
        product, stays on the draft."""
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id)
        order = _order(client, admin_auth_headers, fisher, tips, vendor_code="TYPED-7")
        assert _code(_get(client, admin_auth_headers, order)) == "TYPED-7"


class TestThePrintedOrder:
    def test_shows_the_vendors_code_in_its_own_column(
        self, client, db, admin_auth_headers, seeded_company
    ):
        fisher = _vendor(db, seeded_company.id, "Fisher")
        tips = _product(db, seeded_company.id, code="TIP-200")
        _supplier(db, tips, fisher, "FSH-1000")
        order = _order(client, admin_auth_headers, fisher, tips)

        html = _printed(db, seeded_company.id, order["id"])
        assert "Vendor Code" in html
        assert "FSH-1000" in html
        assert "TIP-200" not in html  # our own reference is not what they need

    def test_an_order_with_no_vendor_codes_prints_without_the_column(
        self, client, db, admin_auth_headers, seeded_company
    ):
        acme = _vendor(db, seeded_company.id, "Acme")
        tips = _product(db, seeded_company.id)
        order = _order(client, admin_auth_headers, acme, tips)

        assert "Vendor Code" not in _printed(db, seeded_company.id, order["id"])


class TestSupplyOrderingRfqLines:
    """`supply_ordering/purchase_link.py::_line_for`: the request's code goes on
    the RFQ as the vendor's code when it is one."""

    def _req(self, product_code, default_code):
        product = SimpleNamespace(
            template=SimpleNamespace(uom_po_id=None, name="Tips"),
            default_code=default_code,
        )
        return SimpleNamespace(
            product=product,
            product_id=uuid.uuid4(),
            product_code=product_code,
            name="SR/0001",
            unit_price=Decimal("5"),
            quantity=Decimal("2"),
            qty_from_stock=Decimal("0"),
            stock_only=False,
        )

    def _line(self, req, monkeypatch):
        from api.v1.supply_ordering import purchase_link, services

        monkeypatch.setattr(services, "_product_name", lambda product: "Tips")
        return purchase_link._line_for(req)

    def test_a_code_typed_on_the_request_goes_on_the_rfq(self, monkeypatch):
        line = self._line(self._req("FSH-1000", "TIP-200"), monkeypatch)
        assert line.vendor_code == "FSH-1000"

    def test_our_own_reference_on_the_request_is_not_sent_as_theirs(self, monkeypatch):
        line = self._line(self._req("TIP-200", "TIP-200"), monkeypatch)
        assert line.vendor_code is None
