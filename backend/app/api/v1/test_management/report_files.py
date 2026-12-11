"""A record report as a file: CSV, XLSX or PDF from the same rows.

The CSV and XLSX renderers are Study Radar's (`services/reports/base.py`),
imported rather than copied: they are tested there, pin their timestamps so
the same report twice is the same file, and there is nothing colony-specific
about a sheet of rows. Nothing in Study Radar imports from here — the
dependency runs one way, like Substance Tracker's on Study Radar.

The PDF has no equivalent there (Study Radar files spreadsheets), so it is
built here on the shared report stationery: one grid per sheet.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from api.v1.study_radar.services.reports.base import (
    ReportData,
    Sheet,
    render_csv,
    render_xlsx,
)
from core.report_engine import _filter_format_date, render_pdf

__all__ = [
    "CSV_MIME",
    "XLSX_MIME",
    "ReportData",
    "Sheet",
    "render_csv",
    "render_pdf_table",
    "render_xlsx",
]

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_MIME = "text/csv; charset=utf-8"

#: Past this many columns a sheet is printed landscape.
_PORTRAIT_MAX_COLUMNS = 8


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
    """Every sheet as a grid on the shared report stationery.

    `company` is the header block the module's other PDF reports build (name,
    logo, colours, date format); `print_date` is ISO. Dates in cells follow the
    company's date format, numbers are right-aligned, and a sheet wider than
    eight columns turns the page landscape — the body-weight matrix has a
    column per weighing day.
    """
    date_format = company.get("date_format") or "MM/DD/YYYY"
    sheets = [
        {
            "name": sheet.name,
            "headers": sheet.headers,
            "preamble": sheet.preamble,
            "rows": [[_pdf_cell(v, date_format) for v in row] for row in sheet.rows],
            # Which columns hold numbers, judged from the rows, so each header
            # lines up with its figures.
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
        "test_management/table.html",
        {
            "company": company,
            "report": {"title": data.title, "subtitle": "", "print_date": print_date},
            "sheets": sheets,
            "landscape": landscape,
        },
    )
