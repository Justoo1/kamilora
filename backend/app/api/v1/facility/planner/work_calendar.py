"""Putting facility work into people's calendars (phase 6, from Alf Botchway's
``facility_work/calendar.py``).

A planner publishes a date range when it is ready; until then changes stay on
the Facility Work board. One calendar entry per day of a task: the room as the
place, the people as attendees who accept it, a reminder before it starts.
Publishing again updates the same entries, cancels those whose day has nobody
(or no longer happens), and asks people to accept again only when the time,
place or title changed for them. Nothing here commits.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from core.db import safe_flush
from core.validators import company_zone

from .models import (
    FacilityWorkAssignment,
    FacilityWorkCalendarLink,
    FacilityWorkTask,
)

RES_MODEL = "facility_work.task"
REMINDER_MINUTES = 30


def _at(day: date, m: int, tz: ZoneInfo) -> datetime:
    return (datetime.combine(day, time.min, tz) + timedelta(minutes=m)).astimezone(UTC)


def fields(
    t: FacilityWorkTask, day: date, room: str | None, tz: ZoneInfo
) -> dict[str, Any]:
    m0 = t.start_time.hour * 60 + t.start_time.minute
    lines = [f"Facility work: {t.name}"]
    if t.notes:
        lines.append(f"What to do: {t.notes}")
    lines.append("Accept this entry to confirm you've seen it.")
    return {
        "title": f"Facility work · {t.name}"[:255],
        "description": "\n".join(lines),
        "location": room[:255] if room else None,
        "start_at": _at(day, m0, tz),
        "end_at": _at(day, min(1440, m0 + t.duration_minutes), tz),
        "timezone": tz.key,
    }


def fingerprint(f: dict[str, Any]) -> str:
    parts = [f["title"], f["location"], f["start_at"], f["end_at"]]
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


def state(
    db: Session, company_id: UUID, first: date, last: date
) -> dict[tuple[str, date], FacilityWorkCalendarLink]:
    return {
        (str(link.task_id), link.day): link
        for link in db.query(FacilityWorkCalendarLink).filter(
            FacilityWorkCalendarLink.company_id == company_id,
            FacilityWorkCalendarLink.day >= first,
            FacilityWorkCalendarLink.day <= last,
        )
    }


def status_of(link: FacilityWorkCalendarLink | None, people: list[str], fp: str) -> str:
    """none (never published, or cancelled and still empty) | current | changed."""
    if link is None or link.cancelled:
        return "changed" if people and link is not None else "none"
    if sorted(link.attendee_ids or []) != sorted(people) or link.fingerprint != fp:
        return "changed"
    return "current"


def publish(
    db: Session,
    company_id: UUID,
    user_id: UUID,
    first: date,
    last: date,
    rooms: dict[str, str],
    occurrences: list[tuple[FacilityWorkTask, date]],
) -> dict[str, int]:
    """``occurrences``: [(task, day)] that happen between the dates."""
    from api.v1.calendar.models import (
        AlarmType,
        AttendeeStatus,
        CalendarAlarm,
        CalendarAttendee,
        CalendarEvent,
    )

    tz = company_zone(db, company_id)
    links = state(db, company_id, first, last)
    people: dict[tuple[str, date], list[str]] = {}
    for tid, d, u in db.query(
        FacilityWorkAssignment.task_id,
        FacilityWorkAssignment.day,
        FacilityWorkAssignment.user_id,
    ).filter(
        FacilityWorkAssignment.company_id == company_id,
        FacilityWorkAssignment.day >= first,
        FacilityWorkAssignment.day <= last,
    ):
        people.setdefault((str(tid), d), []).append(str(u))
    summary = {
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "cancelled": 0,
        "asked_to_accept": 0,
    }

    def event_of(link):
        if link is None or link.event_id is None:
            return None
        return db.query(CalendarEvent).filter(CalendarEvent.id == link.event_id).first()

    seen: set[tuple[str, date]] = set()
    for t, d in occurrences:
        key = (str(t.id), d)
        users = sorted(set(people.get(key, [])))
        if not users:
            continue
        seen.add(key)
        f = fields(t, d, rooms.get(str(t.room_id)) if t.room_id else None, tz)
        fp = fingerprint(f)
        link = links.get(key)
        ev = event_of(link)
        if ev is None:
            ev = CalendarEvent(
                company_id=company_id,
                owner_id=user_id,
                allow_overtime=True,
                res_model=RES_MODEL,
                res_id=t.id,
                **f,
            )
            db.add(ev)
            safe_flush(db)
            for u in users:
                db.add(
                    CalendarAttendee(
                        company_id=company_id,
                        event_id=ev.id,
                        user_id=UUID(u),
                        status=AttendeeStatus.needs_action,
                        is_organizer=False,
                    )
                )
            db.add(
                CalendarAlarm(
                    company_id=company_id,
                    event_id=ev.id,
                    alarm_type=AlarmType.notification,
                    minutes_before=REMINDER_MINUTES,
                )
            )
            if link is None:
                link = FacilityWorkCalendarLink(
                    company_id=company_id, task_id=t.id, day=d, fingerprint=fp
                )
                db.add(link)
            link.event_id, link.attendee_ids = ev.id, users
            link.fingerprint, link.cancelled = fp, False
            summary["created"] += 1
            summary["asked_to_accept"] += len(users)
            continue
        moved = link.fingerprint != fp or link.cancelled or ev.is_cancelled
        if not moved and sorted(link.attendee_ids or []) == users:
            summary["unchanged"] += 1
            continue
        for k, v in f.items():
            setattr(ev, k, v)
        ev.is_cancelled = False
        current = {
            str(a.user_id): a
            for a in db.query(CalendarAttendee).filter(
                CalendarAttendee.event_id == ev.id,
                CalendarAttendee.is_organizer.is_(False),
            )
        }
        for u, a in current.items():
            if u not in users:
                db.delete(a)
        for u in users:
            a = current.get(u)
            if a is None:
                db.add(
                    CalendarAttendee(
                        company_id=company_id,
                        event_id=ev.id,
                        user_id=UUID(u),
                        status=AttendeeStatus.needs_action,
                        is_organizer=False,
                    )
                )
                summary["asked_to_accept"] += 1
            elif moved:
                a.status = AttendeeStatus.needs_action  # time or place changed
                summary["asked_to_accept"] += 1
        link.attendee_ids, link.fingerprint, link.cancelled = users, fp, False
        summary["updated"] += 1
    # Entries whose day now has nobody, or no longer happens (task changed or retired).
    for key, link in links.items():
        if key in seen or link.cancelled:
            continue
        ev = event_of(link)
        if ev is not None:
            ev.is_cancelled = True
        link.cancelled, link.attendee_ids = True, []
        summary["cancelled"] += 1
    return summary
