"""The Sale Order / Quotation PDF — layout rewritten to match the company's
own quotation format (sponsor info, Your Reference, Our Contact, Total,
Quotation Expiration Date, Payment Terms, an Invoice Schedule section, and
the fixed legal boilerplate / signature block)."""


def _create_order(client, headers, partner_id, **overrides):
    payload = {
        "partner_id": partner_id,
        "date_order": "2026-01-15",
        **overrides,
    }
    return client.post("/sales/orders", headers=headers, json=payload)


def _add_product_line(client, headers, order_id, *, price_unit="13800.00", qty="1"):
    return client.post(
        f"/sales/orders/{order_id}/lines",
        headers=headers,
        json={
            "description": "An exploratory study",
            "qty": qty,
            "price_unit": price_unit,
        },
    )


def test_pdf_renders_for_a_plain_quotation(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(
        client,
        sales_admin_headers,
        str(customer_partner.id),
        client_reference="Non-GLP Dog PK",
        payment_terms=30,
        validity_date="2027-01-11",
    ).json()
    _add_product_line(client, sales_admin_headers, order["id"])

    response = client.get(
        f"/sales/orders/{order['id']}/pdf", headers=sales_admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    # inline=True (the default) must not force a download — see pdf_response's
    # own comment about download managers hijacking a named attachment.
    assert "content-disposition" not in {k.lower() for k in response.headers}


def test_pdf_download_mode_sets_content_disposition(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id)).json()
    _add_product_line(client, sales_admin_headers, order["id"])

    response = client.get(
        f"/sales/orders/{order['id']}/pdf?inline=false", headers=sales_admin_headers
    )
    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["content-disposition"]


def test_pdf_renders_with_an_invoice_schedule(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    stage = invoice_schedule_stages[0]
    order = _create_order(
        client,
        sales_admin_headers,
        str(customer_partner.id),
        study_sale=True,
        invoice_schedule_lines=[
            {"stage_id": str(stage.id), "stage_name": stage.name, "percentage": "100"}
        ],
    ).json()
    _add_product_line(client, sales_admin_headers, order["id"])

    response = client.get(
        f"/sales/orders/{order['id']}/pdf", headers=sales_admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")


def test_pdf_renders_with_no_lines_or_optional_fields(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    """A bare-minimum draft order (no lines, no reference, no salesperson, no
    validity date) must still render rather than 500 on a missing field."""
    order = _create_order(client, sales_admin_headers, str(customer_partner.id)).json()

    response = client.get(
        f"/sales/orders/{order['id']}/pdf", headers=sales_admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")


def test_pdf_404s_for_an_unknown_order(client, sales_admin_headers):
    response = client.get(
        "/sales/orders/00000000-0000-0000-0000-000000000000/pdf",
        headers=sales_admin_headers,
    )
    assert response.status_code == 404


def test_pdf_context_includes_the_new_fields(
    db, seeded_company, customer_partner, seeded_sequences
):
    """Covers report_contexts.sale_order_pdf_ctx directly — Your Reference,
    Our Contact and Payment Terms used to be silently dropped from the
    PDF context even though the order carried them."""
    from api.v1.sales.report_contexts import sale_order_pdf_ctx
    from api.v1.sales.schemas import SaleOrderCreate
    from api.v1.sales.services import create_sale_order

    order = create_sale_order(
        db,
        seeded_company.id,
        SaleOrderCreate(
            partner_id=customer_partner.id,
            date_order="2026-01-15",
            client_reference="Non-GLP Dog PK",
            payment_terms=30,
        ),
    )

    ctx = sale_order_pdf_ctx(db, company_id=seeded_company.id, order_id=order.id)
    assert ctx["order"]["client_reference"] == "Non-GLP Dog PK"
    assert ctx["order"]["payment_terms"] == 30
    assert ctx["order"]["invoice_schedule_lines"] == []
