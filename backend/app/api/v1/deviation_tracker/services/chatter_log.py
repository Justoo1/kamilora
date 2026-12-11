"""Deviation Tracker's history, written to Chatter.

Same rationale as ``qadm.services.chatter_log`` (and before it,
``study_radar.services.chatter_log``): Chatter is the platform's
record-history infrastructure, so a deviation's or a CAPA's history reads the
same way an employee's or an invoice's does. The ``tracking`` listener already
posts automatically for any column named in a model's ``__chatter_track__`` —
ordinary field edits need no code here. What it cannot see (a *create*, a
bulk update, a state transition, a signature) is posted explicitly.

A local copy rather than an import from ``qadm.services.chatter_log``: the
function bodies are identical by convention (both wrap the same underlying
``Message`` model the same way), but importing across modules here would
create exactly the dependency this module's standalone design explicitly
avoids — see ``docs/JIRA_DEVIATION_TRACKER_SPRINTS.md``.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.chatter.models import Message, MessageType


def render(value: Any) -> str:
    """Render a value for a note. Enums by their stable value, not their repr."""
    if value is None or value == "":
        return "—"
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


def log(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    body: str,
    actor_id: UUID | None = None,
    is_system: bool = False,
) -> Message:
    """Post one internal note. Flushes, never commits — the caller owns the
    transaction: the note and the change it describes belong to the same
    unit of work. ``is_system`` for an entry no person made (a nightly
    job's), which nobody may then delete (CB-26)."""
    message = Message(
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        author_id=actor_id,
        message_type=MessageType.note,
        body=body,
        is_internal=True,
        is_system=is_system,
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
    return log(
        db,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        actor_id=actor_id,
        body=f"{what} created.\nDate: {datetime.now().date().isoformat()}",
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
