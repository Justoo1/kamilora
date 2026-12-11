"""Equipment List report (spec §3.6) — on-demand, not a stored snapshot
record like Odoo's. CSV/XLSX via study_radar's shared renderer; PDF via a
plain reportlab landscape table (the only PDF shape this report needs — no
stickers/barcodes the way `products/labels.py` has)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.study_radar.services.reports.base import (
    ReportData,
    Sheet,
    render_csv,
    render_xlsx,
)

from ..models import MtEquipment

HEADERS = [
    "Equipment Name",
    "Asset Number",
    "Serial Number",
    "Date of Calibration",
    "Location",
    "Owner",
]


def _rows(
    db: Session,
    *,
    company_id: UUID,
    category_id: UUID | None,
    location: str | None,
    owner_user_id: UUID | None,
    status: str,
) -> list[MtEquipment]:
    query = db.query(MtEquipment).filter(MtEquipment.company_id == company_id)
    if status == "out_of_service":
        query = query.filter(MtEquipment.active.is_(False))
    else:
        query = query.filter(MtEquipment.active.is_(True))
    if category_id:
        query = query.filter(MtEquipment.category_id == category_id)
    if location:
        query = query.filter(MtEquipment.location.ilike(f"%{location}%"))
    if owner_user_id:
        query = query.filter(MtEquipment.owner_user_id == owner_user_id)
    return query.order_by(MtEquipment.asset_number.asc().nulls_last()).all()


def build_equipment_list_report(
    db: Session,
    *,
    company_id: UUID,
    category_id: UUID | None = None,
    location: str | None = None,
    owner_user_id: UUID | None = None,
    status: str = "in_service",
) -> ReportData:
    rows = _rows(
        db,
        company_id=company_id,
        category_id=category_id,
        location=location,
        owner_user_id=owner_user_id,
        status=status,
    )
    title = (
        "Out of Service Equipment" if status == "out_of_service" else "Equipment List"
    )
    sheet = Sheet(
        name="Equipment",
        headers=HEADERS,
        preamble=[f"Print date: {date.today():%m/%d/%Y}"],
        rows=[
            [
                e.name,
                e.asset_number or "",
                e.serial_no or "",
                e.date_of_calibration.strftime("%m/%d/%Y")
                if e.date_of_calibration
                else "",
                e.location or "",
                e.owner.email if e.owner else "",
            ]
            for e in rows
        ],
    )
    return ReportData(title=title, sheets=[sheet])


def render_equipment_list_csv(data: ReportData) -> bytes:
    return render_csv(data)


def render_equipment_list_xlsx(data: ReportData) -> bytes:
    return render_xlsx(data)


def _numbered_canvas(*args, **kwargs):
    """Two-pass page numbering ("Page x of y" needs the total before the
    first page is drawn) — the standard reportlab recipe."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as _canvas

    class _NumberedCanvas(_canvas.Canvas):
        def __init__(self, *a, **kw):
            _canvas.Canvas.__init__(self, *a, **kw)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.setFont("Helvetica", 7)
                self.drawString(5 * mm, 8 * mm, f"Print date: {date.today():%m/%d/%Y}")
                self.drawRightString(
                    self._pagesize[0] - 5 * mm,
                    8 * mm,
                    f"Page {self._pageNumber} of {total_pages}",
                )
                _canvas.Canvas.showPage(self)
            _canvas.Canvas.save(self)

    return _NumberedCanvas(*args, **kwargs)


def render_equipment_list_pdf(data: ReportData) -> bytes:
    """US Letter landscape, 15mm top / 20mm bottom / 5mm sides, footer with
    print date and "Page x of y" (spec §3.6)."""
    import io

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(letter),
        topMargin=15 * mm,
        bottomMargin=20 * mm,
        leftMargin=5 * mm,
        rightMargin=5 * mm,
    )
    styles = getSampleStyleSheet()
    sheet = data.sheets[0]
    table_data = [sheet.headers, *sheet.rows]
    table = Table(table_data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#f3f4f6")],
                ),
            ]
        )
    )
    story = [Paragraph(data.title, styles["Title"]), Spacer(1, 6), table]
    doc.build(story, canvasmaker=_numbered_canvas)
    return buf.getvalue()
