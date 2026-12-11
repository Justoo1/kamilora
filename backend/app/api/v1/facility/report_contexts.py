"""Context builders for Facility PDF reports (ERP-531).

Mirrors `sop_tracker/report_contexts.py`: one `*_pdf_ctx` function per report,
each taking a Session plus keyword-only filters and returning the plain dict a
Jinja2 template under `app/templates/reports/facility/` renders. Rendering
itself is `core.report_engine.render_pdf`; the endpoints in `controllers.py`
wrap the bytes with `pdf_response`.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date as date_type
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from api.v1.company.models import Company
from api.v1.users.models import User
from core.report_engine import fetch_logo_as_base64

from .models import (
    FacilityChildTask,
    FacilityChildTaskPersonnelLink,
    FacilityReservation,
    FacilityReservationLine,
    FacilityScheduleDetail,
    FacilityTask,
    Floor,
    ReservationState,
    Room,
    RoomType,
)
from .services import (
    _assigned_user_ids_by_event,
    _child_task_personnel_user_ids,
    _day_window,
    _names_by_id,
    _task_type_names_by_id,
)

_STATE_LABELS = {
    ReservationState.draft: "Draft",
    ReservationState.tentative: "Tentative",
    ReservationState.confirm: "Confirmed",
    ReservationState.done: "Done",
    ReservationState.cancel: "Cancelled",
}


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """The header block every report shares.

    Same shape as sop_tracker's `_company_ctx`, but looked up by company_id
    rather than `.first()` — these reports are all tenant-scoped reads and the
    header must name the tenant whose data is on the page.
    """
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def _user_name(user: User | None) -> str | None:
    if user is None:
        return None
    if user.profile and user.profile.full_name:
        return user.profile.full_name
    return user.email


def _user_names_by_id(db: Session, user_ids: set[UUID]) -> dict[UUID, str]:
    if not user_ids:
        return {}
    return {
        user.id: _user_name(user) or str(user.id)
        for user in db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(user_ids))
        .all()
    }


def _species_names_by_id(db: Session, species_ids: set[UUID]) -> dict[UUID, str]:
    from api.v1.hr.models import Species

    return _names_by_id(db, Species, species_ids, "name")


def _reservation_rows(
    db: Session,
    *,
    company_id: UUID,
    date_column,
    date_from: date_type,
    date_to: date_type,
) -> list[dict]:
    """The shared body of the check-in and check-out reports.

    Both are the same listing over the same rows; only which date column the
    range applies to differs, so they take it as an argument rather than
    duplicating the query. Cancelled reservations are excluded — a cancelled
    booking neither checks in nor out — and every lookup is batched, so the
    query count is fixed regardless of how many reservations are in range.
    """
    reservations = (
        db.query(FacilityReservation)
        .options(joinedload(FacilityReservation.partner))
        .filter(
            FacilityReservation.company_id == company_id,
            FacilityReservation.is_active.is_(True),
            FacilityReservation.state != ReservationState.cancel,
            date_column >= date_from,
            date_column <= date_to,
        )
        .order_by(date_column, FacilityReservation.reservation_no)
        .all()
    )
    if not reservations:
        return []

    reservation_ids = [r.id for r in reservations]
    line_rows = (
        db.query(FacilityReservationLine.reservation_id, Room.name)
        .join(Room, FacilityReservationLine.room_id == Room.id)
        .filter(FacilityReservationLine.reservation_id.in_(reservation_ids))
        .order_by(Room.name)
        .all()
    )
    rooms_by_reservation: dict[UUID, list[str]] = defaultdict(list)
    for reservation_id, room_name in line_rows:
        rooms_by_reservation[reservation_id].append(room_name)

    species_names = _species_names_by_id(
        db, {r.species_id for r in reservations if r.species_id}
    )

    return [
        {
            "id": r.id,
            "reservation_no": r.reservation_no,
            "partner_name": r.partner.name if r.partner else "",
            "checkin_date": r.checkin_date,
            "checkout_date": r.checkout_date,
            "nights": (r.checkout_date - r.checkin_date).days,
            "study_number": r.study_number,
            "study_type": r.study_type.value.replace("_", " ").title()
            if r.study_type
            else None,
            "species_name": species_names.get(r.species_id),
            "no_of_test_systems": r.no_of_test_systems,
            "room_names": rooms_by_reservation.get(r.id, []),
            "state": r.state.value,
            "state_label": _STATE_LABELS.get(r.state, r.state.value),
            "notes": r.notes,
        }
        for r in reservations
    ]


def _range_stats(rows: list[dict]) -> dict:
    return {
        "reservations": len(rows),
        "test_systems": sum(row["no_of_test_systems"] for row in rows),
        "rooms": sum(len(row["room_names"]) for row in rows),
    }


def checkin_detail_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
) -> dict:
    """Reservations checking IN between date_from and date_to (inclusive)."""
    rows = _reservation_rows(
        db,
        company_id=company_id,
        date_column=FacilityReservation.checkin_date,
        date_from=date_from,
        date_to=date_to,
    )
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Check-In Detail",
            "subtitle": "Reservations arriving in the selected period",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        # Which date column the range applied to — the one thing the shared
        # `_reservation_listing.html` partial cannot infer for itself.
        "range_label": "Check-In Between",
        "meta": {"date_from": date_from, "date_to": date_to},
        "stats": _range_stats(rows),
        "items": rows,
    }


def checkout_detail_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
) -> dict:
    """Reservations checking OUT between date_from and date_to (inclusive)."""
    rows = _reservation_rows(
        db,
        company_id=company_id,
        date_column=FacilityReservation.checkout_date,
        date_from=date_from,
        date_to=date_to,
    )
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Check-Out Detail",
            "subtitle": "Reservations departing in the selected period",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "range_label": "Check-Out Between",
        "meta": {"date_from": date_from, "date_to": date_to},
        "stats": _range_stats(rows),
        "items": rows,
    }


def room_detail_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    room_id: UUID,
    date_from: date_type,
    date_to: date_type,
) -> dict:
    """One room's identity plus its reservation history over a date range.

    A reservation *line* is the unit here, not the reservation: a room is
    booked by a line, and a multi-room reservation touches this room only for
    the span of its own line."""
    room = (
        db.query(Room)
        .options(joinedload(Room.floor), joinedload(Room.amenities))
        .filter(Room.id == room_id, Room.company_id == company_id)
        .first()
    )
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room not found")

    room_type_name = None
    if room.room_type_id:
        room_type_name = (
            db.query(RoomType.name).filter(RoomType.id == room.room_type_id).scalar()
        )

    line_rows = (
        db.query(FacilityReservationLine, FacilityReservation)
        .join(
            FacilityReservation,
            FacilityReservationLine.reservation_id == FacilityReservation.id,
        )
        .options(joinedload(FacilityReservation.partner))
        .filter(
            FacilityReservationLine.company_id == company_id,
            FacilityReservationLine.room_id == room.id,
            FacilityReservationLine.check_in <= date_to,
            FacilityReservationLine.check_out >= date_from,
        )
        .order_by(FacilityReservationLine.check_in)
        .all()
    )

    items = [
        {
            "reservation_id": reservation.id,
            "reservation_no": reservation.reservation_no,
            "partner_name": reservation.partner.name if reservation.partner else "",
            "check_in": line.check_in,
            "check_out": line.check_out,
            "nights": (line.check_out - line.check_in).days,
            "study_number": reservation.study_number,
            "state": reservation.state.value,
            "state_label": _STATE_LABELS.get(
                reservation.state, reservation.state.value
            ),
            "line_state": line.line_state.value,
        }
        for line, reservation in line_rows
    ]

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": f"Room Reservation Detail — {room.name}",
            "subtitle": room_type_name or "Room",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "meta": {"date_from": date_from, "date_to": date_to},
        "room": {
            "id": room.id,
            "name": room.name,
            "floor_name": room.floor.name if room.floor else "",
            "room_type_name": room_type_name,
            "capacity": room.capacity,
            "status": room.status.value,
            "is_active": room.is_active,
            "amenity_names": sorted(amenity.name for amenity in room.amenities),
        },
        "stats": {
            "bookings": len(items),
            "booked_nights": sum(item["nights"] for item in items),
        },
        "items": items,
    }


def room_usage_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
) -> dict:
    """How many times each room was booked in the period — legacy parity:
    Odoo's "Max Room Used" report.

    A "booking" is one `FacilityReservationLine` whose check-in falls in the
    range — the same date column and inclusion rule `checkin_detail_pdf_ctx`
    uses, so a room's count here and its bookings on that report can't
    disagree. Cancelled reservations are excluded for the same reason as
    every other listing report in this module. Rooms with zero bookings in
    range are omitted, exactly as legacy's `_get_room_used_detail` only
    appended a row when `counter >= 1`; the result is already ranked
    highest-usage-first, which is the point of the report.
    """
    booking_count = func.count(FacilityReservationLine.id)
    rows = (
        db.query(
            Room.id,
            Room.name,
            Floor.name,
            booking_count,
            func.sum(
                FacilityReservationLine.check_out - FacilityReservationLine.check_in
            ),
        )
        .select_from(FacilityReservationLine)
        .join(Room, FacilityReservationLine.room_id == Room.id)
        .join(Floor, Room.floor_id == Floor.id)
        .join(
            FacilityReservation,
            FacilityReservationLine.reservation_id == FacilityReservation.id,
        )
        .filter(
            FacilityReservationLine.company_id == company_id,
            FacilityReservation.is_active.is_(True),
            FacilityReservation.state != ReservationState.cancel,
            FacilityReservationLine.check_in >= date_from,
            FacilityReservationLine.check_in <= date_to,
        )
        .group_by(Room.id, Room.name, Floor.name)
        .order_by(booking_count.desc(), Room.name)
        .all()
    )

    items = [
        {
            "room_id": room_id,
            "room_name": room_name,
            "floor_name": floor_name,
            "times_booked": times_booked,
            "booked_nights": int(booked_nights or 0),
        }
        for room_id, room_name, floor_name, times_booked, booked_nights in rows
    ]

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Room Usage",
            "subtitle": "Rooms ranked by bookings in the selected period",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "meta": {"date_from": date_from, "date_to": date_to},
        "stats": {
            "rooms": len(items),
            "total_bookings": sum(item["times_booked"] for item in items),
        },
        "items": items,
    }


def _calendar_print_rows(
    db: Session,
    *,
    company_id: UUID,
    window_start: datetime,
    window_end: datetime,
    room_id: UUID | None,
    user_id: UUID | None,
) -> list[dict]:
    """Every scheduled occurrence in the window, both occurrence shapes.

    FacilityTask rows carry their own times and room; FacilityChildTask rows
    borrow both from their calendar event and have no room of their own (the
    ERP-520 split), so a room filter necessarily excludes them — the same
    concession `OpenTaskItem` and `PersonnelScheduleItem` already make.

    Excludes any task whose calendar event was soft-cancelled — the same
    thing `_cascade_cancel_reservation_events` does to every FacilityTask
    event under a deleted/cancelled reservation. The `child_query` below
    already filters on `is_cancelled` (it joins CalendarEvent directly for
    its times); this one didn't, which let a deleted reservation's tasks
    keep showing up on this report indefinitely.
    """
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    cancelled_event_ids = db.query(CalendarEvent.id).filter(
        CalendarEvent.is_cancelled.is_(True)
    )
    task_query = db.query(FacilityTask).filter(
        FacilityTask.company_id == company_id,
        FacilityTask.scheduled_start < window_end,
        FacilityTask.scheduled_end >= window_start,
        # `NULL NOT IN (...)` is NULL, not true, so a task with no linked
        # event at all must be spelled out as its own allowed case rather
        # than relying on notin_() alone — otherwise every such task would
        # be silently excluded.
        or_(
            FacilityTask.calendar_event_id.is_(None),
            FacilityTask.calendar_event_id.notin_(cancelled_event_ids),
        ),
    )
    if room_id is not None:
        task_query = task_query.filter(FacilityTask.room_id == room_id)
    if user_id is not None:
        task_query = task_query.join(
            CalendarAttendee,
            CalendarAttendee.event_id == FacilityTask.calendar_event_id,
        ).filter(
            CalendarAttendee.user_id == user_id,
            CalendarAttendee.is_organizer.is_(False),
        )
    tasks = task_query.order_by(FacilityTask.scheduled_start).all()

    child_rows: list[tuple[FacilityChildTask, CalendarEvent]] = []
    if room_id is None:
        child_query = (
            db.query(FacilityChildTask, CalendarEvent)
            .join(
                CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id
            )
            .filter(
                FacilityChildTask.company_id == company_id,
                CalendarEvent.is_cancelled.is_(False),
                CalendarEvent.start_at < window_end,
                CalendarEvent.end_at >= window_start,
            )
        )
        if user_id is not None:
            child_query = child_query.join(
                FacilityChildTaskPersonnelLink,
                FacilityChildTaskPersonnelLink.child_task_id == FacilityChildTask.id,
            ).filter(FacilityChildTaskPersonnelLink.user_id == user_id)
        child_rows = child_query.order_by(CalendarEvent.start_at).all()

    if not tasks and not child_rows:
        return []

    # ── Batched display-name lookups (never one query per occurrence) ────────
    task_type_names = _task_type_names_by_id(
        db,
        {t.task_type_id for t in tasks} | {c.task_type_id for c, _ in child_rows},
    )
    room_names = _names_by_id(db, Room, {t.room_id for t in tasks}, "name")

    schedule_detail_ids = {c.schedule_detail_id for c, _ in child_rows}
    reservation_id_by_detail = dict(
        db.query(
            FacilityScheduleDetail.id, FacilityScheduleDetail.reservation_id
        ).filter(FacilityScheduleDetail.id.in_(schedule_detail_ids))
        if schedule_detail_ids
        else []
    )
    reservation_ids = {t.reservation_id for t in tasks} | set(
        reservation_id_by_detail.values()
    )
    reservation_nos = _names_by_id(
        db, FacilityReservation, reservation_ids, "reservation_no"
    )

    assigned_by_event = _assigned_user_ids_by_event(
        db, {t.calendar_event_id for t in tasks if t.calendar_event_id}
    )
    assigned_by_child_task = _child_task_personnel_user_ids(
        db, {c.id for c, _ in child_rows}
    )
    user_names = _user_names_by_id(
        db,
        {uid for uids in assigned_by_event.values() for uid in uids}
        | {uid for uids in assigned_by_child_task.values() for uid in uids},
    )

    rows: list[dict] = []
    for task in tasks:
        assignees = assigned_by_event.get(task.calendar_event_id, [])
        rows.append(
            {
                "kind": "task",
                "date": task.scheduled_start.date(),
                "start_at": task.scheduled_start,
                "end_at": task.scheduled_end,
                "task_type_name": task_type_names.get(task.task_type_id, ""),
                "room_name": room_names.get(task.room_id, ""),
                "reservation_no": reservation_nos.get(task.reservation_id, ""),
                "personnel": [user_names.get(uid, str(uid)) for uid in assignees],
                "is_completed": task.is_completed,
            }
        )
    for child_task, event in child_rows:
        reservation_id = reservation_id_by_detail.get(child_task.schedule_detail_id)
        assignees = assigned_by_child_task.get(child_task.id, [])
        rows.append(
            {
                "kind": "child_task",
                "date": event.start_at.date(),
                "start_at": event.start_at,
                "end_at": event.end_at,
                "task_type_name": task_type_names.get(child_task.task_type_id, ""),
                "room_name": None,
                "reservation_no": reservation_nos.get(reservation_id, "")
                if reservation_id
                else "",
                "personnel": [user_names.get(uid, str(uid)) for uid in assignees],
                "is_completed": child_task.is_completed,
            }
        )
    rows.sort(key=lambda row: row["start_at"])
    return rows


def calendar_print_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
    room_id: UUID | None = None,
    user_id: UUID | None = None,
) -> dict:
    """A printable schedule for a date range, optionally narrowed to one room
    or one person — the Kamilora equivalent of legacy's `calendar.print.wizard`."""
    window_start, window_end = _day_window(date_from, date_to)
    rows = _calendar_print_rows(
        db,
        company_id=company_id,
        window_start=window_start,
        window_end=window_end,
        room_id=room_id,
        user_id=user_id,
    )

    days_map: dict[date_type, list[dict]] = defaultdict(list)
    for row in rows:
        days_map[row["date"]].append(row)
    days = [
        {"date": day, "occurrences": occurrences}
        for day, occurrences in sorted(days_map.items())
    ]

    filter_room = None
    if room_id is not None:
        filter_room = (
            db.query(Room.name)
            .filter(Room.id == room_id, Room.company_id == company_id)
            .scalar()
        )
    filter_user = None
    if user_id is not None:
        filter_user = _user_names_by_id(db, {user_id}).get(user_id)

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Facility Schedule",
            "subtitle": "Printable calendar",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "meta": {
            "date_from": date_from,
            "date_to": date_to,
            "filter_room": filter_room or "All Rooms",
            "filter_user": filter_user or "All Personnel",
        },
        "stats": {
            "occurrences": len(rows),
            "days": len(days),
            "completed": sum(1 for row in rows if row["is_completed"]),
        },
        "days": days,
    }
