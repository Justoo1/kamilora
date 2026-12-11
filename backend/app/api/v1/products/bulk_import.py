"""Bulk product import: a spreadsheet in, a preview, then the good rows created.

The shape follows the Test Management weight import (``weight_import.py``): one
function reads and checks the whole file and says, row by row, what it would
do; the import runs that same check again and then does it. Preview and import
cannot disagree, because there is only one set of rules.

Decisions the import is built around:

* **An Internal Reference that already exists is skipped**, not updated and
  not duplicated. So is a reference repeated further down the same file.
* **A category that does not exist goes into Default itself.** No category is
  ever created by an import; the preview lists the names it did not find, so
  a typo like "Reagnets" shows up before anything is written.
* **Good rows are imported and bad rows are left out.** The preview has
  already said how many of each; every row is created inside its own
  savepoint, so one that fails at the database cannot take the rest with it.
* Products are created through ``insert_product_template`` — the same rules a
  hand-made product goes through — in one transaction and one commit.
* **Opening stock is zero.** An import makes products, not stock: nothing has
  been received yet, so stock arrives the usual way, through a receipt. A
  quantity column in the sheet is reported as ignored.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

#: Bigger than this and the file should be split: the import is synchronous,
#: and a request that runs for minutes is one a browser gives up on.
MAX_ROWS = 2000
MAX_BYTES = 10 * 1024 * 1024
_CODE_MAX = 64  # default_code, barcode and vendor codes are String(64)
_NAME_MAX = 255


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── Columns ───────────────────────────────────────────────────────────────────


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
        "Name",
        ("name", "product name", "product"),
        required=True,
        hint="What the product is called.",
        example="Nitrile Gloves, Medium, box of 100",
    ),
    Column(
        "default_code",
        "Internal Reference",
        ("internal reference", "reference", "sku", "default code", "code", "item code"),
        hint="Your code for it. A row whose reference already exists is skipped.",
        example="GLV-M-100",
    ),
    Column(
        "barcode",
        "Barcode",
        ("barcode", "ean", "upc", "gtin"),
        hint="Must not belong to another product.",
    ),
    Column(
        "type",
        "Product Type",
        ("product type", "type"),
        hint="Goods or Service. Blank means Goods.",
        example="Goods",
    ),
    Column(
        "is_storable",
        "Track Inventory",
        ("track inventory", "storable", "is storable", "stocked"),
        hint="Yes or No. Blank means Yes for goods, No for a service.",
        example="Yes",
    ),
    Column(
        "tracking",
        "Tracking",
        ("tracking", "track by", "lots/serial numbers"),
        hint="None, Batch or Serial. Blank means None.",
        example="Batch",
    ),
    Column(
        "category",
        "Category",
        ("category", "product category"),
        hint="A category name or its full path, e.g. Default / Reagents. One that "
        "is not found, or a blank cell, puts the product in Default.",
        example="PPE",
    ),
    Column(
        "uom",
        "Unit of Measure",
        ("unit of measure", "uom", "unit"),
        hint="An existing unit, e.g. Units, kg, L. Blank means Units.",
        example="Units",
    ),
    Column(
        "uom_po",
        "Purchase Unit",
        ("purchase unit", "purchase uom", "purchase unit of measure"),
        hint="Blank means the same as Unit of Measure.",
    ),
    Column(
        "list_price",
        "Sales Price",
        ("sales price", "price", "list price", "sale price"),
        example=12.5,
    ),
    Column(
        "standard_price",
        "Cost",
        ("cost", "standard price", "cost price", "unit cost"),
        example=7.25,
    ),
    Column(
        "sale_ok",
        "Can be Sold",
        ("can be sold", "sale ok", "sellable"),
        hint="Yes or No. Blank means Yes.",
        example="Yes",
    ),
    Column(
        "purchase_ok",
        "Can be Purchased",
        ("can be purchased", "purchase ok", "purchasable"),
        hint="Yes or No. Blank means Yes.",
        example="Yes",
    ),
    Column(
        "units_per_batch",
        "Units per Batch",
        ("units per batch", "batch size", "pack size"),
        hint="How many units one batch holds, for products received in batches.",
        example=100,
    ),
    Column("description", "Description", ("description", "notes", "internal notes")),
    Column(
        "vendor",
        "Vendor",
        ("vendor", "supplier"),
        hint="An existing vendor, by name or reference. Adds a vendor price.",
    ),
    Column(
        "vendor_price",
        "Vendor Price",
        ("vendor price", "purchase price", "supplier price"),
    ),
    Column(
        "vendor_code",
        "Vendor Product Code",
        ("vendor product code", "vendor code", "supplier code"),
    ),
    Column(
        "lead_time",
        "Lead Time (days)",
        ("lead time (days)", "lead time", "delivery lead time", "delay"),
        hint="Days from order to delivery, for the vendor price.",
    ),
)

_BY_ALIAS = {
    alias: col.key for col in COLUMNS for alias in (col.header.lower(), *col.aliases)
}


def _normal_header(value) -> str:
    """ "Name *", "  internal   Reference " and "Internal Reference" are one."""
    text = str(value or "").replace("*", "").strip().lower()
    return " ".join(text.split())


# ── Reading the file ──────────────────────────────────────────────────────────


def _read_rows(content: bytes, filename: str) -> list[list]:
    if len(content) > MAX_BYTES:
        _invalid(
            f"That file is {len(content) // (1024 * 1024)} MB. The limit is "
            f"{MAX_BYTES // (1024 * 1024)} MB — split it into smaller files."
        )
    lowered = (filename or "").lower()
    if lowered.endswith(".xls"):
        # Naming it beats "could not read file": the fix is a re-save, and the
        # person holding the file is the only one who can do it.
        _invalid(
            "That is the old .xls format. Save it as .xlsx or .csv and upload it again."
        )
    if lowered.endswith((".xlsx", ".xlsm")):
        # An .xlsx is a zip archive. Checked on the bytes, so a renamed file is
        # refused plainly instead of failing somewhere inside the parser.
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
        # Sheets saved on Windows are often cp1252, and one "µ" in a product
        # name is enough to break a strict decode.
        text = content.decode("cp1252", errors="replace")
    # Comma or semicolon: a European Excel writes semicolons.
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
    # The first sheet: the template's second sheet is the list of valid values.
    sheet = workbook[workbook.sheetnames[0]]
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    workbook.close()
    return rows


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


# ── Parsing one cell ──────────────────────────────────────────────────────────


def _text(value) -> str | None:
    if _blank(value):
        return None
    if isinstance(value, float) and value.is_integer():
        # 4006381333931 read from Excel is a float; its text must not be
        # "4006381333931.0".
        value = int(value)
    return str(value).strip()


def _decimal(value) -> Decimal | None:
    if _blank(value):
        return None
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, int | float | Decimal):
        return Decimal(str(value))
    text = str(value).strip().replace(" ", "")
    for symbol in ("$", "€", "£", "₵", "GH₵", "GHS", "USD"):
        text = text.replace(symbol, "")
    if "," in text and "." in text:
        text = text.replace(",", "")  # 1,234.50
    elif text.count(",") == 1 and len(text.split(",")[1]) <= 2:
        text = text.replace(",", ".")  # 12,50 — a decimal comma
    else:
        text = text.replace(",", "")
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError from None


_TRUE = {"yes", "y", "true", "1", "x", "✓"}
_FALSE = {"no", "n", "false", "0", ""}


def _bool(value) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return bool(value)
    text = str(value).strip().lower()
    if not text:
        return None
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError


def _product_type(value):
    from .models import ProductType

    text = (_text(value) or "").lower()
    if text in (
        "",
        "goods",
        "good",
        "consumable",
        "consu",
        "product",
        "storable",
        "physical",
    ):
        return ProductType.consu
    if text in ("service", "services"):
        return ProductType.service
    raise ValueError


def _tracking(value):
    from .models import ProductTracking

    text = (_text(value) or "").lower()
    if text in ("", "none", "no", "quantity", "by quantity"):
        return ProductTracking.none
    if text in ("batch", "lot", "by batch", "by lot", "batches", "lots"):
        return ProductTracking.lot
    if text in (
        "serial",
        "by serial",
        "serial number",
        "serials",
        "unique serial number",
    ):
        return ProductTracking.serial
    raise ValueError


# ── What the file says, checked against what exists ───────────────────────────


@dataclass
class RowOutcome:
    row: int
    action: str  # "create" | "skip" | "error"
    name: str | None = None
    default_code: str | None = None
    category: str | None = None
    messages: list[str] = field(default_factory=list)
    product_id: UUID | None = None
    # Parsed values, for the import. Not returned to the client.
    values: dict = field(default_factory=dict, repr=False)


@dataclass
class ImportOutcome:
    rows: list[RowOutcome]
    unknown_categories: list[str]
    ignored_columns: list[str]

    @property
    def to_create(self) -> int:
        return sum(1 for r in self.rows if r.action == "create")

    @property
    def to_skip(self) -> int:
        return sum(1 for r in self.rows if r.action == "skip")

    @property
    def errors(self) -> int:
        return sum(1 for r in self.rows if r.action == "error")


def _casefold_index(pairs) -> dict[str, list]:
    index: dict[str, list] = {}
    for key, value in pairs:
        if key:
            index.setdefault(key.strip().casefold(), []).append(value)
    return index


class _Lookups:
    """Everything a row is checked against, read once for the whole file."""

    def __init__(self, db: Session, company_id: UUID):
        from api.v1.partners.models import Partner

        from .models import ProductCategory, ProductVariant, UoM
        from .services import _default_category, _default_uom

        self.default_category = _default_category(db, company_id)
        self.default_uom = _default_uom(db, company_id)

        categories = db.query(ProductCategory).filter_by(company_id=company_id).all()
        self.category_by_path = {
            (c.complete_name or c.name).casefold(): c for c in categories
        }
        self.category_by_name = _casefold_index((c.name, c) for c in categories)

        uoms = db.query(UoM).filter_by(company_id=company_id, active=True).all()
        self.uom_by_name = _casefold_index((u.name, u) for u in uoms)

        vendors = (
            db.query(Partner).filter_by(company_id=company_id, is_vendor=True).all()
        )
        self.vendor_by_ref = _casefold_index((p.ref, p) for p in vendors if p.ref)
        self.vendor_by_name = _casefold_index((p.name, p) for p in vendors)

        # Archived products included: skipping an archived reference beats
        # quietly creating a second product that shares it.
        variants = (
            db.query(ProductVariant.default_code, ProductVariant.barcode)
            .filter(ProductVariant.company_id == company_id)
            .all()
        )
        self.codes = {c.strip().casefold() for c, _ in variants if c}
        self.barcodes = {b.strip() for _, b in variants if b}


def _resolve_category(lookups: _Lookups, raw: str):
    """Resolve a category cell to ``(category, display path, error, unknown)``.

    An existing category by its full path, or by a name only one category has.
    A category that does not exist sends the product to Default itself —
    nothing is created — and ``unknown`` carries the name as typed so the
    preview can say which names were not found. ``category`` is None for a
    blank cell, which the create path also files under Default.
    """
    root = lookups.default_category
    default_path = (root.complete_name or root.name) if root is not None else None
    parts = [p.strip() for p in raw.replace("\\", "/").split("/") if p.strip()]
    if not parts:
        return None, default_path, None, None
    path = " / ".join(parts)
    found = lookups.category_by_path.get(path.casefold())
    if found is not None:
        return found, found.complete_name or found.name, None, None
    if len(parts) == 1:
        named = lookups.category_by_name.get(parts[0].casefold(), [])
        if len(named) == 1:
            return named[0], named[0].complete_name or named[0].name, None, None
        if len(named) > 1:
            paths = ", ".join(sorted(c.complete_name or c.name for c in named))
            return (
                None,
                None,
                f"Category: “{parts[0]}” is the name of several categories "
                f"({paths}). Use the full path.",
                None,
            )
    return root, default_path, None, path


def _one(index: dict[str, list], key: str | None):
    """The single match for ``key``: ``(match, None)``, ``(None, "none")`` or
    ``(None, "many")``."""
    if not key:
        return None, None
    hits = index.get(key.casefold(), [])
    if len(hits) == 1:
        return hits[0], None
    return None, "many" if hits else "none"


def _check_row(
    number: int,
    cells: dict,
    lookups: _Lookups,
    seen_codes: dict[str, int],
    seen_barcodes: dict[str, int],
) -> RowOutcome:
    from .models import ProductTracking, ProductType

    errors: list[str] = []

    def parse(key: str, parser, label: str):
        try:
            return parser(cells.get(key))
        except ValueError:
            errors.append(f"{label}: “{cells.get(key)}” is not a valid value.")
            return None

    name = _text(cells.get("name"))
    code = _text(cells.get("default_code"))
    outcome = RowOutcome(row=number, action="create", name=name, default_code=code)

    if not name:
        errors.append("Name is required.")
    elif len(name) > _NAME_MAX:
        errors.append(f"Name is longer than {_NAME_MAX} characters.")

    if code:
        if len(code) > _CODE_MAX:
            errors.append(f"Internal Reference is longer than {_CODE_MAX} characters.")
        elif code.casefold() in lookups.codes:
            outcome.action = "skip"
            outcome.messages.append(f"Internal Reference {code} already exists.")
            return outcome
        elif code.casefold() in seen_codes:
            outcome.action = "skip"
            outcome.messages.append(
                f"Internal Reference {code} is already on row {seen_codes[code.casefold()]}."
            )
            return outcome

    barcode = _text(cells.get("barcode"))
    if barcode:
        if len(barcode) > _CODE_MAX:
            errors.append(f"Barcode is longer than {_CODE_MAX} characters.")
        elif barcode in lookups.barcodes:
            errors.append(f"Barcode {barcode} already belongs to another product.")
        elif barcode in seen_barcodes:
            errors.append(
                f"Barcode {barcode} is already on row {seen_barcodes[barcode]}."
            )

    kind = parse("type", _product_type, "Product Type")
    storable = parse("is_storable", _bool, "Track Inventory")
    tracking = parse("tracking", _tracking, "Tracking")
    if storable is None and kind is not None:
        # An inventory import: goods are stocked unless the sheet says not.
        storable = kind != ProductType.service
    if kind == ProductType.service and (
        storable or tracking not in (None, ProductTracking.none)
    ):
        errors.append(
            "A service cannot track inventory or be tracked by batch or serial."
        )
    if tracking not in (None, ProductTracking.none) and storable is False:
        errors.append("Tracking by batch or serial needs Track Inventory set to Yes.")

    category, category_path, category_error, unknown_category = _resolve_category(
        lookups, _text(cells.get("category")) or ""
    )
    if category_error:
        errors.append(category_error)
    outcome.category = category_path

    uom = lookups.default_uom
    uom_name = _text(cells.get("uom"))
    if uom_name:
        uom, problem = _one(lookups.uom_by_name, uom_name)
        if problem:
            errors.append(
                f"Unit of Measure: “{uom_name}” "
                + (
                    "is not a unit here."
                    if problem == "none"
                    else "matches several units."
                )
            )
    uom_po = uom
    po_name = _text(cells.get("uom_po"))
    if po_name:
        uom_po, problem = _one(lookups.uom_by_name, po_name)
        if problem:
            errors.append(
                f"Purchase Unit: “{po_name}” "
                + (
                    "is not a unit here."
                    if problem == "none"
                    else "matches several units."
                )
            )
    if uom is not None and uom_po is not None and uom.category_id != uom_po.category_id:
        errors.append(
            f"Purchase Unit {uom_po.name} and Unit of Measure {uom.name} must measure "
            "the same thing."
        )
    if uom is None and not errors:
        errors.append("No unit of measure is set up yet.")

    list_price = parse("list_price", _decimal, "Sales Price")
    cost = parse("standard_price", _decimal, "Cost")
    batch = parse("units_per_batch", _decimal, "Units per Batch")
    for label, amount in (
        ("Sales Price", list_price),
        ("Cost", cost),
        ("Units per Batch", batch),
    ):
        if amount is not None and amount < 0:
            errors.append(f"{label} cannot be negative.")
    sale_ok = parse("sale_ok", _bool, "Can be Sold")
    purchase_ok = parse("purchase_ok", _bool, "Can be Purchased")

    vendor = None
    vendor_name = _text(cells.get("vendor"))
    vendor_price = parse("vendor_price", _decimal, "Vendor Price")
    vendor_code = _text(cells.get("vendor_code"))
    lead_time = parse("lead_time", _decimal, "Lead Time (days)")
    if vendor_name:
        vendor, problem = _one(lookups.vendor_by_ref, vendor_name)
        if vendor is None:
            vendor, problem = _one(lookups.vendor_by_name, vendor_name)
        if vendor is None:
            errors.append(
                f"Vendor: “{vendor_name}” "
                + (
                    "is not a vendor here."
                    if problem == "none"
                    else "matches several vendors — use their reference."
                )
            )
    elif vendor_price is not None or vendor_code or lead_time is not None:
        errors.append("Vendor Price, Vendor Product Code and Lead Time need a Vendor.")
    if vendor_price is not None and vendor_price < 0:
        errors.append("Vendor Price cannot be negative.")
    if vendor_code and len(vendor_code) > _CODE_MAX:
        errors.append(f"Vendor Product Code is longer than {_CODE_MAX} characters.")
    if lead_time is not None and (lead_time < 0 or lead_time != int(lead_time)):
        errors.append("Lead Time must be a whole number of days.")

    if errors:
        outcome.action = "error"
        outcome.messages = errors
        return outcome

    if code:
        seen_codes[code.casefold()] = number
    if barcode:
        seen_barcodes[barcode] = number
    outcome.values = {
        "name": name,
        "default_code": code,
        "barcode": barcode,
        "type": kind,
        "is_storable": bool(storable),
        "tracking": tracking or ProductTracking.none,
        "category": category,
        "unknown_category": unknown_category,
        "uom": uom,
        "uom_po": uom_po,
        "list_price": list_price,
        "standard_price": cost,
        "units_per_batch": batch,
        "sale_ok": True if sale_ok is None else sale_ok,
        "purchase_ok": True if purchase_ok is None else purchase_ok,
        "description": _text(cells.get("description")),
        "vendor": vendor,
        "vendor_price": vendor_price,
        "vendor_code": vendor_code,
        "lead_time": int(lead_time) if lead_time is not None else None,
    }
    if unknown_category:
        outcome.messages.append(
            f"Category “{unknown_category}” not found — goes into {category_path}."
        )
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
            "The first row must be the column headings, with at least a Name "
            f"column. Found: {found}. Download the template to start from."
        )

    body = [
        (header_at + offset + 2, row)
        for offset, row in enumerate(rows[header_at + 1 :])
        if not all(_blank(c) for c in row)
    ]
    if not body:
        _invalid("That file has headings but no products under them.")
    if len(body) > MAX_ROWS:
        _invalid(
            f"That file has {len(body)} products. The limit is {MAX_ROWS} per "
            "file — split it and import the parts one after another."
        )

    lookups = _Lookups(db, company_id)
    seen_codes: dict[str, int] = {}
    seen_barcodes: dict[str, int] = {}
    outcomes = []
    for number, row in body:
        cells = {
            key: (row[i] if i < len(row) else None) for key, i in positions.items()
        }
        outcomes.append(_check_row(number, cells, lookups, seen_codes, seen_barcodes))

    # Names that matched no category, once each as first typed: those
    # products go into Default, and the preview says which names they were.
    unknown: dict[str, str] = {}
    for r in outcomes:
        name = r.values.get("unknown_category")
        if r.action == "create" and name:
            unknown.setdefault(name.casefold(), name)
    return ImportOutcome(
        rows=outcomes,
        unknown_categories=sorted(unknown.values(), key=str.casefold),
        ignored_columns=ignored,
    )


# ── Importing ─────────────────────────────────────────────────────────────────


def import_file(
    db: Session,
    company_id: UUID,
    content: bytes,
    filename: str,
) -> ImportOutcome:
    """Check the file exactly as the preview did, then create the good rows.

    Each row in its own savepoint, one commit at the end: a row the database
    refuses (a barcode someone else just used, say) is reported as an error on
    that row, and every other row still goes in.
    """
    from core.db import safe_commit

    from .models import ProductSupplier
    from .schemas import ProductTemplateCreate
    from .services import insert_product_template

    outcome = check_file(db, company_id, content, filename)

    for row in outcome.rows:
        if row.action != "create":
            continue
        v = row.values
        # None files it under Default, which is where a blank or unknown
        # category goes.
        categ_id = v["category"].id if v["category"] is not None else None
        try:
            with db.begin_nested():
                template = insert_product_template(
                    db,
                    company_id,
                    ProductTemplateCreate(
                        name=v["name"],
                        type=v["type"],
                        is_storable=v["is_storable"],
                        tracking=v["tracking"],
                        units_per_batch=v["units_per_batch"],
                        categ_id=categ_id,
                        uom_id=v["uom"].id,
                        uom_po_id=v["uom_po"].id,
                        list_price=v["list_price"],
                        standard_price=v["standard_price"],
                        sale_ok=v["sale_ok"],
                        purchase_ok=v["purchase_ok"],
                        description=v["description"],
                        default_code=v["default_code"],
                        barcode=v["barcode"],
                    ),
                )
                if v["vendor"] is not None:
                    db.add(
                        ProductSupplier(
                            company_id=company_id,
                            partner_id=v["vendor"].id,
                            product_tmpl_id=template.id,
                            product_code=v["vendor_code"],
                            price=v["vendor_price"] or Decimal("0"),
                            delay=v["lead_time"] if v["lead_time"] is not None else 1,
                        )
                    )
                db.flush()
            row.product_id = template.id
        except HTTPException as exc:
            row.action = "error"
            row.messages = [str(exc.detail)]
        except (IntegrityError, DataError):
            row.action = "error"
            row.messages = [
                "The database refused this row — most likely its barcode was "
                "taken while the file was being imported."
            ]

    safe_commit(db)
    return outcome


# ── The template ──────────────────────────────────────────────────────────────


def template_workbook(db: Session, company_id: UUID) -> bytes:
    """An .xlsx to fill in: the columns with an example row, and a second sheet
    of the values this tenant actually has — its categories, units and
    vendors — so nobody has to guess how "Reagents" is spelled here."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    from api.v1.partners.models import Partner

    from .models import ProductCategory, UoM

    book = Workbook()
    sheet = book.active
    sheet.title = "Products"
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
        sheet.column_dimensions[cell.column_letter].width = max(14, len(col.header) + 4)
    sheet.column_dimensions["A"].width = 38
    sheet.freeze_panes = "A2"

    # Drop-downs for the fixed choices, so a typo cannot get in at all.
    letter = {
        col.key: sheet.cell(row=1, column=i).column_letter
        for i, col in enumerate(COLUMNS, start=1)
    }
    for key, choices in (
        ("type", "Goods,Service"),
        ("is_storable", "Yes,No"),
        ("tracking", "None,Batch,Serial"),
        ("sale_ok", "Yes,No"),
        ("purchase_ok", "Yes,No"),
    ):
        rule = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True)
        sheet.add_data_validation(rule)
        rule.add(f"{letter[key]}2:{letter[key]}{MAX_ROWS + 1}")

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

    lists = book.create_sheet("Your categories, units, vendors")
    lists.append(["Categories", "Units of Measure", "Vendors"])
    for cell in lists[1]:
        cell.font = bold
    categories = sorted(
        (c.complete_name or c.name)
        for c in db.query(ProductCategory).filter_by(company_id=company_id).all()
    )
    units = sorted(
        u.name
        for u in db.query(UoM).filter_by(company_id=company_id, active=True).all()
    )
    vendors = sorted(
        p.name
        for p in db.query(Partner)
        .filter_by(company_id=company_id, is_vendor=True)
        .all()
    )
    for i in range(max(len(categories), len(units), len(vendors))):
        lists.append(
            [
                categories[i] if i < len(categories) else None,
                units[i] if i < len(units) else None,
                vendors[i] if i < len(vendors) else None,
            ]
        )
    for column in ("A", "B", "C"):
        lists.column_dimensions[column].width = 36

    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
