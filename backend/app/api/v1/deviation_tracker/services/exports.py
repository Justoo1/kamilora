"""Filtered CSV/Excel export of the Deviation and CAPA list views (ERP-619).

Self-contained — a local ``openpyxl`` usage (already a backend dependency,
used elsewhere for unrelated imports/exports) rather than reaching into
another module's report-rendering internals, consistent with this module's
standalone-dependency posture. Deliberately smaller than it could be: the
legacy wizard advertised a CSV output format it never implemented — this one
ships only the two formats (CSV, XLSX) that actually work, nothing promised
and missing.
"""

from __future__ import annotations

import csv
import io

from openpyxl import Workbook

from core.report_engine import _filter_format_date as format_date

from ..domain.labels import label
from ..models import Capa, Deviation
from .audit import html_to_text

#: Leading characters a spreadsheet application (Excel, Google Sheets, LibreOffice)
#: may interpret as the start of a formula rather than literal text — CSV/Excel
#: "formula injection" (OWASP CWE-1236). ``description``/``problem_description``
#: are free-text and fully user-controlled, so a value like
#: ``=HYPERLINK("http://evil","click")`` would execute as a live formula for
#: whoever opens the exported file. Neutralized by prefixing a single quote,
#: the standard mitigation every major spreadsheet app treats as "force text".
_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")


def _escape_formula(value: str) -> str:
    if value and value[0] in _FORMULA_TRIGGER_CHARS:
        return f"'{value}"
    return value


def _sanitize_row(row: list[str]) -> list[str]:
    return [_escape_formula(v) if isinstance(v, str) else v for v in row]


_DEVIATION_HEADERS = [
    "Deviation #",
    "Type",
    "Severity",
    "Functional Area",
    "Department",
    "State",
    "Date of Occurrence",
    "Date Initiated",
    "Study Day",
    "Due Date",
    "CAPA Required",
    "Description",
    "Affected Sample/Animal",
    "Active",
]


def _deviation_row(d: Deviation, date_format: str) -> list[str]:
    return [
        d.deviation_number,
        label(d.record_type),
        label(d.severity),
        label(d.functional_area, ""),
        label(d.department_impacted, ""),
        label(d.state),
        format_date(d.date_of_occurrence, date_format) if d.date_of_occurrence else "",
        format_date(d.date_initiated, date_format) if d.date_initiated else "",
        d.study_day or "",
        format_date(d.due_date, date_format) if d.due_date else "",
        "Yes" if d.capa_required else "No",
        html_to_text(d.description) or "",
        d.affected_animal or "",
        "Yes" if d.is_active else "No",
    ]


_CAPA_HEADERS = [
    "CAPA #",
    "Deviation #",
    "Type",
    "Priority",
    "State",
    "Owner",
    "Target Completion",
    "Effectiveness Verified",
    "Problem Description",
]


def _capa_row(c: Capa, owner_names: dict, date_format: str) -> list[str]:
    return [
        c.capa_number,
        c.deviation.deviation_number if c.deviation else "",
        label(c.capa_type),
        label(c.priority),
        label(c.state),
        owner_names.get(c.owner_id, "") if c.owner_id else "",
        (
            format_date(c.target_completion_date, date_format)
            if c.target_completion_date
            else ""
        ),
        "Yes" if c.effectiveness_verified else "No",
        c.problem_description,
    ]


def _to_csv(headers: list[str], rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(_sanitize_row(row) for row in rows)
    return buf.getvalue().encode("utf-8")


def _to_xlsx(sheet_name: str, headers: list[str], rows: list[list[str]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    sheet.append(headers)
    for row in rows:
        sheet.append(_sanitize_row(row))
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def export_deviations(
    deviations: list[Deviation], *, fmt: str, date_format: str = "MM/DD/YYYY"
) -> bytes:
    """Dates in the company's own format, same as every screen (CB-04)."""
    rows = [_deviation_row(d, date_format) for d in deviations]
    if fmt == "xlsx":
        return _to_xlsx("Deviations", _DEVIATION_HEADERS, rows)
    return _to_csv(_DEVIATION_HEADERS, rows)


def export_capas(
    capas: list[Capa],
    *,
    fmt: str,
    owner_names: dict | None = None,
    date_format: str = "MM/DD/YYYY",
) -> bytes:
    """``owner_names`` maps owner id → display name, so the file shows who
    owns each CAPA rather than a user id (CB-17)."""
    rows = [_capa_row(c, owner_names or {}, date_format) for c in capas]
    if fmt == "xlsx":
        return _to_xlsx("CAPAs", _CAPA_HEADERS, rows)
    return _to_csv(_CAPA_HEADERS, rows)
