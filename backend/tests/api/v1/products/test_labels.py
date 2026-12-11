"""PROD print — product label / barcode PDF reports (Odoo `product` report_*label
/ report_*barcode ports). Symbology by barcode length (EAN13/EAN8/Code128);
endpoint returns a real PDF for both kinds × both formats (A4 grid, QL-800)."""

import uuid
from decimal import Decimal

from api.v1.products.models import ProductTemplate, ProductVariant, UoM, UoMCategory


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


def _tmpl(db, company_id, *, barcode="__auto__", price="12.50", n_variants=1):
    uom = _uom(db, company_id)
    # Barcodes are unique per tenant (uq_variant_barcode_per_tenant); the shared
    # seeded_company is reused across tests, so auto-generate a unique one.
    bc = f"BC{uuid.uuid4().hex[:10].upper()}" if barcode == "__auto__" else barcode
    t = ProductTemplate(
        company_id=company_id,
        name=f"Label {uuid.uuid4().hex[:8]}",
        uom_id=uom.id,
        uom_po_id=uom.id,
        list_price=Decimal(price),
    )
    db.add(t)
    db.flush()
    for i in range(n_variants):
        db.add(
            ProductVariant(
                company_id=company_id,
                product_tmpl_id=t.id,
                # distinct per variant — uq_variant_active_combination forbids
                # two active variants sharing a combination on one template.
                combination_indices=("" if i == 0 else f"synthetic-{i}"),
                barcode=(bc if i == 0 else None),
            )
        )
    db.commit()
    db.refresh(t)
    return t


def test_barcode_symbology_matches_odoo_length_rule():
    from api.v1.products.labels import barcode_symbology

    assert barcode_symbology("5901234123457") == "EAN13"  # 13 digits
    assert barcode_symbology("96385074") == "EAN8"  # 8 digits
    assert barcode_symbology("ABC-123") == "Code128"
    assert barcode_symbology("123456789012") == "Code128"  # 12 digits
    assert barcode_symbology("123456789012X") == "Code128"  # 13 but non-numeric
    assert barcode_symbology("") == "Code128"
    assert barcode_symbology(None) == "Code128"


def test_label_pdf_all_kinds_and_formats(
    client, db, seeded_company, product_user_headers
):
    t = _tmpl(db, seeded_company.id)
    for kind in ("label", "barcode"):
        for fmt in ("a4", "ql800"):
            r = client.get(
                f"/products/{t.id}/label?kind={kind}&format={fmt}",
                headers=product_user_headers,
            )
            assert r.status_code == 200, (kind, fmt, r.text)
            assert r.headers["content-type"].startswith("application/pdf")
            assert r.content[:4] == b"%PDF"
            assert len(r.content) > 500


def test_label_pdf_multi_variant_and_no_barcode(
    client, db, seeded_company, product_user_headers
):
    # 2 variants: one with a barcode, one without ("No barcode available").
    t = _tmpl(db, seeded_company.id, n_variants=2)
    r = client.get(
        f"/products/{t.id}/label?kind=label&format=a4", headers=product_user_headers
    )
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"


def test_label_unknown_template_404(client, product_user_headers):
    r = client.get(f"/products/{uuid.uuid4()}/label", headers=product_user_headers)
    assert r.status_code == 404
