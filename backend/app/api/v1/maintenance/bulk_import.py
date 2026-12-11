"""Equipment CSV/XLSX import: download template -> upload -> preview
create/error -> confirm (spec §6.5).

An unresolved lookup label (team/vendor/owner/technician) is reported in
`unknown_reference_values` but does NOT fail the row — there is no "Default"
bucket to fall back to, and the field is simply left blank, per the user's
explicit call for this behaviour in `substance_tracker_ui_spec.md`'s
companion decision (reused here for consistency). A missing/unknown
`category`, on the other hand, IS a row error: every equipment row needs a
category to receive an asset number at all.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import MtCategoryCounter, MtEquipment, MtEquipmentCategory, MtTeam
from .schemas import EquipmentCreate
from .services.equipment import issue_asset_number, recompute_next_action_date

COLUMNS = [
    "name",
    "category",
    "asset_number",
    "serial_no",
    "model",
    "vendor",
    "vendor_ref",
    "location",
    "owner",
    "technician",
    "team",
    "effective_date",
    "cost",
    "warranty_date",
    "period",
    "maintenance_duration",
    "use_in_pharmacy",
    "date_of_calibration",
    "in_service",
]


class RowOutcome(BaseModel):
    row_number: int
    action: str  # "create" | "error"
    errors: list[str] = []
    unknown_reference_values: list[str] = []


class ImportOutcome(BaseModel):
    total_rows: int
    created: int
    error_count: int
    rows: list[RowOutcome]


def template_workbook() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Equipment"
    sheet.append(COLUMNS)
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def _read_rows(file_bytes: bytes, filename: str) -> list[dict]:
    if filename.lower().endswith(".csv"):
        text = file_bytes.decode("utf-8-sig")
        return [dict(row) for row in csv.DictReader(io.StringIO(text))]

    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    sheet = workbook.active
    rows_iter = sheet.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(rows_iter)]
    rows = []
    for values in rows_iter:
        if all(v is None for v in values):
            continue
        rows.append(
            {headers[i]: values[i] for i in range(len(headers)) if i < len(values)}
        )
    return rows


class _Lookups:
    def __init__(self, db: Session, company_id: UUID):
        self.categories = {
            c.name.casefold(): c
            for c in db.query(MtEquipmentCategory).filter(
                MtEquipmentCategory.company_id == company_id
            )
        }
        self.teams = {
            t.name.casefold(): t
            for t in db.query(MtTeam).filter(MtTeam.company_id == company_id)
        }

        from api.v1.partners.models import Partner

        self.partners = {
            p.name.casefold(): p
            for p in db.query(Partner).filter(Partner.company_id == company_id)
        }

        from api.v1.users.models import User

        self.users = {
            u.email.casefold(): u
            for u in db.query(User).filter(User.company_id == company_id)
            if u.email
        }


def _text(row: dict, key: str) -> str:
    value = row.get(key)
    return str(value).strip() if value is not None else ""


def _parse_bool(value) -> bool | None:
    if value is None or value == "":
        return None
    return str(value).strip().lower() in ("1", "true", "yes", "y")


def _parse_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def _parse_decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"'{value}' is not a valid number") from exc


def _check_row(
    row: dict, lookups: _Lookups
) -> tuple[EquipmentCreate | None, list[str], list[str], str | None, str | None]:
    """Returns (data, errors, unknown_reference_values, asset_number, serial_no)."""
    errors: list[str] = []
    unknown: list[str] = []

    name = _text(row, "name")
    if not name:
        errors.append("name is required")

    category_name = _text(row, "category")
    category = (
        lookups.categories.get(category_name.casefold()) if category_name else None
    )
    if not category_name:
        errors.append("category is required")
    elif category is None:
        errors.append(f"Unknown category '{category_name}'")

    try:
        effective_date = _parse_date(row.get("effective_date")) or date.today()
    except ValueError:
        errors.append(f"Invalid effective_date '{row.get('effective_date')}'")
        effective_date = date.today()

    team = None
    team_name = _text(row, "team")
    if team_name:
        team = lookups.teams.get(team_name.casefold())
        if team is None:
            unknown.append(f"team '{team_name}'")

    vendor = None
    vendor_name = _text(row, "vendor")
    if vendor_name:
        vendor = lookups.partners.get(vendor_name.casefold())
        if vendor is None:
            unknown.append(f"vendor '{vendor_name}'")

    owner = None
    owner_email = _text(row, "owner")
    if owner_email:
        owner = lookups.users.get(owner_email.casefold())
        if owner is None:
            unknown.append(f"owner '{owner_email}'")

    technician = None
    technician_email = _text(row, "technician")
    if technician_email:
        technician = lookups.users.get(technician_email.casefold())
        if technician is None:
            unknown.append(f"technician '{technician_email}'")

    try:
        cost = _parse_decimal(row.get("cost"))
    except ValueError as exc:
        errors.append(str(exc))
        cost = None
    try:
        maintenance_duration = _parse_decimal(row.get("maintenance_duration"))
    except ValueError as exc:
        errors.append(str(exc))
        maintenance_duration = None
    try:
        warranty_date = _parse_date(row.get("warranty_date"))
    except ValueError:
        errors.append(f"Invalid warranty_date '{row.get('warranty_date')}'")
        warranty_date = None
    try:
        date_of_calibration = _parse_date(row.get("date_of_calibration"))
    except ValueError:
        errors.append(f"Invalid date_of_calibration '{row.get('date_of_calibration')}'")
        date_of_calibration = None

    try:
        period = int(row.get("period") or 0)
    except (TypeError, ValueError):
        errors.append(f"Invalid period '{row.get('period')}'")
        period = 0

    asset_number = _text(row, "asset_number") or None
    serial_no = _text(row, "serial_no") or None

    if errors or category is None:
        return None, errors, unknown, asset_number, serial_no

    data = EquipmentCreate(
        name=name,
        category_id=category.id,
        owner_user_id=owner.id if owner else None,
        technician_user_id=technician.id if technician else None,
        maintenance_team_id=team.id if team else None,
        partner_id=vendor.id if vendor else None,
        partner_ref=_text(row, "vendor_ref") or None,
        location=_text(row, "location") or None,
        model=_text(row, "model") or None,
        serial_no=serial_no,
        effective_date=effective_date,
        warranty_date=warranty_date,
        cost=cost,
        period=period,
        maintenance_duration=maintenance_duration,
        date_of_calibration=date_of_calibration,
        use_in_pharmacy=_parse_bool(row.get("use_in_pharmacy")) or False,
    )
    return data, errors, unknown, asset_number, serial_no


def _evaluate(
    db: Session, file_rows: list[dict], *, company_id: UUID
) -> tuple[ImportOutcome, list[tuple[EquipmentCreate, str | None]]]:
    lookups = _Lookups(db, company_id)

    existing_serials = {
        s.casefold()
        for (s,) in db.query(MtEquipment.serial_no).filter(
            MtEquipment.company_id == company_id, MtEquipment.serial_no.isnot(None)
        )
    }
    existing_asset_numbers = {
        a.casefold()
        for (a,) in db.query(MtEquipment.asset_number).filter(
            MtEquipment.company_id == company_id, MtEquipment.asset_number.isnot(None)
        )
    }
    seen_serials: set[str] = set()
    seen_asset_numbers: set[str] = set()

    outcomes: list[RowOutcome] = []
    to_create: list[tuple[EquipmentCreate, str | None]] = []

    for i, row in enumerate(file_rows, start=2):  # row 1 is the header
        data, errors, unknown, asset_number, serial_no = _check_row(row, lookups)

        if serial_no:
            key = serial_no.casefold()
            if key in existing_serials or key in seen_serials:
                errors.append(f"Duplicate serial number '{serial_no}'")
            seen_serials.add(key)
        if asset_number:
            key = asset_number.casefold()
            if key in existing_asset_numbers or key in seen_asset_numbers:
                errors.append(f"Duplicate asset number '{asset_number}'")
            seen_asset_numbers.add(key)

        if errors or data is None:
            outcomes.append(
                RowOutcome(
                    row_number=i,
                    action="error",
                    errors=errors,
                    unknown_reference_values=unknown,
                )
            )
            continue

        outcomes.append(
            RowOutcome(row_number=i, action="create", unknown_reference_values=unknown)
        )
        to_create.append((data, asset_number))

    outcome = ImportOutcome(
        total_rows=len(file_rows),
        created=len(to_create),
        error_count=sum(1 for o in outcomes if o.action == "error"),
        rows=outcomes,
    )
    return outcome, to_create


def _raise_counter_floor(
    db: Session, category: MtEquipmentCategory, asset_number: str
) -> None:
    """A preserved asset number keeps the category counter continuing from
    its highest numeric suffix, not restarting at 1 (spec §3.1)."""
    match = re.search(r"(\d+)$", asset_number)
    if not match:
        return
    value = int(match.group(1))
    counter = (
        db.query(MtCategoryCounter)
        .filter(MtCategoryCounter.category_id == category.id)
        .first()
    )
    if counter is None:
        db.add(
            MtCategoryCounter(
                category_id=category.id,
                last_value=value,
                company_id=category.company_id,
            )
        )
    elif counter.last_value < value:
        counter.last_value = value


async def _load_rows(file: UploadFile) -> list[dict]:
    content = await file.read()
    return _read_rows(content, file.filename or "")


async def check_file(
    db: Session, file: UploadFile, *, company_id: UUID
) -> ImportOutcome:
    rows = await _load_rows(file)
    outcome, _ = _evaluate(db, rows, company_id=company_id)
    return outcome


async def import_file(
    db: Session, file: UploadFile, *, company_id: UUID
) -> ImportOutcome:
    rows = await _load_rows(file)
    outcome, to_create = _evaluate(db, rows, company_id=company_id)

    for data, asset_number in to_create:
        with db.begin_nested():
            category = (
                db.query(MtEquipmentCategory)
                .filter(MtEquipmentCategory.id == data.category_id)
                .first()
            )
            equipment = MtEquipment(**data.model_dump(), company_id=company_id)
            if asset_number:
                equipment.asset_number = asset_number
                _raise_counter_floor(db, category, asset_number)
            else:
                equipment.asset_number = issue_asset_number(db, category)
            db.add(equipment)
            db.flush()
            recompute_next_action_date(db, equipment)

    safe_commit(db)
    return outcome
