"""Edits and deletions of an animal's records, written onto its thread.

The users asked for everyone to be able to fix a bodyweight entered wrong
(the users' UPDATES list, 2026-09-14). Odoo let them, and kept no trace: a corrected
weighing looked exactly like one typed right the first time. A GLP inspector
asking why a weight changed got a shrug.

Every row edit and deletion posts an internal note on the animal's chatter
thread naming the record, what changed (old → new) and who did it — the
thread already carries the author and the time. The rows themselves stay as
plain as before; the history lives where somebody goes to ask about it.

The note is read by people, so it speaks the screens' language: each field by
the label its form gives it, a person or a place by name, a date in the
company's date format, a tick as Yes or No. The first version wrote column
names, ISO dates and the performer's database id ("recorded_by_id
29762555-…"), which nobody reading the thread could use (Nii's how-to dry
run, 2026-10-12).

Best-effort, like Inventory's stock notes: a note that cannot be written must
never take the correction down with it.
"""

from __future__ import annotations

import enum
import logging
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import inspect
from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)

_SKIP = {
    "id",
    "company_id",
    "test_system_id",
    "exam_id",
    "created_at",
    "updated_at",
    # The Study Radar link behind a study record; the study's number is shown.
    "study_id",
    # Retired columns that no form writes any more.
    "vaccine_type",
}

# Each column by the label its form gives it. A column not listed here is
# named from its own words ("lymph_nodes" → "Lymph Nodes").
_LABELS = {
    # The animal itself (`update_test_system`).
    "name": "ID number",
    "species_id": "Species",
    "strain_id": "Strain",
    "status_id": "Current Status",
    "location_id": "Location",
    "date_of_birth": "Date of birth",
    "date_of_death": "Date of death",
    "is_active": "Active",
    "date_of_arrival": "Date of arrival",
    "vendor_id": "Supplier",
    "po_number": "PO Number",
    # Its record lines.
    "grams": "Weight (g)",
    "unit_entered": "Entered in",
    "bcs_score": "BCS Score",
    "scale_reference": "Scale(s) Asset Number Used",
    "recorded_by_id": "Performed By",
    "performed_by_id": "Performed By",
    "degrees_c": "Body Temp (degrees)",
    "device_reference": "Thermometer Asset Number Used",
    "is_routine_check": "Routine Health Check",
    "study_number": "Name of the Study Date",
    "substance_type": "Substance type",
    "dose_route": "Dose route",
    "sponsor_id": "Client",
    "initiated_on": "Date of Initiation",
    "closed_on": "Date of Study Close",
    "vaccine_id": "Vaccine",
    "given_on": "Date",
    "next_due_on": "Next due date",
    "administered_by_id": "Performed By",
    "interval_count": "Duration",
    "interval_unit": "Unit",
    "duration_count": "Duration",
    "duration_unit": "Unit",
    "quantity_ml": "Quantities (ml)",
    "procedure_type_id": "Procedure Type",
    "move_from_id": "Move From",
    "move_to_id": "Move To",
    "notable_event": "Notable Events",
    "examiner_id": "Examined and Recorded By",
    "assisted_by_id": "Assisted By",
    "reviewed_by_id": "Reviewed By",
    "reviewed_on": "Reviewed Date",
    "comment": "Comment",
    "comments": "Comments",
}

# Python strftime for each of the company's date formats (Settings → General).
_DATE_FORMATS = {
    "MM/DD/YYYY": "%m/%d/%Y",
    "DD/MM/YYYY": "%d/%m/%Y",
    "YYYY-MM-DD": "%Y-%m-%d",
    "DD-MON-YYYY": "%d-%b-%Y",
    "MON-DD-YYYY": "%b-%d-%Y",
}


def _name_of(obj) -> str:
    """A related row as people know it: a person by their profile name, else
    their email; anything else by its name."""
    profile = getattr(obj, "profile", None)
    if profile is not None and getattr(profile, "full_name", None):
        return profile.full_name
    for attr in ("name", "email"):
        value = getattr(obj, attr, None)
        if value:
            return str(value)
    return str(getattr(obj, "id", obj))


def snapshot(row) -> dict:
    """The row's own columns, before anything is changed on it. A column that
    points at another row (a person, a location, a client) holds that row's
    name rather than its id."""
    mapper = inspect(row).mapper
    relationships = {rel.key for rel in mapper.relationships}
    values = {}
    for attr in mapper.column_attrs:
        key = attr.key
        if key in _SKIP:
            continue
        value = getattr(row, key)
        stem = key[:-3] if key.endswith("_id") else None
        if value is not None and stem in relationships:
            related = getattr(row, stem, None)
            if related is not None:
                value = _name_of(related)
        values[key] = value
    return values


def _label(key: str) -> str:
    if key in _LABELS:
        return _LABELS[key]
    if key.endswith("_on"):
        return "Date"
    words = key[:-3] if key.endswith("_id") else key
    return " ".join(word.capitalize() for word in words.split("_"))


def _date_pattern(db: Session, company_id: UUID) -> str:
    from api.v1.company.models import Company

    chosen = db.query(Company.date_format).filter(Company.id == company_id).scalar()
    return _DATE_FORMATS.get((chosen or "").upper(), "%m/%d/%Y")


def format_date(db: Session, company_id: UUID, value: date) -> str:
    """A date as the company writes it (Settings → General)."""
    return value.strftime(_date_pattern(db, company_id))


def _fmt(value, pattern: str = "%m/%d/%Y") -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, date):
        return value.strftime(pattern)
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    if isinstance(value, enum.Enum):
        code = str(value.value)
        # Short codes read as written ("c" → "C"); words as a phrase.
        return code.upper() if len(code) <= 2 else code.replace("_", " ").capitalize()
    return str(value)


def _dated(label: str, values: dict, pattern: str) -> str:
    """'Weight of 08/20/2026' — the record's own date is how staff name it."""
    for key, value in values.items():
        if key.endswith("_on") and isinstance(value, date):
            return f"{label} of {value.strftime(pattern)}"
    return label


def log_update(
    db: Session,
    *,
    company_id: UUID,
    test_system_id: UUID,
    actor_id: UUID | None,
    label: str,
    before: dict,
    row,
) -> None:
    after = snapshot(row)
    pattern = _date_pattern(db, company_id)
    changes = [
        f"{_label(key)} {_fmt(before[key], pattern)} → {_fmt(after.get(key), pattern)}"
        for key in before
        if before[key] != after.get(key)
    ]
    if not changes:
        return
    _post(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        body=f"{_dated(label, before, pattern)} edited: " + "; ".join(changes),
    )


def log_delete(
    db: Session,
    *,
    company_id: UUID,
    test_system_id: UUID,
    actor_id: UUID | None,
    label: str,
    before: dict,
) -> None:
    pattern = _date_pattern(db, company_id)
    kept = [
        f"{_label(key)} {_fmt(value, pattern)}"
        for key, value in before.items()
        if value not in (None, "")
    ]
    _post(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        body=f"{_dated(label, before, pattern)} deleted. It said: " + "; ".join(kept),
    )


def _post(
    db: Session, *, company_id: UUID, test_system_id: UUID, actor_id, body: str
) -> None:
    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message

    try:
        post_message(
            db,
            res_model="tms.test_system",
            res_id=test_system_id,
            company_id=company_id,
            author_id=actor_id,
            data=MessageCreate(body=body, is_internal=True),
            auto_follow=False,
        )
    except Exception:  # noqa: BLE001 — the correction already happened; say so and move on
        _log.exception("audit note not written for test system %s", test_system_id)
