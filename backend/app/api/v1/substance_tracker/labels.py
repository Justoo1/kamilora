"""Substance label & barcode PDF reports.

Mirrors ``products/labels.py`` almost verbatim — same reportlab engine, same
A4-grid/QL-800 shape — but keyed on a substance's own number/name/lot/expiry
rather than a product variant's display name and price (a substance has no
price row to show).
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from .services import reference_values as reference_service
from .services import substances as substances_service

QL800_W = 62 * mm
QL800_H = 29 * mm

A4_COLS = 3
A4_MARGIN = 8 * mm
A4_CELL_H = 42 * mm


def _barcode_symbology(value: str | None) -> str:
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


def _draw_label(
    c, x, y, w, h, *, name, number, lot_text, expiry_text, barcode_value, print_size=100
):
    """``print_size`` (1-100) is the substance's own field — how wide the
    barcode renders as a percentage of its slot, centred in what it doesn't
    fill. The text block above it always uses the full width; only the
    barcode graphic itself scales, matching the one knob the Odoo form gave
    this (a label is one fixed cell either way, never a variable-size slot)."""
    pad = 2.5 * mm
    c.rect(x, y, w, h)
    top = y + h - pad

    c.setFont("Helvetica-Bold", 8)
    top -= 8
    c.drawString(x + pad, top, _fit(name, "Helvetica-Bold", 8, w - 2 * pad))

    c.setFont("Helvetica", 7)
    top -= 9
    c.drawString(x + pad, top, _fit(number, "Helvetica", 7, w - 2 * pad))
    top -= 9
    c.drawString(x + pad, top, _fit(lot_text, "Helvetica", 7, w - 2 * pad))
    top -= 9
    c.drawString(x + pad, top, _fit(expiry_text, "Helvetica", 7, w - 2 * pad))

    bc_h = h * 0.26
    if barcode_value:
        scale = max(1, min(100, print_size)) / 100
        bc_w = (w - 2 * pad) * scale
        bc_x = x + (w - bc_w) / 2
        sym = _barcode_symbology(barcode_value)
        try:
            d = createBarcodeDrawing(
                sym,
                value=barcode_value,
                width=bc_w,
                height=bc_h,
                humanReadable=True,
            )
        except Exception:
            d = createBarcodeDrawing(
                "Code128",
                value=barcode_value,
                width=bc_w,
                height=bc_h,
                humanReadable=True,
            )
        renderPDF.draw(d, c, bc_x, y + pad)
    else:
        c.setFont("Helvetica-Oblique", 7)
        c.drawCentredString(x + w / 2, y + pad + bc_h / 2, "No barcode available")


def _resolve_name(db: Session, substance, *, company_id: UUID) -> str:
    if substance.name:
        return substance.name
    if substance.name_ref_id is not None:
        value = reference_service.get_value(
            db, substance.name_ref_id, company_id=company_id
        )
        return value.label
    return substance.number


def render_substance_labels_pdf(
    db: Session,
    company_id: UUID,
    substance_ids: list[UUID],
    *,
    fmt: str = "a4",
) -> bytes:
    import io

    rows = []
    for substance_id in substance_ids:
        substance = substances_service.get_substance(
            db, substance_id, company_id=company_id
        )
        name = _resolve_name(db, substance, company_id=company_id)
        lot_text = (
            f"LOT {substance.batch_lot_number}" if substance.batch_lot_number else ""
        )
        expiry_text = (
            f"Exp {substance.expiration_date.isoformat()}"
            if isinstance(substance.expiration_date, date)
            else ""
        )
        rows.append(
            (
                name,
                substance.number,
                lot_text,
                expiry_text,
                substance.barcode,
                substance.barcode_print_size,
            )
        )

    buf = io.BytesIO()
    if fmt == "ql800":
        c = canvas.Canvas(buf, pagesize=(QL800_W, QL800_H))
        for name, number, lot_text, expiry_text, barcode, print_size in rows:
            _draw_label(
                c,
                0,
                0,
                QL800_W,
                QL800_H,
                name=name,
                number=number,
                lot_text=lot_text,
                expiry_text=expiry_text,
                barcode_value=barcode,
                print_size=print_size,
            )
            c.showPage()
    else:
        c = canvas.Canvas(buf, pagesize=A4)
        pw, ph = A4
        cell_w = (pw - 2 * A4_MARGIN) / A4_COLS
        rows_per_page = max(1, int((ph - 2 * A4_MARGIN) // A4_CELL_H))
        per_page = A4_COLS * rows_per_page
        for i, (name, number, lot_text, expiry_text, barcode, print_size) in enumerate(
            rows
        ):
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
                number=number,
                lot_text=lot_text,
                expiry_text=expiry_text,
                barcode_value=barcode,
                print_size=print_size,
            )
        c.showPage()
    c.save()
    return buf.getvalue()
