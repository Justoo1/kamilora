"""A CRM report as a file: CSV, XLSX or PDF from the same rows.

Same arrangement as Test Management's `report_files.py`: the CSV and XLSX
renderers are Study Radar's (`services/reports/base.py`), imported rather
than copied — they pin their timestamps so the same report twice is the
same file, and a sheet of rows has nothing module-specific in it. The PDF
grid is this module's own copy of the Test Management one (a copy, not an
import, so `crm` depends on `study_radar` for the renderer and on nothing
in `test_management`), on the shared report stationery with a CRM copy of
the grid template.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.study_radar.services.reports.base import (
    ReportData,
    Sheet,
    render_csv,
    render_xlsx,
)
from core.report_engine import _filter_format_date, fetch_logo_as_base64, render_pdf

__all__ = [
    "CSV_MIME",
    "XLSX_MIME",
    "ReportData",
    "Sheet",
    "company_ctx",
    "render_csv",
    "render_pdf_table",
    "render_xlsx",
]

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_MIME = "text/csv; charset=utf-8"

#: Past this many columns a sheet is printed landscape.
_PORTRAIT_MAX_COLUMNS = 8


def company_ctx(db: Session, company_id: UUID) -> dict:
    """The header block every report PDF shares (name, logo, colours, date
    format) — the shape `templates/reports/base.html` expects."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": (
            company.decimal_accuracy if company.decimal_accuracy is not None else 2
        ),
        "currency": getattr(company, "currency", None) or "USD",
    }


def _is_number(value: Any) -> bool:
    return isinstance(value, Decimal | int | float) and not isinstance(value, bool)


def _plain_number(value: Decimal | int | float) -> str:
    """`3.5000` prints as `3.5` and `3.0000` as `3`; a float never shows its
    binary noise."""
    if isinstance(value, float):
        value = Decimal(str(value))
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def _pdf_cell(value: Any, date_format: str) -> dict[str, Any]:
    """Text plus whether it is a number, so the template can right-align it."""
    if value is None:
        return {"text": "", "num": False}
    if isinstance(value, bool):
        return {"text": "Yes" if value else "No", "num": False}
    if _is_number(value):
        return {"text": _plain_number(value), "num": True}
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return {"text": _filter_format_date(value, date_format), "num": False}
    return {"text": str(value), "num": False}


def render_pdf_table(
    data: ReportData, *, company: dict[str, Any], print_date: str
) -> bytes:
    """Every sheet as a grid on the shared report stationery."""
    date_format = company.get("date_format") or "MM/DD/YYYY"
    sheets = [
        {
            "name": sheet.name,
            "headers": sheet.headers,
            "preamble": sheet.preamble,
            "rows": [[_pdf_cell(v, date_format) for v in row] for row in sheet.rows],
            "num_columns": [
                any(
                    _is_number(row[i])
                    for row in sheet.rows
                    if i < len(row) and row[i] is not None
                )
                for i in range(len(sheet.headers))
            ],
        }
        for sheet in data.sheets
    ]
    landscape = any(len(s.headers) > _PORTRAIT_MAX_COLUMNS for s in data.sheets)
    return render_pdf(
        "crm/table.html",
        {
            "company": company,
            "report": {"title": data.title, "subtitle": "", "print_date": print_date},
            "sheets": sheets,
            "landscape": landscape,
        },
    )
