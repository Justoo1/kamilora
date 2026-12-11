"""Bulk chemical import: a spreadsheet in, a preview, then the good rows
created. Mirrors `substance_tracker/bulk_import.py`'s shape — read once,
check every row, preview and import share the same check so they cannot
disagree — with the same structural difference that module has from
Products: a chemical's number and barcode are both server-assigned when left
blank, so there is no "reference already exists" case, only create or error.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

MAX_ROWS = 2000
MAX_BYTES = 10 * 1024 * 1024
_TEXT_MAX = 255


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


@dataclass(frozen=True)
class Column:
    key: str
    header: str
    aliases: tuple[str, ...]
    required: bool = False
    hint: str = ""
    example: object = ""


COLUMNS: tuple[Column, ...] = (
    Column(
        "name",
        "Chemical Name",
        ("name", "chemical name"),
        required=True,
        example="Acetone",
    ),
    Column("fate", "Fate", ("fate",), example="Return"),
    Column(
        "storage_condition",
        "Storage Condition",
        ("storage condition",),
        required=True,
        example="Room Temp",
    ),
    Column(
        "storage_location",
        "Storage Location",
        ("storage location",),
        required=True,
        example="Pharmacy",
    ),
    Column(
        "storage_options",
        "Storage Options",
        ("storage options",),
        hint="One or more, separated by semicolons.",
        example="Light Protect; Desiccate",
    ),
    Column(
        "batch_lot_number",
        "Batch/Lot Number",
        ("batch/lot number", "batch number", "lot number"),
    ),
    Column("manufacturer", "Manufacturer", ("manufacturer",)),
    Column("department", "Department", ("department",)),
    Column("date_received", "Date Received", ("date received",), example="2026-01-15"),
    Column("expiration_date", "Expiration Date", ("expiration date", "expiry date")),
    Column("amount_received", "Amount Received", ("amount received",), example=500),
    Column("amount_received_unit", "Amount Unit", ("amount unit", "unit")),
    Column("barcode", "Barcode", ("barcode",), hint="Leave blank to auto-generate."),
    Column("comments", "Comments", ("comments", "notes")),
)

_BY_ALIAS = {
    alias: col.key for col in COLUMNS for alias in (col.header.lower(), *col.aliases)
}


def _normal_header(value) -> str:
    text = str(value or "").replace("*", "").strip().lower()
    return " ".join(text.split())


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value) -> str | None:
    if _blank(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text[:_TEXT_MAX] if len(text) > _TEXT_MAX else text


def _decimal(value) -> Decimal | None:
    if _blank(value):
        return None
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, int | float | Decimal):
        return Decimal(str(value))
    cleaned = str(value).strip().replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        raise ValueError from None


def _date(value) -> date | None:
    if _blank(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError


# ── Reading the file ──────────────────────────────────────────────────────────


def _read_rows(content: bytes, filename: str) -> list[list]:
    if len(content) > MAX_BYTES:
        _invalid(
            f"That file is {len(content) // (1024 * 1024)} MB. The limit is "
            f"{MAX_BYTES // (1024 * 1024)} MB — split it into smaller files."
        )
    lowered = (filename or "").lower()
    if lowered.endswith((".xlsx", ".xlsm")):
        if not content.startswith(b"PK\x03\x04"):
            _invalid("That file is named .xlsx but is not a spreadsheet.")
        return _read_xlsx(content)
    if lowered.endswith((".csv", ".txt")):
        return _read_csv(content)
    _invalid("Upload a .xlsx or .csv file.")


def _read_csv(content: bytes) -> list[list]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [list(row) for row in csv.reader(io.StringIO(text), dialect)]


def _read_xlsx(content: bytes) -> list[list]:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        _invalid("That file could not be read as a spreadsheet.")
    sheet = workbook[workbook.sheetnames[0]]
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    workbook.close()
    return rows


# ── What the file says, checked against what exists ───────────────────────────


@dataclass
class RowOutcome:
    row: int
    action: str  # "create" | "error"
    name: str | None = None
    messages: list[str] = field(default_factory=list)
    chemical_id: UUID | None = None
    values: dict = field(default_factory=dict, repr=False)
    unknown_values: list[str] = field(default_factory=list, repr=False)


@dataclass
class ImportOutcome:
    rows: list[RowOutcome]
    unknown_lookup_values: list[str]
    ignored_columns: list[str]

    @property
    def to_create(self) -> int:
        return sum(1 for r in self.rows if r.action == "create")

    @property
    def errors(self) -> int:
        return sum(1 for r in self.rows if r.action == "error")


def _casefold_index(pairs):
    index: dict[str, list] = {}
    for key, value in pairs:
        if key:
            index.setdefault(key.strip().casefold(), []).append(value)
    return index


class _Lookups:
    """Everything a row is checked against, read once for the whole file."""

    def __init__(self, db: Session, company_id: UUID):
        from api.v1.partners.models import Partner
        from api.v1.products.models import UoM, UoMCategory
        from api.v1.substance_tracker.models import (
            ReferenceDomain,
            SubstanceReferenceValue,
        )

        from .models import (
            ChemContainer,
            ChemFate,
            ChemReceiptCondition,
            ChemStorageCondition,
            ChemStorageOption,
        )

        self.fate = _casefold_index(
            (r.name, r)
            for r in db.query(ChemFate).filter_by(company_id=company_id).all()
        )
        self.storage_condition = _casefold_index(
            (r.name, r)
            for r in db.query(ChemStorageCondition)
            .filter_by(company_id=company_id)
            .all()
        )
        self.storage_option = _casefold_index(
            (r.name, r)
            for r in db.query(ChemStorageOption).filter_by(company_id=company_id).all()
        )
        self.receipt_condition = _casefold_index(
            (r.name, r)
            for r in db.query(ChemReceiptCondition)
            .filter_by(company_id=company_id)
            .all()
        )
        self.container = _casefold_index(
            (r.name, r)
            for r in db.query(ChemContainer).filter_by(company_id=company_id).all()
        )

        storage_locations = (
            db.query(SubstanceReferenceValue)
            .filter_by(
                company_id=company_id,
                domain=ReferenceDomain.storage_location.value,
                is_active=True,
            )
            .all()
        )
        self.storage_location = _casefold_index((r.label, r) for r in storage_locations)

        # Real convertible units of mass/volume, from `products.uoms` --
        # `amount_received_unit_id`/`chemical_and_container_weight_unit_id`
        # FK there now, not `st_reference_value` (CLAUDE.md's `chem_inventory`
        # dependency notes). Narrowed to Weight/Volume, same as the frontend's
        # own `useMassVolumeUoms`.
        relevant_category_ids = [
            row.id
            for row in db.query(UoMCategory.id)
            .filter(
                UoMCategory.company_id == company_id,
                UoMCategory.name.in_(("Weight", "Volume")),
            )
            .all()
        ]
        units = (
            db.query(UoM)
            .filter(
                UoM.company_id == company_id,
                UoM.category_id.in_(relevant_category_ids),
                UoM.active.is_(True),
            )
            .all()
            if relevant_category_ids
            else []
        )
        self.unit = _casefold_index((r.name, r) for r in units)

        manufacturers = db.query(Partner).filter_by(company_id=company_id).all()
        self.manufacturer = _casefold_index((p.name, p) for p in manufacturers)

    def one(self, index: dict[str, list], label: str | None):
        """``(value_or_None, unknown_label_or_None)``."""
        if not label:
            return None, None
        hits = index.get(label.strip().casefold())
        if hits:
            return hits[0], None
        return None, label


def _check_row(number: int, cells: dict, lookups: _Lookups) -> RowOutcome:
    errors: list[str] = []
    unknowns: list[str] = []

    def parse(key: str, parser, label: str):
        try:
            return parser(cells.get(key))
        except ValueError:
            errors.append(f"{label}: “{cells.get(key)}” is not a valid value.")
            return None

    name = _text(cells.get("name"))
    outcome = RowOutcome(row=number, action="create", name=name)
    if not name:
        errors.append("Chemical Name is required.")

    # Fate is optional — a blank cell is not an error; an unrecognized label still is.
    fate, unknown = lookups.one(lookups.fate, _text(cells.get("fate")))
    if unknown:
        errors.append(f"Fate: “{unknown}” is not on the list.")

    storage_condition, unknown = lookups.one(
        lookups.storage_condition, _text(cells.get("storage_condition"))
    )
    if storage_condition is None:
        errors.append(
            f"Storage Condition: “{unknown}” is not on the list."
            if unknown
            else "Storage Condition is required."
        )

    storage_location, unknown = lookups.one(
        lookups.storage_location, _text(cells.get("storage_location"))
    )
    if storage_location is None:
        errors.append(
            f"Storage Location: “{unknown}” is not on the list."
            if unknown
            else "Storage Location is required."
        )

    option_names = [
        p.strip()
        for p in (_text(cells.get("storage_options")) or "").split(";")
        if p.strip()
    ]
    storage_options = []
    if not option_names:
        errors.append("Storage Options is required — at least one.")
    for option_name in option_names:
        option, unknown = lookups.one(lookups.storage_option, option_name)
        if option is None:
            errors.append(f"Storage Options: “{unknown}” is not on the list.")
        else:
            storage_options.append(option)

    manufacturer = None
    manufacturer_name = _text(cells.get("manufacturer"))
    if manufacturer_name:
        manufacturer, unknown = lookups.one(lookups.manufacturer, manufacturer_name)
        if manufacturer is None:
            errors.append(f"Manufacturer: “{unknown}” is not a known partner.")

    amount_received = parse("amount_received", _decimal, "Amount Received")
    if amount_received is not None and amount_received < 0:
        errors.append("Amount Received cannot be negative.")

    amount_unit_name = _text(cells.get("amount_received_unit"))
    amount_unit, unknown = lookups.one(lookups.unit, amount_unit_name)
    if unknown:
        unknowns.append(unknown)
    if amount_received is not None and amount_unit is None and amount_unit_name is None:
        errors.append("Amount Unit is required when Amount Received is set.")

    date_received = parse("date_received", _date, "Date Received")
    expiration_date = parse("expiration_date", _date, "Expiration Date")
    batch_lot_number = _text(cells.get("batch_lot_number"))
    department = _text(cells.get("department"))
    barcode = _text(cells.get("barcode"))
    comments = _text(cells.get("comments"))

    if errors:
        outcome.action = "error"
        outcome.messages = errors
        return outcome

    outcome.values = {
        "name": name,
        "fate_id": fate.id if fate else None,
        "storage_condition_id": storage_condition.id,
        "storage_location_id": storage_location.id,
        "storage_option_ids": [o.id for o in storage_options],
        "manufacturer_id": manufacturer.id if manufacturer else None,
        "batch_lot_number": batch_lot_number,
        "department": department,
        "date_received": date_received,
        "expiration_date": expiration_date,
        "amount_received": amount_received,
        "amount_received_unit_id": amount_unit.id if amount_unit else None,
        "barcode": barcode,
        "comments": comments,
    }
    outcome.unknown_values = unknowns
    outcome.messages = [f"“{u}” not found — left blank." for u in unknowns]
    return outcome


def check_file(
    db: Session, company_id: UUID, content: bytes, filename: str
) -> ImportOutcome:
    """Read the file and say what importing it would do. Writes nothing."""
    rows = _read_rows(content, filename)
    header_at = next(
        (i for i, row in enumerate(rows) if not all(_blank(c) for c in row)), None
    )
    if header_at is None:
        _invalid("That file is empty.")
    header = rows[header_at]

    positions: dict[str, int] = {}
    ignored: list[str] = []
    for index, cell in enumerate(header):
        label = _normal_header(cell)
        if not label:
            continue
        key = _BY_ALIAS.get(label)
        if key is None:
            ignored.append(str(cell).strip())
        elif key not in positions:
            positions[key] = index
    if "name" not in positions:
        found = ", ".join(str(c).strip() for c in header if not _blank(c)) or "nothing"
        _invalid(
            "The first row must be the column headings, with at least a "
            f"Chemical Name column. Found: {found}. Download the template to start from."
        )

    body = [
        (header_at + offset + 2, row)
        for offset, row in enumerate(rows[header_at + 1 :])
        if not all(_blank(c) for c in row)
    ]
    if not body:
        _invalid("That file has headings but no chemicals under them.")
    if len(body) > MAX_ROWS:
        _invalid(
            f"That file has {len(body)} chemicals. The limit is {MAX_ROWS} per "
            "file — split it and import the parts one after another."
        )

    lookups = _Lookups(db, company_id)
    outcomes = [
        _check_row(
            number,
            {key: (row[i] if i < len(row) else None) for key, i in positions.items()},
            lookups,
        )
        for number, row in body
    ]

    unknown_values: dict[str, str] = {}
    for r in outcomes:
        for label in r.unknown_values:
            unknown_values.setdefault(label.casefold(), label)

    return ImportOutcome(
        rows=outcomes,
        unknown_lookup_values=sorted(unknown_values.values(), key=str.casefold),
        ignored_columns=ignored,
    )


# ── Importing ─────────────────────────────────────────────────────────────────


def import_file(
    db: Session, company_id: UUID, content: bytes, filename: str
) -> ImportOutcome:
    """Check the file exactly as the preview did, then create the good rows.

    Each row is its own commit through `create_chemical`, which flushes and
    commits itself — a row the database refuses rolls back and takes nothing
    else with it, the same shape `substance_tracker`'s own import settled on
    after the savepoint-around-a-self-committing-call approach didn't work.
    """
    from .schemas import ChemicalCreate
    from .services import create_chemical

    outcome = check_file(db, company_id, content, filename)

    for row in outcome.rows:
        if row.action != "create":
            continue
        v = row.values
        try:
            chemical = create_chemical(
                db,
                ChemicalCreate(
                    name=v["name"],
                    fate_id=v["fate_id"],
                    storage_condition_id=v["storage_condition_id"],
                    storage_location_id=v["storage_location_id"],
                    storage_option_ids=v["storage_option_ids"],
                    manufacturer_id=v["manufacturer_id"],
                    batch_lot_number=v["batch_lot_number"],
                    department=v["department"],
                    date_received=v["date_received"],
                    expiration_date=v["expiration_date"],
                    amount_received=v["amount_received"],
                    amount_received_unit_id=v["amount_received_unit_id"],
                    barcode=v["barcode"],
                    comments=v["comments"],
                ),
                company_id=company_id,
            )
            row.chemical_id = chemical.id
        except HTTPException as exc:
            row.action = "error"
            row.messages = [str(exc.detail)]

    return outcome


# ── The template ──────────────────────────────────────────────────────────────


def template_workbook(db: Session, company_id: UUID) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = "Chemicals"
    bold = Font(bold=True)
    required = PatternFill("solid", start_color="FDE7DC")
    for index, col in enumerate(COLUMNS, start=1):
        cell = sheet.cell(
            row=1, column=index, value=f"{col.header} *" if col.required else col.header
        )
        cell.font = bold
        if col.required:
            cell.fill = required
        sheet.cell(
            row=2, column=index, value=col.example if col.example != "" else None
        )
        sheet.column_dimensions[cell.column_letter].width = max(16, len(col.header) + 4)
    sheet.freeze_panes = "A2"

    guide = book.create_sheet("How to fill it in")
    guide.append(["Column", "Required", "What to put in it"])
    for cell in guide[1]:
        cell.font = bold
    for col in COLUMNS:
        guide.append([col.header, "Yes" if col.required else "", col.hint])
    guide.column_dimensions["A"].width = 22
    guide.column_dimensions["B"].width = 10
    guide.column_dimensions["C"].width = 90
    for row in guide.iter_rows(min_row=2):
        row[2].alignment = Alignment(wrap_text=True, vertical="top")

    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
