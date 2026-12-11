"""Chemical barcode label PDFs.

Odoo's chem_inventory report is a literal copy of substance_tracker's own
(same A4 grid, same per-record block) — so instead of re-deriving the
reportlab drawing code a second time, this reuses `substance_tracker.labels`'
`_draw_label` and grid constants directly (they take only primitives: name,
number, lot/expiry text, barcode value, print size — nothing
Substance-specific). One-way dependency, same as everywhere else this module
touches Substance Tracker.
"""

from __future__ import annotations

import io
from datetime import date
from uuid import UUID

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from api.v1.substance_tracker.labels import (
    A4_CELL_H,
    A4_COLS,
    A4_MARGIN,
    QL800_H,
    QL800_W,
    _draw_label,
)

from . import services as chemical_service


def render_chemical_labels_pdf(
    db: Session,
    company_id: UUID,
    chemical_ids: list[UUID],
    *,
    fmt: str = "a4",
) -> bytes:
    rows = []
    for chemical_id in chemical_ids:
        chemical = chemical_service.get_chemical(db, chemical_id, company_id=company_id)
        lot_text = (
            f"LOT {chemical.batch_lot_number}" if chemical.batch_lot_number else ""
        )
        expiry_text = (
            f"Exp {chemical.expiration_date.isoformat()}"
            if isinstance(chemical.expiration_date, date)
            else ""
        )
        rows.append(
            (
                chemical.name,
                chemical.chemical_number,
                lot_text,
                expiry_text,
                chemical.barcode,
                chemical.barcode_print_size,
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
