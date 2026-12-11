"""Refurnish guards — the product module is scoped to base Odoo `product`.

These assert that the sibling-addon features (matrix / margin / email templates)
and the standalone currency module are GONE: their routes 404, their columns are
absent, and the pricing engine's FX step is a no-op. Extended per refurnish phase.
"""

from tests.api.v1.products.test_combinations import _tmpl
from tests.helpers.routes import route_paths


class TestMatrixRemoved:
    def test_matrix_route_removed(
        self, client, db, seeded_company, product_user_headers
    ):
        tmpl = _tmpl(db, seeded_company.id)
        r = client.get(f"/products/{tmpl.id}/matrix", headers=product_user_headers)
        assert r.status_code == 404, r.text


class TestMarginRemoved:
    def test_margin_report_route_removed(self, client):
        # Fixed-path route: once gone it collides with GET /products/{template_id}
        # (a 422 UUID parse), so assert absence from the schema, not a status code.
        paths = route_paths(client.app)
        assert "/products/margin-report" not in paths


class TestEmailTemplatesRemoved:
    def test_email_template_routes_removed(self, client):
        paths = route_paths(client.app)
        assert not any(p.startswith("/products/email-templates") for p in paths)

    def test_email_template_table_and_column_removed(self):
        from api.v1.products.models import ProductTemplate

        assert "product_email_templates" not in ProductTemplate.metadata.tables
        assert "email_template_id" not in ProductTemplate.__table__.columns

    def test_template_response_omits_email_template_id(
        self, client, db, seeded_company, product_admin_headers
    ):
        tmpl = _tmpl(db, seeded_company.id)
        r = client.get(f"/products/{tmpl.id}", headers=product_admin_headers)
        assert r.status_code == 200, r.text
        assert "email_template_id" not in r.json()


class TestInvoiceProductLinkReinstated:
    """The one guard here that was deliberately reversed.

    `InvoiceLine.product_id` was removed with the rest of the refurnish: a
    product reference on an invoice line belongs to the `account` addon, not to
    base `product`, and nothing needed it.

    NAP-141 needs it. Draining Stock Input means a bill line has to say which
    goods it covers, and the settlement link hangs off a line that resolves to
    something countable. This asserts the properties that make it safe rather
    than asserting it away: it points at the *variant* (what stock moves and
    quants hang off, not a template that may have several), and it stays
    optional, because services and one-off charges have no product.
    """

    def test_invoice_line_references_a_variant_and_stays_optional(self):
        from api.v1.accounting.models import InvoiceLine

        column = InvoiceLine.__table__.columns.get("product_id")
        assert column is not None
        assert column.nullable
        assert {fk.column.table.name for fk in column.foreign_keys} == {
            "product_variants"
        }


class TestCurrencyModuleRemoved:
    def test_currency_routes_removed(self, client):
        paths = route_paths(client.app)
        assert not any(p.startswith("/currency") for p in paths)

    def test_currency_tables_removed(self):
        from api.v1.products.models import ProductTemplate

        tables = ProductTemplate.metadata.tables
        assert "currencies" not in tables
        assert "currency_rates" not in tables
