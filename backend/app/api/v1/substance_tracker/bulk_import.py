"""Bulk substance import: a spreadsheet in, a preview, then the good rows created.

Mirrors ``products/bulk_import.py``'s shape (read once, check every row,
preview and import share the same check so they cannot disagree), with one
structural difference: a substance's number and barcode are always
server-assigned, so there is no "reference already exists" case and no
``skip`` action — a syntactically valid row is always ``create``.

Reference-value cells (unit, container, storage condition, storage location)
that match nothing are not an error: the field is left blank and the label is
reported in ``unknown_reference_values``, since unlike products' "Default"
category there is no catch-all bucket for, say, a storage location to fall
back to.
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

from .domain.custody import DeaSchedule, SubstanceKind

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
        "kind",
        "Register",
        ("register", "kind", "type"),
        required=True,
        hint="Test Article, Reagent, Controlled or Veterinary.",
        example="Reagent",
    ),
    Column(
        "name",
        "Name",
        ("name", "substance name"),
        hint="Required unless Register is Controlled, which picks its name "
        "from Controlled Substance Names instead (see that column).",
        example="Sodium Chloride 0.9%",
    ),
    Column(
        "controlled_name",
        "Controlled Substance Name",
        ("controlled substance name", "drug name"),
        hint="Required only when Register is Controlled — an existing name "
        "from the Controlled Substance Names list.",
    ),
    Column(
        "dea_schedule",
        "DEA Schedule",
        ("dea schedule", "schedule"),
        hint="Required only when Register is Controlled: I, II, III, IV or V.",
        example="II",
    ),
    Column("client", "Client", ("client", "customer")),
    Column("manufacturer", "Manufacturer", ("manufacturer",)),
    Column(
        "batch_lot_number",
        "Batch/Lot Number",
        ("batch/lot number", "lot number", "batch number"),
    ),
    Column("catalog_number", "Catalog Number", ("catalog number", "catlog number")),
    Column(
        "amount_received",
        "Amount Received",
        ("amount received", "quantity received"),
        example=500,
    ),
    Column("amount_received_unit", "Amount Unit", ("amount unit", "unit")),
    Column("container", "Container", ("container",)),
    Column("storage_condition", "Storage Condition", ("storage condition",)),
    Column("storage_location", "Storage Location", ("storage location",)),
    Column("date_received", "Date Received", ("date received",), example="2026-01-15"),
    Column("expiration_date", "Expiration Date", ("expiration date", "expiry date")),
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
    text = str(value).strip().replace(",", "")
    try:
        return Decimal(text)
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


def _kind(value) -> SubstanceKind:
    text = (_text(value) or "").strip().lower()
    aliases = {
        "test article": SubstanceKind.test_article,
        "test substance": SubstanceKind.test_article,
        "test_article": SubstanceKind.test_article,
        "reagent": SubstanceKind.reagent,
        "controlled": SubstanceKind.controlled,
        "controlled substance": SubstanceKind.controlled,
        "veterinary": SubstanceKind.veterinary,
        "veterinary medicine": SubstanceKind.veterinary,
        "vet": SubstanceKind.veterinary,
    }
    if text not in aliases:
        raise ValueError
    return aliases[text]


def _dea_schedule(value) -> DeaSchedule | None:
    if _blank(value):
        return None
    text = (_text(value) or "").strip().lower()
    if text.startswith("schedule "):
        text = text[len("schedule ") :].strip()
    if text not in {"i", "ii", "iii", "iv", "v"}:
        raise ValueError
    return DeaSchedule(text)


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
    kind: str | None = None
    name: str | None = None
    batch_lot_number: str | None = None
    messages: list[str] = field(default_factory=list)
    substance_id: UUID | None = None
    values: dict = field(default_factory=dict, repr=False)
    #: Reference-value labels this row gave that matched nothing — the field
    #: was left blank. Not returned to the client row-by-row; folded into the
    #: result's `unknown_reference_values` instead.
    unknown_values: list[str] = field(default_factory=list, repr=False)


@dataclass
class ImportOutcome:
    rows: list[RowOutcome]
    unknown_reference_values: list[str]
    ignored_columns: list[str]

    @property
    def to_create(self) -> int:
        return sum(1 for r in self.rows if r.action == "create")

    @property
    def to_skip(self) -> int:
        return 0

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

        from .models import ReferenceDomain, SubstanceReferenceValue

        values = (
            db.query(SubstanceReferenceValue)
            .filter_by(company_id=company_id, is_active=True)
            .all()
        )
        self.by_domain: dict[str, dict[str, list]] = {}
        for v in values:
            self.by_domain.setdefault(v.domain, {}).setdefault(
                v.label.strip().casefold(), []
            ).append(v)
        self.ReferenceDomain = ReferenceDomain

        partners = db.query(Partner).filter_by(company_id=company_id).all()
        self.partner_by_name = _casefold_index((p.name, p) for p in partners)

        # Real convertible units of mass/volume, from `products.uoms` --
        # `amount_received_unit_id` FKs there now, not `st_reference_value`
        # (CLAUDE.md's `substance_tracker` dependency notes). Narrowed to
        # Weight/Volume, same as `chem_inventory`'s own import and the
        # frontend's `useMassVolumeUoms`.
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
        self.unit = _casefold_index((u.name, u) for u in units)

    def one(self, domain: str, label: str | None):
        """``(value_or_None, unknown_label_or_None)``. No match and no
        ambiguity handling beyond "first match" — these pick-lists are small
        and curated, unlike products' categories/vendors."""
        if not label:
            return None, None
        hits = self.by_domain.get(domain, {}).get(label.strip().casefold())
        if hits:
            return hits[0], None
        return None, label

    def one_unit(self, label: str | None):
        """Same shape as `.one()`, against the UoM-backed `self.unit` index
        rather than `self.by_domain`."""
        if not label:
            return None, None
        hits = self.unit.get(label.strip().casefold())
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

    kind = parse("kind", _kind, "Register")
    outcome = RowOutcome(row=number, action="create", kind=kind.value if kind else None)

    name = _text(cells.get("name"))
    controlled_name = _text(cells.get("controlled_name"))
    dea_schedule = parse("dea_schedule", _dea_schedule, "DEA Schedule")
    name_ref = None

    if kind is SubstanceKind.controlled:
        if not controlled_name:
            errors.append(
                "Controlled Substance Name is required when Register is Controlled."
            )
        else:
            name_ref, unknown = lookups.one(
                lookups.ReferenceDomain.controlled_substance_name.value, controlled_name
            )
            if unknown:
                errors.append(
                    f"Controlled Substance Name: “{unknown}” is not on the "
                    "curated list — add it there first."
                )
        if dea_schedule is None:
            errors.append("DEA Schedule is required when Register is Controlled.")
    else:
        if not name:
            errors.append("Name is required.")
        if cells.get("dea_schedule") is not None and not _blank(
            cells.get("dea_schedule")
        ):
            errors.append("DEA Schedule only applies to the Controlled register.")

    outcome.name = name or controlled_name

    client_name = _text(cells.get("client"))
    client = None
    if client_name:
        hits = lookups.partner_by_name.get(client_name.casefold())
        client = hits[0] if hits else None
        if client is None:
            errors.append(f"Client: “{client_name}” is not a known partner.")

    manufacturer_name = _text(cells.get("manufacturer"))
    manufacturer = None
    if manufacturer_name:
        hits = lookups.partner_by_name.get(manufacturer_name.casefold())
        manufacturer = hits[0] if hits else None
        if manufacturer is None:
            errors.append(
                f"Manufacturer: “{manufacturer_name}” is not a known partner."
            )

    batch_lot_number = _text(cells.get("batch_lot_number"))
    outcome.batch_lot_number = batch_lot_number
    catalog_number = _text(cells.get("catalog_number"))

    amount_received = parse("amount_received", _decimal, "Amount Received")
    if amount_received is not None and amount_received < 0:
        errors.append("Amount Received cannot be negative.")

    amount_unit_name = _text(cells.get("amount_received_unit"))
    amount_unit, unknown = lookups.one_unit(amount_unit_name)
    if unknown:
        unknowns.append(unknown)
    if amount_received is not None and amount_unit is None and amount_unit_name is None:
        errors.append("Amount Unit is required when Amount Received is set.")

    container_name = _text(cells.get("container"))
    container, unknown = lookups.one(
        lookups.ReferenceDomain.container.value, container_name
    )
    if unknown:
        unknowns.append(unknown)

    storage_condition_name = _text(cells.get("storage_condition"))
    storage_condition, unknown = lookups.one(
        lookups.ReferenceDomain.storage_condition.value, storage_condition_name
    )
    if unknown:
        unknowns.append(unknown)

    storage_location_name = _text(cells.get("storage_location"))
    storage_location, unknown = lookups.one(
        lookups.ReferenceDomain.storage_location.value, storage_location_name
    )
    if unknown:
        unknowns.append(unknown)

    date_received = parse("date_received", _date, "Date Received")
    expiration_date = parse("expiration_date", _date, "Expiration Date")
    comments = _text(cells.get("comments"))

    if errors:
        outcome.action = "error"
        outcome.messages = errors
        return outcome

    outcome.values = {
        "kind": kind,
        "name": name,
        "name_ref_id": name_ref.id if name_ref else None,
        "dea_schedule": dea_schedule,
        "manufacturer_id": manufacturer.id if manufacturer else None,
        "client_id": client.id if client else None,
        "batch_lot_number": batch_lot_number,
        "catalog_number": catalog_number,
        "amount_received": amount_received,
        "amount_received_unit_id": amount_unit.id if amount_unit else None,
        "container_id": container.id if container else None,
        "storage_condition_id": storage_condition.id if storage_condition else None,
        "storage_location_id": storage_location.id if storage_location else None,
        "date_received": date_received,
        "expiration_date": expiration_date,
        "comments": comments,
    }
    outcome.unknown_values = unknowns
    outcome.messages = [f"“{u}” not found — left blank." for u in unknowns]
    return outcome


def check_file(
    db: Session,
    company_id: UUID,
    content: bytes,
    filename: str,
    *,
    held_permissions: frozenset[str] | None = None,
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
    if "kind" not in positions:
        found = ", ".join(str(c).strip() for c in header if not _blank(c)) or "nothing"
        _invalid(
            "The first row must be the column headings, with at least a "
            f"Register column. Found: {found}. Download the template to start from."
        )

    body = [
        (header_at + offset + 2, row)
        for offset, row in enumerate(rows[header_at + 1 :])
        if not all(_blank(c) for c in row)
    ]
    if not body:
        _invalid("That file has headings but no substances under them.")
    if len(body) > MAX_ROWS:
        _invalid(
            f"That file has {len(body)} substances. The limit is {MAX_ROWS} per "
            "file — split it and import the parts one after another."
        )

    lookups = _Lookups(db, company_id)
    outcomes = []
    for number, row in body:
        cells = {
            key: (row[i] if i < len(row) else None) for key, i in positions.items()
        }
        outcome = _check_row(number, cells, lookups)
        if (
            outcome.action == "create"
            and outcome.values.get("kind") is SubstanceKind.controlled
            and held_permissions is not None
            and "manage_controlled" not in held_permissions
        ):
            outcome.action = "error"
            outcome.messages = [
                "Controlled substances require the Controlled Substance "
                "Manager role to import."
            ]
        outcomes.append(outcome)

    unknown_values: dict[str, str] = {}
    for r in outcomes:
        for label in r.unknown_values:
            unknown_values.setdefault(label.casefold(), label)

    return ImportOutcome(
        rows=outcomes,
        unknown_reference_values=sorted(unknown_values.values(), key=str.casefold),
        ignored_columns=ignored,
    )


# ── Importing ─────────────────────────────────────────────────────────────────


def import_file(
    db: Session,
    company_id: UUID,
    content: bytes,
    filename: str,
    *,
    actor_id: UUID | None,
    held_permissions: frozenset[str],
) -> ImportOutcome:
    """Check the file exactly as the preview did, then create the good rows.

    Each row is its own commit through ``create_substance`` — a row the
    database refuses rolls back and takes nothing else with it, and every
    other row still goes in.
    """
    from .schemas import SubstanceCreate
    from .services import substances as substances_service

    outcome = check_file(
        db, company_id, content, filename, held_permissions=held_permissions
    )

    for row in outcome.rows:
        if row.action != "create":
            continue
        v = row.values
        try:
            # `create_substance` is already a complete transactional unit —
            # it flushes, writes the Chatter entry, and commits itself. A
            # savepoint around it (the products-import shape) would need a
            # commit-free variant of creation that doesn't exist here, so
            # each row is its own commit instead of one commit for the whole
            # file. `safe_commit`/`safe_flush` already roll back and raise
            # HTTPException on a DB error, leaving the session clean for the
            # next row.
            substance = substances_service.create_substance(
                db,
                SubstanceCreate(
                    kind=v["kind"],
                    name=v["name"],
                    name_ref_id=v["name_ref_id"],
                    dea_schedule=v["dea_schedule"],
                    manufacturer_id=v["manufacturer_id"],
                    client_id=v["client_id"],
                    batch_lot_number=v["batch_lot_number"],
                    catalog_number=v["catalog_number"],
                    amount_received=v["amount_received"],
                    amount_received_unit_id=v["amount_received_unit_id"],
                    container_id=v["container_id"],
                    storage_condition_id=v["storage_condition_id"],
                    storage_location_id=v["storage_location_id"],
                    date_received=v["date_received"],
                    expiration_date=v["expiration_date"],
                    comments=v["comments"],
                ),
                company_id=company_id,
                actor_id=actor_id,
            )
            row.substance_id = substance.id
        except HTTPException as exc:
            row.action = "error"
            row.messages = [str(exc.detail)]

    return outcome


# ── The template ──────────────────────────────────────────────────────────────


def template_workbook(db: Session, company_id: UUID) -> bytes:
    """An .xlsx to fill in: the columns with an example row and how to fill
    each one. Server-assigned fields (number, barcode) are not on the sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = "Substances"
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
    guide.column_dimensions["A"].width = 26
    guide.column_dimensions["B"].width = 10
    guide.column_dimensions["C"].width = 90
    for row in guide.iter_rows(min_row=2):
        row[2].alignment = Alignment(wrap_text=True, vertical="top")

    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
