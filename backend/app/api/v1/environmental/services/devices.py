"""Device registry and room assignment."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Query, Session

from api.v1.chatter.models import Message, MessageType
from api.v1.facility.models import Room
from api.v1.users.models import User
from core.db import safe_commit, safe_flush
from core.loggers import logger
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_zone, field_error

from .. import tracking
from ..domain.enums import POLLABLE_STATUSES, DeviceStatus, DeviceVendor
from ..models import AlarmEvent, Device, DeviceAssignment, Reading


def _current_room_name():
    """The device's current room name, as a correlated scalar — sortable
    without joining the assignment table into every list query."""
    return (
        select(func.lower(Room.name))
        .join(DeviceAssignment, DeviceAssignment.room_id == Room.id)
        .where(
            DeviceAssignment.device_id == Device.id,
            DeviceAssignment.assigned_to.is_(None),
        )
        .correlate(Device)
        .scalar_subquery()
    )


#: Click-a-heading sort keys for the device register → the column behind each.
#: Text sorts case-insensitively (SR-BUG-27); enums sort by their code, which
#: reads in the same order as their labels here.
DEVICE_SORT_COLUMNS = {
    "serial_number": func.lower(Device.serial_number),
    "label": func.lower(Device.label),
    "vendor": cast(Device.vendor, String),
    "status": cast(Device.status, String),
    "device_model": func.lower(Device.device_model),
    "asset_reference": func.lower(Device.asset_reference),
    "last_reading": Device.watermark_at,
    "last_poll_at": Device.last_poll_at,
    "room": _current_room_name(),
}


def format_moment(db: Session, company_id: Any, moment: Any) -> str:
    """An instant as people at this site read it: company time, with the zone
    named — never a bare UTC ISO string (CB-04)."""
    local = moment.astimezone(company_zone(db, company_id))
    return local.strftime("%Y-%m-%d %H:%M %Z")


#: Client-supplied foreign keys, re-queried by ``id`` *and* ``company_id`` so a
#: wrong-tenant id is indistinguishable from a nonexistent one. A generic
#: ``setattr`` would happily point a device at another tenant's room.
_COMPANY_SCOPED_REF_FIELDS: dict[str, tuple[type, str]] = {
    "room_id": (Room, "room"),
    "moved_by_id": (User, "user"),
}


def _validate_company_scoped_refs(
    db: Session, *, company_id: UUID, fields: dict
) -> None:
    for field_name, (model, label) in _COMPANY_SCOPED_REF_FIELDS.items():
        value = fields.get(field_name)
        if value is None:
            continue
        exists = (
            db.query(model.id)
            .filter(model.id == value, model.company_id == company_id)
            .first()
        )
        if exists is None:
            raise field_error(
                field_name, f"The selected {label} doesn't exist in this company."
            )


def get_device(db: Session, device_id: UUID, *, company_id: UUID) -> Device:
    device = (
        db.query(Device)
        .filter(Device.id == device_id, Device.company_id == company_id)
        .first()
    )
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")
    return device


def list_devices_query(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    status: DeviceStatus | None = None,
    vendor: DeviceVendor | None = None,
    room_id: UUID | None = None,
    poll_enabled: bool | None = None,
    sort: str | None = None,
) -> Query:
    """A query, not a list — the controller hands this to ``paginate_query`` so
    the LIMIT happens in Postgres rather than after loading every row."""
    query = db.query(Device).filter(Device.company_id == company_id)

    # Through ilike_any, so "%" and "_" match only themselves (CB-15). The
    # room name is searched too: it is what the register shows first.
    cond = ilike_any(
        search,
        Device.serial_number,
        Device.label,
        Device.asset_reference,
        Device.device_model,
    )
    room_cond = ilike_any(search, Room.name)
    if cond is not None and room_cond is not None:
        in_room = (
            select(DeviceAssignment.device_id)
            .join(Room, Room.id == DeviceAssignment.room_id)
            .where(
                DeviceAssignment.company_id == company_id,
                DeviceAssignment.assigned_to.is_(None),
                room_cond,
            )
        )
        query = query.filter(or_(cond, Device.id.in_(in_room)))
    if status is not None:
        query = query.filter(Device.status == status)
    if vendor is not None:
        query = query.filter(Device.vendor == vendor)
    if poll_enabled is not None:
        query = query.filter(Device.poll_enabled.is_(poll_enabled))
    if room_id is not None:
        current = (
            db.query(DeviceAssignment.device_id)
            .filter(
                DeviceAssignment.company_id == company_id,
                DeviceAssignment.room_id == room_id,
                DeviceAssignment.assigned_to.is_(None),
            )
            .subquery()
        )
        query = query.filter(Device.id.in_(current))

    return apply_sort(
        query,
        sort,
        DEVICE_SORT_COLUMNS,
        default=func.lower(Device.serial_number),
        tiebreak=Device.id,
    )


def current_assignments(
    db: Session, *, company_id: UUID, device_ids: list[UUID]
) -> dict[UUID, DeviceAssignment]:
    """The open assignment for each device, in one query.

    Used to decorate list and detail responses with a room name without an
    N+1 — a device's display name is ``"{room} ({serial})"`` and the list view
    shows it for every row.
    """
    if not device_ids:
        return {}
    rows = (
        db.query(DeviceAssignment)
        .filter(
            DeviceAssignment.company_id == company_id,
            DeviceAssignment.device_id.in_(device_ids),
            DeviceAssignment.assigned_to.is_(None),
        )
        .all()
    )
    return {row.device_id: row for row in rows}


def room_at(
    db: Session, *, company_id: UUID, device_id: UUID, moment: datetime
) -> UUID | None:
    """Which room this device occupied at ``moment``.

    This is the whole reason readings carry no ``room_id``. The legacy stamped
    a room-name *string* onto every reading because moving a logger rewrote its
    name; that cost ~16 bytes a row and went stale the instant anyone
    back-dated a correction.
    """
    assignment = (
        db.query(DeviceAssignment)
        .filter(
            DeviceAssignment.company_id == company_id,
            DeviceAssignment.device_id == device_id,
            DeviceAssignment.assigned_from <= moment,
            or_(
                DeviceAssignment.assigned_to.is_(None),
                DeviceAssignment.assigned_to > moment,
            ),
        )
        .order_by(DeviceAssignment.assigned_from.desc())
        .first()
    )
    return assignment.room_id if assignment else None


def create_device(
    db: Session,
    *,
    company_id: UUID,
    serial_number: str,
    room_id: UUID | None = None,
    actor_id: UUID | None = None,
    **fields,
) -> Device:
    serial_number = serial_number.strip()
    if not serial_number:
        raise field_error("serial_number", "Serial number is required.")

    _assert_serial_free(db, company_id=company_id, serial_number=serial_number)

    _validate_company_scoped_refs(
        db, company_id=company_id, fields={"room_id": room_id}
    )

    device = Device(company_id=company_id, serial_number=serial_number, **fields)
    db.add(device)
    safe_flush(db)

    if room_id is not None:
        db.add(
            DeviceAssignment(
                company_id=company_id,
                device_id=device.id,
                room_id=room_id,
                assigned_from=datetime.now(UTC),
                moved_by_id=actor_id,
                note="Initial assignment",
            )
        )

    # A create is not a column change, so the tracker cannot see it; record
    # it explicitly, in the same transaction (CB-24). The date is spelled out
    # in the body itself — the message's own timestamp is only ever shown
    # relative ("3 days ago") in the UI, and a printed or exported audit
    # trail would otherwise lose it entirely.
    tracking.log_note(
        db,
        res_model=Device.__chatter_model__,
        res_id=device.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Device created. {tracking.describe_device(device, tracking.room_name(db, room_id))}."
            f"\nDate: {datetime.now(UTC).date().isoformat()}"
        ),
    )

    safe_commit(db)
    db.refresh(device)
    return device


def _assert_serial_free(
    db: Session,
    *,
    company_id: UUID,
    serial_number: str,
    exclude_id: UUID | None = None,
) -> None:
    """One row per logger per tenant — ignoring case and surrounding spaces,
    so "sn-21" and "SN-21 " are recognised as the same logger (CB-14)."""
    query = db.query(Device.serial_number).filter(
        Device.company_id == company_id,
        func.lower(func.trim(Device.serial_number)) == serial_number.strip().lower(),
    )
    if exclude_id is not None:
        query = query.filter(Device.id != exclude_id)
    clash = query.first()
    if clash is not None:
        raise field_error(
            "serial_number",
            f"A device with serial number {clash[0]} already exists.",
            status_code=409,
        )


def update_device(
    db: Session, device_id: UUID, *, company_id: UUID, **fields
) -> Device:
    device = get_device(db, device_id, company_id=company_id)

    new_serial = fields.get("serial_number")
    if new_serial is not None:
        new_serial = new_serial.strip()
        if not new_serial:
            raise field_error("serial_number", "Serial number is required.")
        _assert_serial_free(
            db, company_id=company_id, serial_number=new_serial, exclude_id=device_id
        )
        fields["serial_number"] = new_serial

    for key, value in fields.items():
        setattr(device, key, value)

    safe_commit(db)
    db.refresh(device)
    return device


def reassign_room(
    db: Session,
    device_id: UUID,
    *,
    company_id: UUID,
    room_id: UUID | None,
    effective_at: datetime | None = None,
    actor_id: UUID | None = None,
    note: str | None = None,
) -> DeviceAssignment:
    """Close the open assignment and open a new one, in one transaction.

    The partial unique index on ``(company_id, device_id) WHERE assigned_to IS
    NULL`` is the backstop under this; doing both halves in one transaction is
    what keeps it from firing during a legitimate move.
    """
    device = get_device(db, device_id, company_id=company_id)
    _validate_company_scoped_refs(
        db, company_id=company_id, fields={"room_id": room_id, "moved_by_id": actor_id}
    )

    moment = effective_at or datetime.now(UTC)

    open_assignment = (
        db.query(DeviceAssignment)
        .filter(
            DeviceAssignment.company_id == company_id,
            DeviceAssignment.device_id == device.id,
            DeviceAssignment.assigned_to.is_(None),
        )
        .first()
    )

    if open_assignment is not None:
        if open_assignment.room_id == room_id:
            raise field_error(
                "room_id",
                "The device is already in that room."
                if room_id is not None
                else "The device is already unassigned.",
                status_code=409,
            )
        if moment <= open_assignment.assigned_from:
            # The CheckConstraint would catch this as a 409 with no explanation;
            # saying which date is the problem is the difference between a
            # fixable mistake and a confusing one.
            began = format_moment(db, company_id, open_assignment.assigned_from)
            raise field_error(
                "effective_at",
                f"Effective from must be after the current assignment began ({began}).",
            )
        open_assignment.assigned_to = moment

    # Where a logger sat decides which room its readings describe, so a move
    # belongs on the device's own timeline. It is a new DeviceAssignment row,
    # not a column change, so Chatter's automatic tracking cannot see it.
    _log_room_move(
        db,
        device,
        previous=open_assignment,
        to_room_id=room_id,
        moment=moment,
        actor_id=actor_id,
        note=note,
    )

    assignment = DeviceAssignment(
        company_id=company_id,
        device_id=device.id,
        room_id=room_id,
        assigned_from=moment,
        moved_by_id=actor_id,
        note=note,
    )
    db.add(assignment)
    safe_commit(db)
    db.refresh(assignment)
    return assignment


def _log_room_move(
    db: Session,
    device: Device,
    *,
    previous: DeviceAssignment | None,
    to_room_id: UUID | None,
    moment: datetime,
    actor_id: UUID | None,
    note: str | None,
) -> None:
    from_room_id = previous.room_id if previous is not None else None
    ids = [i for i in (from_room_id, to_room_id) if i is not None]
    names: dict[object, str] = (
        {
            rid: name
            for rid, name in db.query(Room.id, Room.name).filter(Room.id.in_(ids))
        }
        if ids
        else {}
    )

    def _name(room_id: object) -> str:
        return names.get(room_id, "—") if room_id else "Unassigned"

    body = (
        f"Room: {_name(from_room_id)} → {_name(to_room_id)} "
        f"(effective {format_moment(db, device.company_id, moment)})"
    )
    if note:
        body += f". Note: {note}"
    db.add(
        Message(
            company_id=device.company_id,
            res_model=Device.__chatter_model__,
            res_id=device.id,
            author_id=actor_id,
            message_type=MessageType.note,
            body=body,
            is_internal=True,
        )
    )


def list_assignments(
    db: Session, device_id: UUID, *, company_id: UUID
) -> list[DeviceAssignment]:
    get_device(db, device_id, company_id=company_id)
    return (
        db.query(DeviceAssignment)
        .filter(
            DeviceAssignment.company_id == company_id,
            DeviceAssignment.device_id == device_id,
        )
        .order_by(DeviceAssignment.assigned_from.desc())
        .all()
    )


def bulk_delete_devices(
    db: Session,
    *,
    company_id: UUID,
    device_ids: list[UUID],
    actor_id: UUID | None = None,
) -> int:
    """Delete devices that hold no history.

    Deliberately a hard delete: a device row exists to be polled, and a
    soft-deleted one that still matched the poll query would be the kind of
    bug that is invisible until the vendor bill arrives.

    But a logger that has recorded readings or raised alarms is GLP evidence,
    and the cascade would erase it — so those are refused with a 409 naming
    each one and what it holds (CB-28). Retiring a logger without losing its
    history is what ``status = retired`` is for. The check covers the whole
    batch before anything is deleted, so a refusal deletes nothing.
    """
    if not device_ids:
        return 0
    devices = (
        db.query(Device)
        .filter(Device.company_id == company_id, Device.id.in_(device_ids))
        .all()
    )
    if not devices:
        return 0
    ids = [d.id for d in devices]

    reading_counts: dict[Any, int] = {
        row[0]: row[1]
        for row in db.query(Reading.device_id, func.count())
        .filter(Reading.company_id == company_id, Reading.device_id.in_(ids))
        .group_by(Reading.device_id)
    }
    alarm_counts: dict[Any, int] = {
        row[0]: row[1]
        for row in db.query(AlarmEvent.device_id, func.count())
        .filter(AlarmEvent.company_id == company_id, AlarmEvent.device_id.in_(ids))
        .group_by(AlarmEvent.device_id)
    }
    in_use = []
    for device in devices:
        parts = []
        if reading_counts.get(device.id):
            n = reading_counts[device.id]
            parts.append(f"{n:,} reading{'s' if n != 1 else ''}")
        if alarm_counts.get(device.id):
            n = alarm_counts[device.id]
            parts.append(f"{n:,} alarm{'s' if n != 1 else ''}")
        if parts:
            in_use.append(f"{device.serial_number} ({' and '.join(parts)})")
    if in_use:
        listed = ", ".join(in_use[:5])
        more = f" and {len(in_use) - 5} more" if len(in_use) > 5 else ""
        raise HTTPException(
            status_code=409,
            detail=(
                f"Can't delete a logger that holds recorded history: {listed}{more}. "
                "Set its status to Retired instead — polling stops and the "
                "history is kept."
            ),
        )

    for device in devices:
        # The device's own History survives in Chatter (keyed by id), so the
        # deletion is on record next to its configuration changes.
        tracking.log_note(
            db,
            res_model=Device.__chatter_model__,
            res_id=device.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Device {device.serial_number} deleted.",
        )
        logger.info(
            "Environmental device %s (%s) deleted by %s",
            device.serial_number,
            device.id,
            actor_id,
        )
    deleted = (
        db.query(Device)
        .filter(Device.company_id == company_id, Device.id.in_(ids))
        .delete(synchronize_session=False)
    )
    safe_commit(db)
    return deleted


def pollable_devices(
    db: Session, *, company_id: UUID | None = None, vendor: DeviceVendor | None = None
) -> list[Device]:
    """Devices the beat task should poll.

    ``company_id=None`` crosses tenants on purpose — this is called from the
    beat task, which has no request and must sweep every company.
    """
    query = db.query(Device).filter(
        Device.poll_enabled.is_(True),
        Device.status.in_(list(POLLABLE_STATUSES)),
    )
    if company_id is not None:
        query = query.filter(Device.company_id == company_id)
    if vendor is not None:
        query = query.filter(Device.vendor == vendor)
    return query.order_by(Device.company_id, Device.vendor, Device.serial_number).all()
