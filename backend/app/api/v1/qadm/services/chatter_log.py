"""QADM's history, written to Chatter.

Same rationale as ``study_radar/services/chatter_log.py``: Chatter is the
platform's record-history infrastructure, so a finding's or an audit's
history reads the same way an employee's or an invoice's does.

QADM does **not** rely on Chatter's automatic ``__chatter_track__`` listener:
that listener stores enum codes (``pending_effectiveness_check``) and ISO
dates verbatim, and it double-logged every state change next to the explicit
transition note (QADM-BUG-12/13). Instead every service that changes a record
snapshots the tracked fields first and calls ``record_changes`` afterwards,
which writes one ``tracking`` entry per save with readable values — labels
for enums, the company's date format for dates, names for users and other
referenced rows. A *create*, a state transition and a signature are posted
explicitly as notes.

Unlike study_radar, QADM has several independent entity types (audit,
finding, document format, CAPA, deviation) each with its own thread, so
every function here takes ``res_model`` rather than assuming one fixed entity.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from api.v1.chatter.models import Message, MessageType

from ..domain.labels import label


def _company_settings(db: Session, company_id: UUID | None) -> tuple[str, ZoneInfo]:
    from api.v1.company.models import Company

    fmt, tz_name = "MM/DD/YYYY", "America/Chicago"
    if company_id is not None:
        row = (
            db.query(Company.date_format, Company.timezone)
            .filter(Company.id == company_id)
            .first()
        )
        if row is not None:
            fmt = row[0] or fmt
            tz_name = row[1] or tz_name
    try:
        zone = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return fmt, zone


def format_date(value: date, fmt: str) -> str:
    """The company's date format — the same five choices ``lib/format.ts``
    renders, so the History panel matches the rest of the screen (CB-05)."""
    day, month, year = f"{value.day:02d}", f"{value.month:02d}", str(value.year)
    mon = value.strftime("%b").upper()
    if fmt == "DD/MM/YYYY":
        return f"{day}/{month}/{year}"
    if fmt == "YYYY-MM-DD":
        return f"{year}-{month}-{day}"
    if fmt == "DD-MON-YYYY":
        return f"{day}-{mon}-{year}"
    if fmt == "MON-DD-YYYY":
        return f"{mon}-{day}-{year}"
    return f"{month}/{day}/{year}"


def render(
    value: Any,
    *,
    date_format: str = "MM/DD/YYYY",
    zone: ZoneInfo | None = None,
) -> str:
    """Render a value for a note: enum labels, company-format dates."""
    if value is None or value == "":
        return "—"
    if isinstance(value, Enum):
        return label(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        local = value.astimezone(zone) if zone and value.tzinfo else value
        return f"{format_date(local.date(), date_format)} {local:%H:%M}"
    if isinstance(value, date):
        return format_date(value, date_format)
    return str(value)


def log(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    body: str,
    actor_id: UUID | None = None,
) -> Message:
    """Post one internal note. Flushes, never commits.

    The caller owns the transaction: the note and the change it describes
    belong to the same unit of work. Does not auto-follow the author.
    """
    message = Message(
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        author_id=actor_id,
        message_type=MessageType.note,
        body=body,
        is_internal=True,
        # QADM's own audit trail: never deletable (CB-26).
        is_system=True,
    )
    db.add(message)
    db.flush()
    return message


def log_creation(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
    what: str,
) -> Message:
    """Record that something came into existence, with the date spelled out in
    the body itself — the message's own timestamp is only ever shown relative
    ("3 days ago") in the UI, and a printed or exported audit trail would
    otherwise lose the creation date entirely."""
    fmt, zone = _company_settings(db, company_id)
    created = format_date(datetime.now(zone).date(), fmt)
    return log(
        db,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        actor_id=actor_id,
        body=f"{what} created.\nDate: {created}",
    )


def log_transition(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
    from_state: str | None,
    to_state: str,
    reason: str | None = None,
) -> Message:
    body = f"State: {from_state or '—'} → {to_state}."
    # Callers pass labels ("QA Review"), never codes — see ``label()``.
    if reason:
        body += f"\nReason: {reason}"
    return log(
        db,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        actor_id=actor_id,
        body=body,
    )


def log_changes(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    changes: dict[str, tuple[Any, Any]],
    actor_id: UUID | None,
    what: str,
    reason: str | None = None,
) -> Message | None:
    """Record changes to a satellite row (a CAPA action, a checklist task) as
    one note on the parent's thread. ``changes`` maps a field *label* to
    ``(old, new)``; values render as labels and company-format dates."""
    date_format, zone = _company_settings(db, company_id)

    def _r(value: Any) -> str:
        return render(value, date_format=date_format, zone=zone)

    lines = [
        f"{field}: {_r(old)} → {_r(new)}"
        for field, (old, new) in changes.items()
        if _r(old) != _r(new)
    ]
    if not lines:
        return None
    body = f"{what} updated.\n" + "\n".join(lines)
    if reason:
        body += f"\nReason: {reason}"
    return log(
        db,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        actor_id=actor_id,
        body=body,
    )


# ── Field-change tracking ─────────────────────────────────────────────────


def snapshot(obj: Any, fields: dict[str, str]) -> dict[str, Any]:
    """The current value of each tracked field — take it before applying an
    update, pass it to ``record_changes`` after."""
    return {name: getattr(obj, name, None) for name in fields}


def _reference_label(db: Session, obj: Any, field: str, value: Any) -> str | None:
    """A referenced row's name ("Jane Doe", "Necropsy Suite", "QCAPA-00004")
    rather than its id. Reuses Chatter's own resolver so a QADM entry names
    a user exactly the way every other module's History panel does."""
    from api.v1.chatter.tracking import _display_name, _fk_target

    target = _fk_target(obj, field)
    if target is None:
        return None
    return _display_name(db, target, value)


def record_changes(
    db: Session,
    *,
    obj: Any,
    before: dict[str, Any],
    fields: dict[str, str],
    res_model: str,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> Message | None:
    """One ``tracking`` entry listing every tracked field that changed, old
    → new, in readable form (CB-24). Flushes, never commits; returns None
    when nothing changed."""
    from api.v1.chatter.services import record_field_tracking
    from core.context import current_actor_id

    date_format, zone = _company_settings(db, company_id)
    changes: list[dict] = []
    for name, field_label in fields.items():
        old = before.get(name)
        new = getattr(obj, name, None)
        if old == new:
            continue
        field_type = None
        if isinstance(old, UUID) or isinstance(new, UUID):
            old_text = _reference_label(db, obj, name, old) if old else None
            new_text = _reference_label(db, obj, name, new) if new else None
            field_type = "many2one"
        else:
            old_text = (
                None
                if old in (None, "")
                else render(old, date_format=date_format, zone=zone)
            )
            new_text = (
                None
                if new in (None, "")
                else render(new, date_format=date_format, zone=zone)
            )
        if old_text == new_text:
            continue
        changes.append(
            {
                "field_name": name,
                "field_label": field_label,
                "old_value": old_text,
                "new_value": new_text,
                "field_type": field_type,
            }
        )
    if not changes:
        return None
    message = record_field_tracking(
        db,
        res_model=res_model,
        res_id=obj.id,
        company_id=company_id,
        changes=changes,
        actor_id=actor_id if actor_id is not None else current_actor_id.get(),
    )
    db.flush()
    return message
