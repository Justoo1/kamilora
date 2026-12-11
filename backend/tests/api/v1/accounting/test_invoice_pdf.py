"""The Invoice / Bill / Credit Note PDF — one endpoint and template, shaped to
match the company's own printed invoice format (Sponsor Address, P.O Number,
Study Number, Invoice Total / Total Due, and a remittance-instructions page
for customer invoices only — bills and credit notes don't need payment
instructions for money the company doesn't itself collect)."""

from tests.api.v1.accounting.conftest import make_invoice_payload


def _create_invoice(client, headers, coa, default_journals, default_partner, **extra):
    payload = make_invoice_payload(
        default_partner.id,
        default_journals["SAJ"]["id"],
        coa["4000"]["id"],
        **extra,
    )
    r = client.post("/accounting/invoices", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_pdf_renders_for_a_posted_invoice(
    client, acct_admin_headers, coa, default_journals, default_partner
):
    inv = _create_invoice(
        client,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        po_number="ATTS2409-091",
        study_number="2225-9237",
    )
    response = client.get(
        f"/accounting/invoices/{inv['id']}/pdf", headers=acct_admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    assert "content-disposition" not in {k.lower() for k in response.headers}


def test_pdf_download_mode_sets_content_disposition(
    client, acct_admin_headers, coa, default_journals, default_partner
):
    inv = _create_invoice(
        client, acct_admin_headers, coa, default_journals, default_partner
    )
    response = client.get(
        f"/accounting/invoices/{inv['id']}/pdf?inline=false", headers=acct_admin_headers
    )
    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["content-disposition"]


def test_pdf_renders_for_a_draft_invoice_with_no_po_or_study_number(
    client, acct_admin_headers, coa, default_journals, default_partner
):
    inv = _create_invoice(
        client, acct_admin_headers, coa, default_journals, default_partner
    )
    response = client.get(
        f"/accounting/invoices/{inv['id']}/pdf", headers=acct_admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")


def test_pdf_404s_for_an_unknown_invoice(client, acct_admin_headers):
    response = client.get(
        "/accounting/invoices/00000000-0000-0000-0000-000000000000/pdf",
        headers=acct_admin_headers,
    )
    assert response.status_code == 404


def test_pdf_context_carries_po_and_study_number(
    db, acct_company, coa, default_journals, default_partner
):
    """Covers report_contexts.invoice_pdf_ctx directly."""
    from api.v1.accounting.report_contexts import invoice_pdf_ctx
    from api.v1.accounting.schemas import InvoiceCreate
    from api.v1.accounting.services import create_invoice

    invoice = create_invoice(
        db,
        InvoiceCreate(
            partner_id=default_partner.id,
            journal_id=default_journals["SAJ"]["id"],
            date="2026-03-01",
            po_number="ATTS2409-091",
            study_number="2225-9237",
            lines=[
                {
                    "account_id": coa["4000"]["id"],
                    "description": "Issuance of draft report",
                    "quantity": "1",
                    "price_unit": "2650",
                }
            ],
        ),
        company_id=acct_company.id,
    )

    ctx = invoice_pdf_ctx(db, company_id=acct_company.id, invoice_id=invoice.id)
    assert ctx["invoice"]["po_number"] == "ATTS2409-091"
    assert ctx["invoice"]["study_number"] == "2225-9237"
    # Company context now carries the contact fields sales' PDF already has.
    assert "phone" in ctx["company"]
    assert "email" in ctx["company"]
    assert "website" in ctx["company"]
