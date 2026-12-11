"""The environmental audit trail, written to Chatter in words people read.

Chatter's own tracker (``chatter/tracking.py``) prints whatever the column
holds: a metric change read "temperature → relative_humidity", a severity
"warning → critical", a limit "18.0", and it never saw a *create* or a
*delete* at all — so a threshold could be added or removed with nothing on
record (QA ENV-BUG-08, ENV-BUG-09 / CB-17, CB-24). Chatter is shared and not
this module's to change, so the three tracked models opt out of it
(``__chatter_track__ = {}``) and this module runs the same two flush listeners
for its own models, formatting each value with its label, unit or name. The
rows are still written by chatter's ``record_field_tracking``, so they look
and notify exactly like every other tracking message.

Creates and deletes are posted explicitly by the services through
:func:`log_note`, in the same transaction as the change they describe.

Best-effort like chatter's: a failure here is logged and never breaks the
user's save.
"""

from __future__ import annotations

import enum
from typing import Any
from uuid import UUID

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from api.v1.chatter.models import Message, MessageType
from api.v1.facility.models import Room
from api.v1.users.models import User
from core.context import current_actor_id
from core.loggers import logger

from .domain.enums import CANONICAL_UNITS, Metric, label_of
from .models import AlarmEvent, Device, Threshold

_PENDING_KEY = "environmental_pending_tracking"

#: Column → label, per model. The labels are what the History panel shows.
TRACKED: dict[type, dict[str, str]] = {
    Device: {
        "serial_number": "Serial Number",
        "label": "Label",
        "vendor": "Vendor",
        "device_model": "Model",
        "status": "Status",
        "asset_reference": "Asset Number",
        "poll_enabled": "Polling",
        "poll_interval_seconds": "Poll Interval (s)",
        "offline_after_minutes": "Offline After (min)",
    },
    Threshold: {
        "name": "Name",
        "metric": "Metric",
        "scope": "Applies To",
        "room_id": "Room",
        "device_id": "Logger",
        "min_value": "Minimum",
        "max_value": "Maximum",
        "hysteresis": "Hysteresis",
        "min_duration_minutes": "Debounce (min)",
        "renotify_after_minutes": "Re-notify After (min)",
        "severity": "Severity",
        "is_active": "Active",
    },
    AlarmEvent: {
        "state": "State",
        "acknowledged_by_id": "Acknowledged By",
        "acknowledgement_note": "Acknowledgement Note",
    },
}

#: Threshold columns measured in the metric's own unit.
_UNIT_FIELDS = {"min_value", "max_value", "hysteresis"}


def number(value: Any) -> str:
    """18.0 → "18", 21.55 → "21.55": a limit as people write it."""
    return f"{value:g}"


def user_name(session: Session, user_id: Any) -> str | None:
    if user_id is None:
        return None
    user = session.get(User, user_id)
    if user is None:
        return str(user_id)
    profile = getattr(user, "profile", None)
    return str((getattr(profile, "full_name", None) if profile else None) or user.email)


def room_name(session: Session, room_id: Any) -> str | None:
    if room_id is None:
        return None
    room = session.get(Room, room_id)
    return str(room.name) if room is not None else str(room_id)


def device_name(session: Session, device_id: Any) -> str | None:
    if device_id is None:
        return None
    device = session.get(Device, device_id)
    if device is None:
        return str(device_id)
    return str(device.label or device.serial_number)


def format_value(
    session: Session, obj, field: str, value, *, metric: Any = None
) -> str | None:
    """One stored value, as the History panel should print it."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    # Before the str check: these enums subclass str.
    if isinstance(value, enum.Enum):
        return label_of(value)
    if field == "room_id":
        return room_name(session, value)
    if field == "device_id":
        return device_name(session, value)
    if field == "acknowledged_by_id":
        return user_name(session, value)
    if field in _UNIT_FIELDS and isinstance(value, int | float):
        if metric is None:
            metric = getattr(obj, "metric", None)
        unit = CANONICAL_UNITS.get(metric) if isinstance(metric, Metric) else None
        return f"{number(value)} {unit}" if unit else number(value)
    if isinstance(value, float):
        return number(value)
    return str(value)


def _capture(session: Session, obj) -> dict | None:
    fields = TRACKED.get(type(obj))
    if not fields:
        return None
    state = inspect(obj)
    # A limit is in its metric's unit, so when the metric changes in the same
    # save, the old limit reads in the old unit and the new in the new.
    old_metric = new_metric = getattr(obj, "metric", None)
    if "metric" in state.attrs:
        metric_history = state.attrs["metric"].history
        if metric_history.deleted:
            old_metric = metric_history.deleted[0]
    changes: list[dict] = []
    for field, label in fields.items():
        history = state.attrs[field].history
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        if old == new:
            continue
        old_text = format_value(session, obj, field, old, metric=old_metric)
        new_text = format_value(session, obj, field, new, metric=new_metric)
        if old_text == new_text:
            continue
        changes.append(
            {
                "field_name": field,
                "field_label": label,
                "old_value": old_text,
                "new_value": new_text,
                "field_type": "char",
            }
        )
    if not changes:
        return None
    return {
        "res_model": obj.__chatter_model__,
        "res_id": obj.id,
        "company_id": obj.company_id,
        "changes": changes,
    }


@event.listens_for(Session, "before_flush")
def _capture_environmental_changes(session: Session, flush_context, instances):
    pending = None
    for obj in session.dirty:
        if type(obj) not in TRACKED:
            continue
        try:
            if not session.is_modified(obj, include_collections=False):
                continue
            with session.no_autoflush:
                captured = _capture(session, obj)
            if captured:
                if pending is None:
                    pending = session.info.setdefault(_PENDING_KEY, [])
                pending.append(captured)
        except Exception:
            logger.warning("Environmental change capture failed", exc_info=True)


@event.listens_for(Session, "after_flush")
def _post_environmental_changes(session: Session, flush_context) -> None:
    pending = session.info.get(_PENDING_KEY)
    if not pending:
        return
    session.info[_PENDING_KEY] = []
    actor_id = current_actor_id.get()
    from api.v1.chatter.services import record_field_tracking

    for change_set in pending:
        try:
            with session.no_autoflush:
                record_field_tracking(
                    session,
                    res_model=change_set["res_model"],
                    res_id=change_set["res_id"],
                    company_id=change_set["company_id"],
                    changes=change_set["changes"],
                    actor_id=actor_id,
                )
        except Exception:
            logger.warning(
                "Environmental tracking failed for %s/%s",
                change_set["res_model"],
                change_set["res_id"],
                exc_info=True,
            )


def log_note(
    db: Session,
    *,
    res_model: Any,
    res_id: Any,
    company_id: Any,
    body: str,
    actor_id: UUID | None = None,
) -> Message:
    """Post one internal, system-written note on a record's History. Adds,
    never commits — the caller owns the transaction, so the note and the
    change it describes land (or roll back) together."""
    message = Message(
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        author_id=actor_id if actor_id is not None else current_actor_id.get(),
        message_type=MessageType.note,
        body=body,
        is_internal=True,
    )
    db.add(message)
    return message


def describe_threshold(db: Session, threshold: Any) -> str:
    """ "Temperature, Room 101, 18 – 24 °C, Warning, active" — the summary a
    create or delete note carries."""
    unit = CANONICAL_UNITS.get(threshold.metric, "")
    if threshold.min_value is not None and threshold.max_value is not None:
        band = f"{number(threshold.min_value)} – {number(threshold.max_value)} {unit}"
    elif threshold.max_value is not None:
        band = f"at most {number(threshold.max_value)} {unit}"
    else:
        band = f"at least {number(threshold.min_value or 0)} {unit}"
    if threshold.device_id is not None:
        target = f"logger {device_name(db, threshold.device_id)}"
    elif threshold.room_id is not None:
        target = f"room {room_name(db, threshold.room_id)}"
    else:
        target = "company-wide"
    return (
        f"Metric {label_of(threshold.metric)}, applies to {target}, band {band}, "
        f"debounce {threshold.min_duration_minutes} min, hysteresis "
        f"{number(threshold.hysteresis or 0)} {unit}, re-notify after "
        f"{threshold.renotify_after_minutes} min, severity "
        f"{label_of(threshold.severity)}, "
        f"{'active' if threshold.is_active else 'inactive'}"
    )


def describe_device(device: Any, room: str | None) -> str:
    return (
        f"Serial number {device.serial_number}, vendor {label_of(device.vendor)}, "
        f"status {label_of(device.status)}, room {room or 'Unassigned'}, "
        f"polling {'on' if device.poll_enabled else 'off'}, offline after "
        f"{device.offline_after_minutes} min"
    )
