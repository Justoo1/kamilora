"""The shape a report builder returns, and how it becomes a file.

A builder returns data, not a workbook. Rendering is separate so that the same
report can be served as XLSX or CSV without the builder knowing, and so a test
can assert on rows rather than on bytes — the legacy reports interleaved query
and formatting so thoroughly that the only way to check a number was to open
the spreadsheet.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

#: The instant every workbook claims to have been created at. Any fixed value
#: would do; what matters is that it is fixed, so the same report twice is the
#: same file.
EPOCH = datetime(2000, 1, 1, 0, 0, 0)

#: The same instant in the tuple form a zip entry wants.
ZIP_EPOCH = (2000, 1, 1, 0, 0, 0)


@dataclass
class Sheet:
    """One tab of a workbook, or one CSV file.

    ``rows`` are plain Python values. Converting them for a particular format is
    the renderer's job, which keeps ``Decimal`` a ``Decimal`` all the way to the
    cell rather than becoming a float somewhere in the middle.
    """

    name: str
    headers: list[str]
    rows: list[list[Any]] = field(default_factory=list)
    #: Optional freeform lines above the table — the as-of date, the filters
    #: applied. An inspector reading a filed artifact has to be able to tell
    #: what it was a report *of*.
    preamble: list[str] = field(default_factory=list)


@dataclass
class ReportData:
    """Everything a run produced."""

    title: str
    sheets: list[Sheet]
    #: Counted from the primary sheet, so the run row can say how much came out
    #: without anybody opening the artifact.
    row_count: int = 0

    def __post_init__(self) -> None:
        if not self.row_count and self.sheets:
            self.row_count = len(self.sheets[0].rows)


def _cell(value: Any) -> Any:
    """Normalise one value for a spreadsheet cell.

    ``Decimal`` survives as a number openpyxl writes natively; dates stay dates.
    Everything else becomes a string, because a cell holding a UUID object is a
    crash at write time rather than at build time.
    """
    if value is None:
        return None
    if isinstance(value, Decimal | int | float | date | datetime | bool):
        return value
    return str(value)


def render_xlsx(data: ReportData) -> bytes:
    """One worksheet per sheet, headers frozen.

    Built in memory and returned: the caller decides where it goes, which is
    what lets the same bytes be stored, hashed for the reproducibility test, or
    streamed.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    workbook.remove(workbook.active)

    # openpyxl stamps `created` and `modified` with the wall clock, which would
    # make two runs of the same report differ in their bytes -- quietly
    # defeating spec 9.6's reproducibility guarantee for the sake of metadata
    # nobody reads. Pinned to a fixed instant; the report's own preamble carries
    # the as-of date, which is the timestamp that actually means something.
    workbook.properties.created = EPOCH
    workbook.properties.modified = EPOCH
    workbook.properties.creator = "Projects"
    workbook.properties.lastModifiedBy = "Projects"

    for sheet in data.sheets:
        # Excel truncates sheet names past 31 characters and rejects several
        # punctuation marks outright, so the title is sanitised rather than
        # trusted.
        safe_name = sheet.name[:31]
        for bad in "[]:*?/\\":
            safe_name = safe_name.replace(bad, "-")
        worksheet = workbook.create_sheet(safe_name or "Sheet")

        row_index = 1
        for line in sheet.preamble:
            worksheet.cell(row=row_index, column=1, value=line)
            row_index += 1
        if sheet.preamble:
            row_index += 1

        header_row = row_index
        for column_index, header in enumerate(sheet.headers, start=1):
            cell = worksheet.cell(row=header_row, column=column_index, value=header)
            cell.font = Font(bold=True)
        worksheet.freeze_panes = worksheet.cell(row=header_row + 1, column=1)

        for offset, row in enumerate(sheet.rows, start=1):
            for column_index, value in enumerate(row, start=1):
                worksheet.cell(
                    row=header_row + offset, column=column_index, value=_cell(value)
                )

        for column_index, header in enumerate(sheet.headers, start=1):
            width = max(
                len(str(header)),
                *(
                    len(str(row[column_index - 1]))
                    for row in sheet.rows
                    if column_index <= len(row) and row[column_index - 1] is not None
                ),
                10,
            )
            worksheet.column_dimensions[get_column_letter(column_index)].width = min(
                width + 2, 60
            )

    buffer = io.BytesIO()
    workbook.save(buffer)
    return _normalise_zip(buffer.getvalue())


def _normalise_zip(payload: bytes) -> bytes:
    """Rewrite an XLSX with fixed entry timestamps.

    An XLSX is a zip, and every entry in a zip carries its own modification
    time, taken from the wall clock as the file is written. Pinning the
    workbook's document properties is not enough on its own: two runs of the
    same report still differ in those per-entry stamps.

    So the archive is rebuilt with one fixed timestamp throughout. Spec 9.6 asks
    that the same report and the same as-of date produce the same output, and a
    file that differs only in metadata nobody reads still fails a byte
    comparison -- which is how the guarantee would quietly stop being true.
    """
    source = io.BytesIO(payload)
    destination = io.BytesIO()
    with (
        zipfile.ZipFile(source) as original,
        zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as rebuilt,
    ):
        # Sorted, so the entry order cannot vary either.
        for name in sorted(original.namelist()):
            info = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            content = original.read(name)
            if name == "docProps/core.xml":
                content = _pin_modified(content)
            rebuilt.writestr(info, content)
    return destination.getvalue()


#: openpyxl overwrites `properties.modified` with the wall clock inside `save`,
#: after anything we set. The value is rewritten on the way out instead.
_MODIFIED = re.compile(rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)")


def _pin_modified(core_xml: bytes) -> bytes:
    return _MODIFIED.sub(rb"\g<1>2000-01-01T00:00:00Z\g<2>", core_xml)


def render_csv(data: ReportData) -> bytes:
    """The primary sheet only.

    CSV has no concept of tabs, and silently dropping the others would be worse
    than saying so: the delta sheets are the point of several of these reports,
    so CSV is offered for the ones that are a single table.
    """
    sheet = data.sheets[0] if data.sheets else Sheet(name="empty", headers=[])
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(sheet.headers)
    for row in sheet.rows:
        writer.writerow(["" if v is None else str(v) for v in row])
    return buffer.getvalue().encode("utf-8")
