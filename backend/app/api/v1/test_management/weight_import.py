"""Bulk weight import from a spreadsheet.

Ported from the addon's `weight.import.wizard`. A technician weighs forty
animals on a bench scale that writes a sheet, and types none of it in again.

Four deliberate differences from the addon.

**`.xlsx` and `.csv`, not `.xls`.** The addon used `xlrd`, which since version
2.0 opens only the legacy `.xls` format — so it rejects every sheet a current
Excel exports. `openpyxl` reads `.xlsx`; CSV is handled by the standard library
because plenty of scales emit it directly.

**Preview never writes.** The addon's preview and import were two buttons on a
wizard holding state between them; here the preview is a pure function of the
uploaded bytes and tells you exactly what the import will do, row by row,
including the rows it will reject and why.

**A row that fails does not roll back the rows that worked.** The addon nested
a savepoint per row inside an outer savepoint, which is right, and then
reported the failures in a text blob. Here every row comes back structured, so
the screen can list the eleven that failed next to the twenty-nine that landed.

**Import is idempotent per (animal, date).** Re-running the same sheet changes
nothing. The addon did this too and it is the single most useful property of
the feature: the answer to "did that go through?" is to run it again.
"""

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.db import safe_commit

from . import derived
from .models import TestSystem, Weight, WeightUnit

# Accepted spellings for each column. Matched case-insensitively after
# stripping, so "Weighing Date", "weighing date" and " WEIGHT " all land.
_CHIP_HEADERS = {"id", "chip", "chip id", "chip_id", "microchip"}
_NUMBER_HEADERS = {"number", "name", "id number", "animal", "test system"}
_WEIGHT_HEADERS = {"weight", "wt", "mass"}
_DATE_HEADERS = {"weighing date", "date", "weighed on", "weighed_on"}

# Unambiguous shapes, tried before and after the slashed and dashed numbers.
_ISO_FORMATS = ("%Y-%m-%d",)
_NAMED_MONTH_FORMATS = ("%d-%b-%Y", "%b-%d-%Y", "%d %b %Y", "%d %B %Y")


def date_formats(company_date_format: str | None) -> tuple[str, ...]:
    """The formats a sheet's dates are read with, the company's order first.

    10/05/2026 is 5 October to a lab that writes month/day/year and 10 May to
    one that writes day/month/year, and both parse cleanly either way. Trying
    day first for everybody filed a US lab's October weighings in May without
    a word (Nii's how-to dry run, 2026-10-12). The company's date format
    (Settings → General) says which reading is meant; the other order is kept
    only as a fallback, which can only match a date the first order cannot
    read at all (25/10/2026), so it never changes an answer.
    """
    day_first = (company_date_format or "MM/DD/YYYY").upper().startswith("DD")
    first, second = ("%d", "%m") if day_first else ("%m", "%d")
    numeric = (
        f"{first}/{second}/%Y",
        f"{first}-{second}-%Y",
        f"{second}/{first}/%Y",
        f"{second}-{first}-%Y",
    )
    return _ISO_FORMATS + numeric + _NAMED_MONTH_FORMATS


MAX_ROWS = 5000

# Python strftime for each of the company's date formats (Settings → General).
_STRFTIME = {
    "MM/DD/YYYY": "%m/%d/%Y",
    "DD/MM/YYYY": "%d/%m/%Y",
    "YYYY-MM-DD": "%Y-%m-%d",
    "DD-MON-YYYY": "%d-%b-%Y",
    "MON-DD-YYYY": "%b-%d-%Y",
}
# The same, for a spreadsheet cell's number format.
_EXCEL_FORMATS = {
    "MM/DD/YYYY": "mm/dd/yyyy",
    "DD/MM/YYYY": "dd/mm/yyyy",
    "YYYY-MM-DD": "yyyy-mm-dd",
    "DD-MON-YYYY": "dd-mmm-yyyy",
    "MON-DD-YYYY": "mmm-dd-yyyy",
}


def template_workbook(db: Session, company_id: UUID) -> bytes:
    """The sheet to fill in: the four headings the import reads, and one
    example row with its date in the company's own format.

    Without it users built the file by hand from a line of text and guessed
    the headings and the date format (QA, 2026-10-12). Both identifier
    columns are there; "Match rows by" picks which one is read.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    company_format = (
        db.query(Company.date_format).filter(Company.id == company_id).scalar()
    )
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Weights"
    sheet.append(["Chip ID", "ID number", "Weight", "Weighing Date"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.append(["956000016208358", "M2519", 473.5, date(2026, 10, 5)])
    sheet["A2"].number_format = "@"
    sheet["D2"].number_format = _EXCEL_FORMATS.get(
        (company_format or "").upper(), "mm/dd/yyyy"
    )
    for column, width in zip("ABCD", (20, 14, 10, 16), strict=True):
        sheet.column_dimensions[column].width = width
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@dataclass
class RowOutcome:
    """One spreadsheet row and what will happen (or happened) to it."""

    row_number: int
    match_value: str | None = None
    test_system_id: UUID | None = None
    test_system_name: str | None = None
    weighed_on: date | None = None
    grams: Decimal | None = None
    # "create", "update" (a weighing already exists for that animal and date),
    # or "error".
    action: str = "error"
    error: str | None = None


@dataclass
class ImportOutcome:
    rows: list[RowOutcome] = field(default_factory=list)

    @property
    def to_create(self) -> int:
        return sum(1 for r in self.rows if r.action == "create")

    @property
    def to_update(self) -> int:
        return sum(1 for r in self.rows if r.action == "update")

    @property
    def errors(self) -> int:
        return sum(1 for r in self.rows if r.action == "error")


def parse_and_match(
    db: Session,
    content: bytes,
    filename: str,
    *,
    company_id: UUID,
    match_by: str,
    unit: WeightUnit,
) -> ImportOutcome:
    """Read the sheet and work out what each row would do. Writes nothing."""
    rows = _read_rows(content, filename)
    company_format = (
        db.query(Company.date_format).filter(Company.id == company_id).scalar()
    )
    formats = date_formats(company_format)
    birth_pattern = _STRFTIME.get((company_format or "").upper(), "%m/%d/%Y")
    if not rows:
        _invalid("That file has no rows.")
    if len(rows) - 1 > MAX_ROWS:
        _invalid(f"That file has more than {MAX_ROWS} rows.")

    header, *body = rows
    columns = _resolve_columns(header, match_by=match_by)

    # One query for the whole sheet rather than one per row. The addon searched
    # per row, so a 500-row file was 500 round trips.
    lookup = _build_lookup(db, company_id=company_id, match_by=match_by)
    # Existing weighings, so a row can say "update" rather than "create" before
    # anything is written.
    existing = _existing_weighings(db, company_id=company_id)

    outcome = ImportOutcome()
    for index, raw in enumerate(body, start=2):
        outcome.rows.append(
            _evaluate_row(
                raw,
                index,
                columns,
                lookup,
                existing,
                unit=unit,
                formats=formats,
                birth_pattern=birth_pattern,
            )
        )
    return outcome


def apply_import(
    db: Session,
    content: bytes,
    filename: str,
    *,
    company_id: UUID,
    match_by: str,
    unit: WeightUnit,
    user_id: UUID | None = None,
) -> ImportOutcome:
    """Parse, then write the rows that resolved. Error rows are skipped and
    reported; they never prevent the rest from landing."""
    outcome = parse_and_match(
        db, content, filename, company_id=company_id, match_by=match_by, unit=unit
    )

    for row in outcome.rows:
        if row.action == "error":
            continue
        # Re-read inside the write pass: `parse_and_match` decided create vs
        # update from a snapshot, and two technicians uploading overlapping
        # sheets would otherwise both decide "create" and leave the animal with
        # two weighings for one day.
        weight = (
            db.query(Weight)
            .filter(
                Weight.company_id == company_id,
                Weight.test_system_id == row.test_system_id,
                Weight.weighed_on == row.weighed_on,
            )
            .with_for_update()
            .first()
        )
        if weight is None:
            db.add(
                Weight(
                    company_id=company_id,
                    test_system_id=row.test_system_id,
                    grams=row.grams,
                    unit_entered=unit,
                    weighed_on=row.weighed_on,
                    recorded_by_id=user_id,
                    comment="Imported from spreadsheet",
                )
            )
            row.action = "create"
        else:
            weight.grams = row.grams
            weight.unit_entered = unit
            row.action = "update"

    safe_commit(db)
    return outcome


# ── Reading the file ─────────────────────────────────────────────────────────


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


def _read_rows(content: bytes, filename: str) -> list[list]:
    lowered = (filename or "").lower()
    if lowered.endswith(".csv"):
        return _read_csv(content)
    if lowered.endswith((".xlsx", ".xlsm")):
        return _read_xlsx(content)
    if lowered.endswith(".xls"):
        # Naming it beats "could not read file": the fix is a re-save, and the
        # person holding the file is the only one who can do it.
        _invalid(
            "That is the legacy .xls format. Open it and save as .xlsx or .csv, "
            "then upload it again."
        )
    _invalid("Upload a .xlsx or .csv file.")


def _read_csv(content: bytes) -> list[list]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Sheets exported on Windows are often cp1252, and a degree sign or a
        # stray accent in a comment column is enough to break a strict decode.
        text = content.decode("cp1252", errors="replace")
    return [row for row in csv.reader(io.StringIO(text)) if any(c.strip() for c in row)]


def _read_xlsx(content: bytes) -> list[list]:
    try:
        from openpyxl import load_workbook
    except ImportError:  # pragma: no cover - dependency is in requirements.txt
        _invalid("Spreadsheet support is not installed on this server.")

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        _invalid("That file could not be read as a spreadsheet.")

    sheet = workbook[workbook.sheetnames[0]]
    rows = [
        list(row)
        for row in sheet.iter_rows(values_only=True)
        if any(cell is not None and str(cell).strip() for cell in row)
    ]
    workbook.close()
    return rows


def _resolve_columns(header: list, *, match_by: str) -> dict[str, int]:
    labels = [str(cell or "").strip().lower() for cell in header]

    def find(candidates: set[str]) -> int | None:
        for index, label in enumerate(labels):
            if label in candidates:
                return index
        return None

    match_column = find(_CHIP_HEADERS if match_by == "chip_id" else _NUMBER_HEADERS)
    weight_column = find(_WEIGHT_HEADERS)
    date_column = find(_DATE_HEADERS)

    missing = []
    if match_column is None:
        missing.append("chip ID" if match_by == "chip_id" else "number")
    if weight_column is None:
        missing.append("weight")
    if date_column is None:
        missing.append("weighing date")
    if missing:
        _invalid(
            "That sheet is missing a column for: "
            + ", ".join(missing)
            + f". Found: {', '.join(label for label in labels if label) or 'nothing'}."
        )

    return {"match": match_column, "weight": weight_column, "date": date_column}


# ── Matching and validating ──────────────────────────────────────────────────


def _build_lookup(
    db: Session, *, company_id: UUID, match_by: str
) -> dict[str, list[TestSystem]]:
    """Every animal in the tenant, keyed by whichever field is being matched.

    A list per key rather than a single row: chip IDs are supposed to be unique
    and are not constrained to be, so an ambiguous key has to be reported as
    ambiguous rather than resolved to whichever row came back first.
    """
    column = TestSystem.chip_id if match_by == "chip_id" else TestSystem.name
    rows = (
        db.query(TestSystem)
        .filter(TestSystem.company_id == company_id, column.isnot(None))
        .all()
    )
    lookup: dict[str, list[TestSystem]] = {}
    for row in rows:
        key = _normalise(row.chip_id if match_by == "chip_id" else row.name)
        if key:
            lookup.setdefault(key, []).append(row)
    return lookup


def _existing_weighings(db: Session, *, company_id: UUID) -> set[tuple[UUID, date]]:
    return {
        (test_system_id, weighed_on)
        for test_system_id, weighed_on in db.query(
            Weight.test_system_id, Weight.weighed_on
        ).filter(Weight.company_id == company_id)
    }


def _normalise(value) -> str:
    """One spelling for keys on both sides of the match.

    Leading zeros are stripped because a spreadsheet drops them: an animal
    numbered "0012" reaches here from a sheet as the integer 12, and the two
    are the same animal to everyone except a string comparison. A key that is
    all zeros keeps its original text rather than becoming empty.

    No float branch: openpyxl hands back `int` for a whole number and `str`
    otherwise, never a float, so one would be dead code. (`_parse_decimal`
    does see floats — the weight column is genuinely fractional.)
    """
    if value is None:
        return ""
    text = str(value).strip().lower()
    return text.lstrip("0") or text


def _evaluate_row(
    raw: list,
    row_number: int,
    columns: dict[str, int],
    lookup: dict[str, list[TestSystem]],
    existing: set[tuple[UUID, date]],
    *,
    unit: WeightUnit,
    formats: tuple[str, ...] | None = None,
    birth_pattern: str = "%m/%d/%Y",
) -> RowOutcome:
    def cell(key: str):
        index = columns[key]
        return raw[index] if index < len(raw) else None

    match_raw = cell("match")
    outcome = RowOutcome(row_number=row_number, match_value=_display(match_raw))

    key = _normalise(match_raw)
    if not key:
        outcome.error = "No test system identifier in this row."
        return outcome

    matches = lookup.get(key, [])
    if not matches:
        outcome.error = f"No test system matches '{outcome.match_value}'."
        return outcome
    if len(matches) > 1:
        outcome.error = (
            f"'{outcome.match_value}' matches {len(matches)} test systems. "
            "Fix the duplicate before importing."
        )
        return outcome

    test_system = matches[0]
    outcome.test_system_id = test_system.id
    outcome.test_system_name = test_system.name

    weighed_on = _parse_date(cell("date"), formats or date_formats(None))
    if weighed_on is None:
        outcome.error = f"Could not read a date from '{_display(cell('date'))}'."
        return outcome
    outcome.weighed_on = weighed_on
    born = test_system.date_of_birth
    if born is not None and weighed_on < born:
        # The same rule as a weighing typed in (QA, 2026-10-12).
        outcome.error = (
            f"The date is before {test_system.name}'s date of birth, "
            f"{born.strftime(birth_pattern)}."
        )
        return outcome

    value = _parse_decimal(cell("weight"))
    if value is None:
        outcome.error = f"Could not read a weight from '{_display(cell('weight'))}'."
        return outcome
    if value <= 0:
        outcome.error = "A weight must be greater than zero."
        return outcome
    outcome.grams = derived.to_grams(value, unit)

    outcome.action = "update" if (test_system.id, weighed_on) in existing else "create"
    return outcome


def _display(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_date(value, formats: tuple[str, ...] | None = None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, int | float):
        # An Excel serial date, when the cell was never formatted as one.
        # Day 1 is 1900-01-01 and the epoch is offset by two: Excel counts a
        # 1900-02-29 that never existed.
        try:
            return date.fromordinal(date(1899, 12, 31).toordinal() + int(value) - 1)
        except (ValueError, OverflowError):
            return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in formats or date_formats(None):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def count_weights(db: Session, *, company_id: UUID) -> int:
    """Used by the tests to prove a re-run of the same sheet adds nothing."""
    return (
        db.query(func.count(Weight.id)).filter(Weight.company_id == company_id).scalar()
        or 0
    )
