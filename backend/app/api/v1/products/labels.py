"""Product label & barcode PDF reports.

Ports Odoo `product`'s report_productlabel / report_productbarcode
(product/report/product_product_templates.xml + product_template_templates.xml):
one label per ACTIVE variant, showing display name + (price, labels only) +
barcode. Barcode symbology follows Odoo's length rule — EAN13 for 13 digits,
EAN8 for 8, else Code128 — rendered with reportlab (the same barcode engine
Odoo's /report/barcode controller uses).

Formats:
- "a4":    Odoo's inline grid — 3 columns of bordered label cells on A4.
- "ql800": one label per page sized for a Brother QL-800 die-cut roll
           (62x29mm default; tune via QL800_W / QL800_H).
"""

import io
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from .models import ProductTemplate
from .services import _variant_display_name, _variant_price_extra

# QL-800 die-cut default (tunable).
QL800_W = 62 * mm
QL800_H = 29 * mm

# A4 grid (mirrors Odoo's 32%-width inline labels → 3 columns).
A4_COLS = 3
A4_MARGIN = 8 * mm
A4_CELL_H = 42 * mm


def barcode_symbology(value: str | None) -> str:
    """Odoo length rule (product_product_templates.xml): 13 digits → EAN13,
    8 digits → EAN8, else Code128. Non-numeric of those lengths → Code128
    (port-hardening; the numeric symbologies would reject it)."""
    v = (value or "").strip()
    if len(v) == 13 and v.isdigit():
        return "EAN13"
    if len(v) == 8 and v.isdigit():
        return "EAN8"
    return "Code128"


def _fit(text: str, font: str, size: float, max_w: float) -> str:
    if stringWidth(text, font, size) <= max_w:
        return text
    ell = "…"
    while text and stringWidth(text + ell, font, size) > max_w:
        text = text[:-1]
    return text + ell


def _draw_label(c, x, y, w, h, *, name, price_text, barcode_value):
    pad = 2.5 * mm
    c.rect(x, y, w, h)
    top = y + h - pad

    c.setFont("Helvetica-Bold", 8)
    top -= 8
    c.drawString(x + pad, top, _fit(name, "Helvetica-Bold", 8, w - 2 * pad))

    if price_text:
        c.setFont("Helvetica", 8)
        top -= 11
        c.drawString(x + pad, top, _fit(price_text, "Helvetica", 8, w - 2 * pad))

    bc_h = h * 0.34
    if barcode_value:
        sym = barcode_symbology(barcode_value)
        try:
            d = createBarcodeDrawing(
                sym,
                value=barcode_value,
                width=w - 2 * pad,
                height=bc_h,
                humanReadable=True,
            )
        except Exception:
            d = createBarcodeDrawing(
                "Code128",
                value=barcode_value,
                width=w - 2 * pad,
                height=bc_h,
                humanReadable=True,
            )
        renderPDF.draw(d, c, x + pad, y + pad)
    else:
        c.setFont("Helvetica-Oblique", 7)
        c.drawCentredString(x + w / 2, y + pad + bc_h / 2, "No barcode available")


def _rows(db: Session, tmpl: ProductTemplate):
    currency = tmpl.currency or "USD"
    out = []
    for v in tmpl.variants:
        if not v.active:
            continue
        name = _variant_display_name(tmpl, v)
        price = (tmpl.list_price or Decimal("0")) + _variant_price_extra(v)
        out.append((name, v.barcode, price))
    if not out:  # defensive — a template always has ≥1 variant
        out.append((tmpl.name, None, tmpl.list_price or Decimal("0")))
    return currency, out


def render_labels_pdf(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    *,
    kind: str = "label",
    fmt: str = "a4",
) -> bytes:
    tmpl = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if tmpl is None:
        raise HTTPException(status_code=404, detail="Product not found")

    currency, rows = _rows(db, tmpl)
    show_price = kind == "label"

    def price_text(price: Decimal) -> str | None:
        return f"Price: {price:.2f} {currency}" if show_price else None

    buf = io.BytesIO()
    if fmt == "ql800":
        c = canvas.Canvas(buf, pagesize=(QL800_W, QL800_H))
        for name, barcode, price in rows:
            _draw_label(
                c,
                0,
                0,
                QL800_W,
                QL800_H,
                name=name,
                price_text=price_text(price),
                barcode_value=barcode,
            )
            c.showPage()
    else:
        c = canvas.Canvas(buf, pagesize=A4)
        pw, ph = A4
        cell_w = (pw - 2 * A4_MARGIN) / A4_COLS
        rows_per_page = max(1, int((ph - 2 * A4_MARGIN) // A4_CELL_H))
        per_page = A4_COLS * rows_per_page
        for i, (name, barcode, price) in enumerate(rows):
            pos = i % per_page
            if i > 0 and pos == 0:
                c.showPage()
            col = pos % A4_COLS
            row = pos // A4_COLS
            x = A4_MARGIN + col * cell_w
            y = ph - A4_MARGIN - (row + 1) * A4_CELL_H
            _draw_label(
                c,
                x + 2,
                y + 2,
                cell_w - 4,
                A4_CELL_H - 4,
                name=name,
                price_text=price_text(price),
                barcode_value=barcode,
            )
        c.showPage()
    c.save()
    return buf.getvalue()
