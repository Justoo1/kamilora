"""Chemical Inventory — the register as a printable PDF list.

The register has no stored-snapshot report concept; this renders the same
`list_chemicals` query the list page itself uses (same `q`/`active`/`sort`
filters) as a plain reportlab table — the shape `maintenance`'s own
equipment-list PDF uses (`maintenance/services/reports.py`). A tabular list
export needs nothing heavier than reportlab's platypus `Table`;
`core/report_engine.py` (WeasyPrint + Jinja2) is for templated HTML
documents, not list exports -- this module only reuses its
`fetch_logo_as_base64` helper to put the company's own logo in the report
header, decoded back to raw bytes for reportlab's `ImageReader` since
reportlab (unlike WeasyPrint) can't take a data: URI directly. The header
band and table heading use the brand color `#EF5323` on white.
"""

from __future__ import annotations

import base64
import io
from datetime import date
from uuid import UUID

from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.substance_tracker.models import SubstanceReferenceValue
from core.report_engine import fetch_logo_as_base64

from . import services as chem_service
from .models import ChemFate

# Brand colors for the report header/table banding -- #EF5323 (company
# primary color) on white, per the house style for printed reports.
BRAND_ORANGE = colors.HexColor("#EF5323")
_HEADER_HEIGHT = 16 * mm

HEADERS = [
    "Chemical #",
    "Name",
    "Barcode",
    "Department",
    "Date Received",
    "Expiration Date",
    "Storage Location",
    "Fate",
    "Status",
]


def _date(value: date | None) -> str:
    return value.strftime("%m/%d/%Y") if value else ""


def _lookup_names(
    db: Session, company_id: UUID
) -> tuple[dict[UUID, str], dict[UUID, str]]:
    """Fate and storage-location names, fetched once rather than per row --
    `Chemical` carries only the raw FK ids (`models.py`), no ORM relationship
    to either table."""
    fates = {f.id: f.name for f in chem_service.scoped(db, ChemFate, company_id).all()}
    locations = {
        row.id: row.label
        for row in db.query(SubstanceReferenceValue)
        .filter(SubstanceReferenceValue.company_id == company_id)
        .all()
    }
    return fates, locations


def _rows(db: Session, chemicals, *, company_id: UUID) -> list[list[str]]:
    fates, locations = _lookup_names(db, company_id)
    return [
        [
            c.chemical_number,
            c.name,
            c.barcode,
            c.department or "",
            _date(c.date_received),
            _date(c.expiration_date),
            locations.get(c.storage_location_id, ""),
            fates.get(c.fate_id, ""),
            "Active" if c.active else "Archived",
        ]
        for c in chemicals
    ]


def _company_branding(db: Session, company_id: UUID) -> tuple[ImageReader | None, str]:
    """The tenant's logo (for the report header, top left) and name, falling
    back to no logo if the company has none set or it can't be fetched --
    `fetch_logo_as_base64` already swallows storage/network errors."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if company is None:
        return None, ""
    logo = None
    data_uri = fetch_logo_as_base64(company.logo)
    if data_uri and "," in data_uri:
        try:
            logo = ImageReader(io.BytesIO(base64.b64decode(data_uri.split(",", 1)[1])))
        except Exception:
            logo = None
    return logo, company.company_name or ""


def _branded_canvas(logo: ImageReader | None, company_name: str):
    """Two-pass canvas (page count needs a first pass) that draws, on every
    page: an orange-and-white brand header with the company's logo top left,
    and the existing "Page x of y" footer -- the footer recipe is copied
    verbatim from `maintenance/services/reports.py::_numbered_canvas`."""
    from reportlab.pdfgen import canvas as _canvas

    class _BrandedCanvas(_canvas.Canvas):
        def __init__(self, *a, **kw):
            _canvas.Canvas.__init__(self, *a, **kw)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def _draw_header(self):
            width, height = self._pagesize
            self.setFillColor(BRAND_ORANGE)
            self.rect(
                0, height - _HEADER_HEIGHT, width, _HEADER_HEIGHT, fill=1, stroke=0
            )

            text_x = 8 * mm
            if logo is not None:
                logo_w, logo_h = logo.getSize()
                draw_h = _HEADER_HEIGHT - 4 * mm
                draw_w = draw_h * logo_w / logo_h if logo_h else draw_h
                self.drawImage(
                    logo,
                    6 * mm,
                    height - _HEADER_HEIGHT + 2 * mm,
                    width=draw_w,
                    height=draw_h,
                    mask="auto",
                    preserveAspectRatio=True,
                )
                text_x = 6 * mm + draw_w + 6 * mm

            self.setFillColor(colors.white)
            self.setFont("Helvetica-Bold", 13)
            self.drawString(text_x, height - _HEADER_HEIGHT / 2 - 2, company_name)
            self.setFont("Helvetica-Bold", 10)
            self.drawRightString(
                width - 8 * mm, height - _HEADER_HEIGHT / 2 - 2, "Chemical List Report"
            )

        def save(self):
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_header()
                self.setFillColor(colors.black)
                self.setFont("Helvetica", 7)
                self.drawString(5 * mm, 8 * mm, f"Print date: {date.today():%m/%d/%Y}")
                self.drawRightString(
                    self._pagesize[0] - 5 * mm,
                    8 * mm,
                    f"Page {self._pageNumber} of {total_pages}",
                )
                _canvas.Canvas.showPage(self)
            _canvas.Canvas.save(self)

    return _BrandedCanvas


def render_chemical_list_pdf(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    active: bool | None = None,
    sort: str | None = None,
) -> bytes:
    """US Letter landscape, same margins/footer shape as the equipment-list
    report (`maintenance/services/reports.py::render_equipment_list_pdf`)."""
    chemicals = chem_service.list_chemicals(
        db, company_id=company_id, q=q, active=active, sort=sort
    )
    rows = _rows(db, chemicals, company_id=company_id)

    title = {True: "Active Chemicals", False: "Archived Chemicals"}.get(
        active, "Chemical List"
    )
    logo, company_name = _company_branding(db, company_id)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(letter),
        topMargin=_HEADER_HEIGHT + 6 * mm,
        bottomMargin=20 * mm,
        leftMargin=5 * mm,
        rightMargin=5 * mm,
    )
    styles = getSampleStyleSheet()
    table = Table([HEADERS, *rows], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), BRAND_ORANGE),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#fbe9e3")],
                ),
            ]
        )
    )
    preamble = Paragraph(
        f"Print date: {date.today():%m/%d/%Y} &nbsp;&middot;&nbsp; "
        f"{len(rows)} chemical{'' if len(rows) == 1 else 's'}",
        styles["Normal"],
    )
    story = [Paragraph(title, styles["Title"]), preamble, Spacer(1, 6), table]
    doc.build(story, canvasmaker=_branded_canvas(logo, company_name))
    return buf.getvalue()
