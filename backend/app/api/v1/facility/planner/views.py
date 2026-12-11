"""Study planner, phase 5: two read-only views over Facility's own records.

The study planner writes ordinary Facility records, so Facility's Room
Availability grid and Scheduled board already show what Alf Botchway's Study
Scheduler views showed. Two of his views had no Facility counterpart:

* **Find a housing room** (his room finder): housing rooms free for a new study's
  whole stay plus the room turnaround after it (the planner's housing rule),
  big enough for its animals of the species;
* **Workload by week** (his load view): each person's booked hours of Facility
  work per week (tasks and child tasks they are on, planned or hand-made)
  against their HR weekly hours less approved leave.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from core.validators import company_zone, field_error

from ..models import (
    FacilityChildTask,
    FacilityChildTaskPersonnelLink,
    FacilityReservation,
    FacilityReservationLine,
    FacilityTask,
    ReservationState,
    Room,
    RoomSpeciesCapacity,
    RoomStatus,
    RoomType,
)
from .config import planner_settings, room_rules, work_kind_map
from .events import HOUSING_ROLE

HORIZON_DAYS = 730
MAX_STAY_DAYS = 730
MAX_WEEKS = 26


# ── Find a housing room ─────────────────────────────────────────────────────


def _merge(ranges: list[tuple[date, date]]) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def first_free(
    ranges: list[tuple[date, date]], start: date, days: int
) -> tuple[date | None, date | None]:
    """The first date from ``start`` with ``days`` clear days, and the last clear
    day after it (None = clear as far as anything is booked)."""
    merged = _merge(ranges)
    d = start
    for _ in range(len(merged) + 1):
        clash = next(
            (r for r in merged if r[0] <= d + timedelta(days=days - 1) and r[1] >= d),
            None,
        )
        if clash is None:
            break
        d = clash[1] + timedelta(days=1)
    if (d - start).days > HORIZON_DAYS:
        return None, None
    nxt = next((r[0] for r in merged if r[0] > d), None)
    return d, (nxt - timedelta(days=1)) if nxt else None


def housing_finder(
    db: Session,
    *,
    company_id: UUID,
    start: date,
    days: int,
    animals: int | None,
    species_id: UUID | None,
) -> dict[str, Any]:
    """Housing rooms free for ``days`` days from ``start`` (plus the turnaround),
    soonest first; a room busy on ``start`` shows when it becomes free."""
    if not 1 <= days <= MAX_STAY_DAYS:
        raise field_error("days", f"Days must be between 1 and {MAX_STAY_DAYS}.")
    if animals is not None and not 1 <= animals <= 100_000:
        raise field_error("animals", "Animals must be between 1 and 100000.")
    turnaround = int(planner_settings(db, company_id)["room_turnaround_days"])
    raw_tt = (work_kind_map(db, company_id).get(HOUSING_ROLE.lower()) or {}).get(
        "task_type_id"
    )
    housing_tt = UUID(str(raw_tt)) if raw_tt else None
    # Housing rooms: rooms with no Room Rules, or whose rules allow the
    # "Animal housing" kind of work's Task Type.
    rules = room_rules(db, company_id)
    caps = (
        dict(
            db.query(RoomSpeciesCapacity.room_id, RoomSpeciesCapacity.capacity).filter(
                RoomSpeciesCapacity.company_id == company_id,
                RoomSpeciesCapacity.species_id == species_id,
            )
        )
        if species_id
        else {}
    )
    booked: dict[UUID, list[tuple[date, date, str]]] = {}
    for room_id, a, b, no, num in (
        db.query(
            FacilityReservationLine.room_id,
            FacilityReservationLine.check_in,
            FacilityReservationLine.check_out,
            FacilityReservation.reservation_no,
            FacilityReservation.study_number,
        )
        .join(
            FacilityReservation,
            FacilityReservation.id == FacilityReservationLine.reservation_id,
        )
        .filter(
            FacilityReservationLine.company_id == company_id,
            FacilityReservation.is_active.is_(True),
            FacilityReservation.state.notin_(
                [ReservationState.cancel, ReservationState.draft]
            ),
            FacilityReservationLine.check_out >= start - timedelta(days=turnaround),
        )
    ):
        booked.setdefault(room_id, []).append((a, b, num or no))
    pad = timedelta(days=turnaround)
    rows = []
    for room, type_name in (
        db.query(Room, RoomType.name)
        .outerjoin(RoomType, RoomType.id == Room.room_type_id)
        .filter(Room.company_id == company_id, Room.is_active.is_(True))
        .order_by(Room.name)
    ):
        if room.id in rules and (
            housing_tt is None or housing_tt not in rules[room.id]
        ):
            continue
        if room.status == RoomStatus.maintenance:
            continue
        capacity = caps.get(room.id, room.capacity or 0)
        if animals and capacity < animals:
            continue
        stays = booked.get(room.id, [])
        # A booking keeps the room until its end plus the turnaround (the planner's rule).
        whole = [(a, b + pad) for a, b, _ in stays]
        d, until = first_free(whole, start, days + turnaround)
        if d is None:
            continue
        if until is not None:
            until -= (
                pad  # the last day a stay can end and still leave its turnaround clear
            )
        nxt = next((w for a, b, w in sorted(stays) if a > d), None)
        rows.append(
            {
                "room_id": room.id,
                "name": room.name,
                "type": type_name,
                "capacity": capacity,
                "free_from": d,
                "free_until": until,
                "wait_days": (d - start).days,
                "next_booking": nxt,
            }
        )
    rows.sort(key=lambda x: (x["free_from"], -x["capacity"], x["name"]))
    return {
        "start": start,
        "days": days,
        "animals": animals,
        "turnaround_days": turnaround,
        # Some rooms have Room Rules: those that don't allow housing are left out.
        "housing_rooms_only": bool(rules),
        "rooms": rows,
    }


# ── Workload by week ────────────────────────────────────────────────────────


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def workload(
    db: Session, *, company_id: UUID, start: date, weeks: int
) -> dict[str, Any]:
    """Booked hours of Facility work per person per week (Monday to Sunday), and
    the hours they have: HR weekly hours less approved leave on working days."""
    from api.v1.calendar.models import AttendeeStatus, CalendarAttendee, CalendarEvent
    from api.v1.hr.models import Employee, EmployeeLeave, EmployeeStatus, LeaveStatus

    if not 1 <= weeks <= MAX_WEEKS:
        raise field_error("weeks", f"Show 1 to {MAX_WEEKS} weeks.")
    first = _monday(start)
    mondays = [first + timedelta(weeks=i) for i in range(weeks)]
    last = first + timedelta(weeks=weeks) - timedelta(days=1)
    zone = company_zone(db, company_id)
    t0 = datetime.combine(first, time.min, zone).astimezone(UTC)
    t1 = datetime.combine(last + timedelta(days=1), time.min, zone).astimezone(UTC)

    def week_of(dt: datetime) -> int | None:
        i = (_monday(dt.astimezone(zone).date()) - first).days // 7
        return i if 0 <= i < weeks else None

    booked: dict[UUID, list[float]] = {}
    tasks: dict[UUID, list[int]] = {}

    def add(uid: UUID, s: datetime, e: datetime) -> None:
        i = week_of(s)
        if i is None:
            return
        booked.setdefault(uid, [0.0] * weeks)[i] += (e - s).total_seconds() / 3600
        tasks.setdefault(uid, [0] * weeks)[i] += 1

    for uid, s, e in (
        db.query(
            CalendarAttendee.user_id,
            FacilityTask.scheduled_start,
            FacilityTask.scheduled_end,
        )
        .join(CalendarEvent, CalendarEvent.id == FacilityTask.calendar_event_id)
        .join(CalendarAttendee, CalendarAttendee.event_id == CalendarEvent.id)
        .filter(
            FacilityTask.company_id == company_id,
            FacilityTask.scheduled_start < t1,
            FacilityTask.scheduled_end > t0,
            CalendarEvent.is_cancelled.is_(False),
            CalendarAttendee.is_organizer.is_(False),
            CalendarAttendee.status != AttendeeStatus.declined,
        )
    ):
        add(uid, s, e)
    for uid, s, e in (
        db.query(
            FacilityChildTaskPersonnelLink.user_id,
            FacilityChildTask.scheduled_start,
            FacilityChildTask.scheduled_end,
        )
        .join(
            FacilityChildTask,
            FacilityChildTask.id == FacilityChildTaskPersonnelLink.child_task_id,
        )
        .filter(
            FacilityChildTaskPersonnelLink.company_id == company_id,
            FacilityChildTask.scheduled_start < t1,
            FacilityChildTask.scheduled_end > t0,
        )
    ):
        add(uid, s, e)

    employees = (
        db.query(Employee)
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
            Employee.user_id.isnot(None),
        )
        .all()
    )
    leave: dict[UUID, list[tuple[date, date]]] = {}
    if employees:
        for emp, a, b in db.query(
            EmployeeLeave.employee_id, EmployeeLeave.start_date, EmployeeLeave.end_date
        ).filter(
            EmployeeLeave.employee_id.in_([e.id for e in employees]),
            EmployeeLeave.status == LeaveStatus.approved,
            EmployeeLeave.start_date <= last,
            EmployeeLeave.end_date >= first,
        ):
            leave.setdefault(emp, []).append((a, b))
    people = []
    for emp in employees:
        daily = float(emp.max_daily_hours or 8)
        weekly = float(emp.max_weekly_hours or 40)
        have = []
        for mon in mondays:
            off = sum(
                1
                for i in range(5)
                if any(
                    a <= mon + timedelta(days=i) <= b for a, b in leave.get(emp.id, [])
                )
            )
            have.append(round(max(0.0, weekly - off * daily), 1))
        hours = [round(h, 1) for h in booked.get(emp.user_id, [0.0] * weeks)]
        if not any(hours) and not leave.get(emp.id):
            continue  # nobody booked and nothing to show
        name = f"{(emp.preferred_name or emp.first_name or '').strip()} {emp.last_name or ''}".strip()
        people.append(
            {
                "user_id": emp.user_id,
                "name": name,
                "booked": hours,
                "tasks": tasks.get(emp.user_id, [0] * weeks),
                "available": have,
                "over": [
                    round(h - c, 1) if h > c else 0
                    for h, c in zip(hours, have, strict=True)
                ],
            }
        )
    people.sort(key=lambda p: (-sum(p["booked"]), p["name"]))
    return {"weeks": mondays, "people": people}
