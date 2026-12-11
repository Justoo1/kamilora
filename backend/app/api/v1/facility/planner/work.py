"""General facility work (phase 6, from Alf Botchway's ``facility_work``): work
with no reservation - cleaning, maintenance, checks - on a weekday rota.

* A task happens once, or on set weekdays between two dates, at a time, for so
  many minutes, needing so many people, optionally in a room it blocks.
* Only people in the **Facility Work Staff** group are put on it. Whether they
  are free is worked out with the study planner's own people data
  (``staffing.load_people``): calendar entries, approved leave (a rule) and
  requested leave (a warning), Facility child tasks, consultants' terms, HR's
  daily and weekly hours, and other facility work.
* "Fill gaps" shares the work out evenly (fewest facility-work minutes in the
  range first) and never breaks a rule; what can't be filled stays a gap.
* Calendars get the work only when a planner publishes a date range
  (``work_calendar``). Retiring a task removes its future assignments and
  cancels its future calendar entries; past ones stay on record.
* Every change is written to an append-only audit log.

The study planner treats facility work as busy: assigned people
(``staffing.load_people``) and blocked rooms (``staffing.load_rooms``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.search import ilike_any
from core.validators import clean_text, company_today, company_zone, field_error

from ..models import Room
from . import rules as R
from .design import _user_name
from .models import (
    FacilityWorkAssignment,
    FacilityWorkAuditEntry,
    FacilityWorkCalendarLink,
    FacilityWorkTask,
)

STAFF_GROUP = "Facility Work Staff"
CATEGORIES = {
    "cleaning": "Cleaning",
    "maintenance": "Maintenance",
    "check": "Check",
    "other": "Other",
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_DAYS = 62
NAME_MAX = 255
NOTES_MAX = 2000
SORT_KEYS = {"name", "category", "room", "start_date", "start_time", "people_needed"}


# ── Audit trail ─────────────────────────────────────────────────────────────


def audit(
    db: Session,
    company_id: UUID,
    user_id: UUID | None,
    action: str,
    summary: str,
    task_id: UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Append one audit row in the caller's transaction."""
    db.add(
        FacilityWorkAuditEntry(
            company_id=company_id,
            user_id=user_id,
            user_name=_user_name(db, user_id) if user_id else "System",
            action=action,
            summary=summary,
            task_id=task_id,
            details=jsonable_encoder(details or {}),
        )
    )


def list_audit(
    db: Session, company_id: UUID, *, q: str | None, task_id: UUID | None
) -> list[dict[str, Any]]:
    query = db.query(FacilityWorkAuditEntry).filter(
        FacilityWorkAuditEntry.company_id == company_id
    )
    if task_id:
        query = query.filter(FacilityWorkAuditEntry.task_id == task_id)
    cond = ilike_any(
        q, FacilityWorkAuditEntry.summary, FacilityWorkAuditEntry.user_name
    )
    if cond is not None:
        query = query.filter(cond)
    return [
        {
            "id": r.id,
            "occurred_at": r.occurred_at,
            "user": r.user_name,
            "action": r.action,
            "summary": r.summary,
            "task_id": r.task_id,
        }
        for r in query.order_by(
            FacilityWorkAuditEntry.occurred_at.desc(), FacilityWorkAuditEntry.id
        ).limit(2000)
    ]


# ── When ────────────────────────────────────────────────────────────────────


def occurrences(task: FacilityWorkTask, first: date, last: date) -> list[date]:
    """The days ``task`` happens between ``first`` and ``last`` (both included)."""
    if not task.active:
        return []
    if not task.weekdays:
        return [task.start_date] if first <= task.start_date <= last else []
    a = max(first, task.start_date)
    b = min(last, task.end_date) if task.end_date else last
    out, d = [], a
    while d <= b:
        if d.weekday() in task.weekdays:
            out.append(d)
        d += timedelta(days=1)
    return out


def minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def label(task: FacilityWorkTask) -> str:
    return f"Facility work: {task.name}"


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _end(task: FacilityWorkTask) -> int:
    return min(1440, minutes(task.start_time) + task.duration_minutes)


def when_text(task: FacilityWorkTask) -> str:
    if not task.weekdays:
        return f"Once, {task.start_date:%d %b %Y}"
    days = ", ".join(WEEKDAYS[d] for d in sorted(task.weekdays))
    until = f" until {task.end_date:%d %b %Y}" if task.end_date else ""
    return f"{days} from {task.start_date:%d %b %Y}{until}"


# ── Tasks ───────────────────────────────────────────────────────────────────


def _task(db: Session, company_id: UUID, task_id: UUID) -> FacilityWorkTask:
    t = (
        db.query(FacilityWorkTask)
        .filter(
            FacilityWorkTask.id == task_id, FacilityWorkTask.company_id == company_id
        )
        .first()
    )
    if t is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Facility work not found."
        )
    return t


def _rooms(db: Session, company_id: UUID) -> dict[str, str]:
    return {
        str(i): n
        for i, n in db.query(Room.id, Room.name).filter(Room.company_id == company_id)
    }


def task_out(t: FacilityWorkTask, rooms: dict[str, str]) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "name": t.name,
        "category": t.category,
        "room_id": str(t.room_id) if t.room_id else None,
        "room": rooms.get(str(t.room_id)) if t.room_id else None,
        "start_date": t.start_date,
        "end_date": t.end_date,
        "weekdays": sorted(int(x) for x in (t.weekdays or [])),
        "start_time": t.start_time.strftime("%H:%M"),
        "end_time": _hhmm(_end(t)),
        "duration_minutes": t.duration_minutes,
        "people_needed": t.people_needed,
        "blocks_room": t.blocks_room,
        "notes": t.notes,
        "active": t.active,
        "retired_at": t.retired_at,
    }


def list_tasks(
    db: Session,
    company_id: UUID,
    *,
    q: str | None,
    state: str,
    sort: str | None,
) -> list[dict[str, Any]]:
    query = db.query(FacilityWorkTask).filter(FacilityWorkTask.company_id == company_id)
    if state == "active":
        query = query.filter(FacilityWorkTask.active.is_(True))
    elif state == "retired":
        query = query.filter(FacilityWorkTask.active.is_(False))
    cond = ilike_any(q, FacilityWorkTask.name, FacilityWorkTask.notes)
    if cond is not None:
        query = query.filter(cond)
    rooms = _rooms(db, company_id)
    rows = [task_out(t, rooms) for t in query.all()]
    key = (sort or "name").lstrip("-")
    if key not in SORT_KEYS:
        key = "name"

    def k(r: dict[str, Any]):
        v = r[key]
        return (v is None, str(v).lower() if isinstance(v, str) else v, r["id"])

    rows.sort(key=k, reverse=bool(sort and sort.startswith("-")))
    return rows


def _clean(db: Session, company_id: UUID, data: dict[str, Any]) -> dict[str, Any]:
    name = clean_text(data.get("name"))
    if not name:
        raise field_error("name", "Name is required.")
    if data["category"] not in CATEGORIES:
        raise field_error("category", "Choose Cleaning, Maintenance, Check or Other.")
    if data.get("end_date") and data["end_date"] < data["start_date"]:
        raise field_error("end_date", "End date must be on or after Start date.")
    days = sorted({int(d) for d in data.get("weekdays") or []})
    if any(not 0 <= d <= 6 for d in days):
        raise field_error("weekdays", "Choose weekdays from Monday to Sunday.")
    if not days and data.get("end_date"):
        raise field_error(
            "end_date", "Work done once has no end date. Choose weekdays to repeat it."
        )
    if minutes(data["start_time"]) + data["duration_minutes"] > 1440:
        raise field_error("duration_minutes", "The work must end by midnight.")
    if data.get("room_id") and str(data["room_id"]) not in _rooms(db, company_id):
        raise field_error("room_id", "Choose a room from the list.")
    return {
        **data,
        "name": name,
        "weekdays": days,
        "notes": clean_text(data.get("notes")),
    }


def _describe(field: str, v: Any, rooms: dict[str, str]) -> str:
    if v is None or v == "" or v == []:
        return "—"
    if field == "category":
        return CATEGORIES.get(v, v)
    if field == "room_id":
        return rooms.get(str(v), "a room")
    if field == "weekdays":
        return ", ".join(WEEKDAYS[d] for d in v)
    if field == "blocks_room":
        return "yes" if v else "no"
    if isinstance(v, date):
        return f"{v:%d %b %Y}"
    return str(v)


FIELD_LABELS = {
    "name": "Name",
    "category": "Kind",
    "room_id": "Room",
    "start_date": "Start date",
    "end_date": "End date",
    "weekdays": "Weekdays",
    "start_time": "Start time",
    "duration_minutes": "Minutes",
    "people_needed": "People needed",
    "blocks_room": "Blocks the room",
    "notes": "Notes",
}


def save_task(
    db: Session,
    company_id: UUID,
    user_id: UUID,
    data: dict[str, Any],
    task_id: UUID | None = None,
) -> dict[str, Any]:
    clean = _clean(db, company_id, data)
    rooms = _rooms(db, company_id)
    if task_id is None:
        t = FacilityWorkTask(company_id=company_id, created_by_id=user_id, active=True)
        before = None
    else:
        t = _task(db, company_id, task_id)
        if not t.active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This facility work is retired and can't be changed.",
            )
        before = {f: getattr(t, f) for f in FIELD_LABELS}
    for f in FIELD_LABELS:
        setattr(t, f, clean.get(f))
    if task_id is None:
        db.add(t)
        db.flush()
        audit(
            db,
            company_id,
            user_id,
            "task_added",
            f"Added {t.name}: {when_text(t)}, {_hhmm(minutes(t.start_time))}-{_hhmm(_end(t))}, "
            f"{t.people_needed} {'person' if t.people_needed == 1 else 'people'}.",
            t.id,
        )
    else:
        assert before is not None
        changes = []
        for f, label_ in FIELD_LABELS.items():
            old, new = before[f], getattr(t, f)
            if f == "start_time":
                old, new = old.strftime("%H:%M"), new.strftime("%H:%M")
            if old != new:
                changes.append(
                    f"{label_}: {_describe(f, old, rooms)} → {_describe(f, new, rooms)}"
                )
        if changes:
            audit(
                db,
                company_id,
                user_id,
                "task_changed",
                f"Changed {t.name}: " + "; ".join(changes) + ".",
                t.id,
            )
    safe_commit(db)
    db.refresh(t)
    return task_out(t, rooms)


def retire_tasks(
    db: Session, company_id: UUID, user_id: UUID, ids: list[UUID]
) -> dict[str, int]:
    """Retire: no more days; future assignments are removed and their calendar
    entries cancelled. Past ones stay on record."""
    from api.v1.calendar.models import CalendarEvent

    today = company_today(db, company_id)
    out = {"retired": 0, "assignments_removed": 0, "entries_cancelled": 0}
    for tid in ids:
        t = _task(db, company_id, tid)
        if not t.active:
            continue
        t.active, t.retired_at = False, datetime.now(UTC)
        removed = (
            db.query(FacilityWorkAssignment)
            .filter(
                FacilityWorkAssignment.task_id == t.id,
                FacilityWorkAssignment.day >= today,
            )
            .delete(synchronize_session=False)
        )
        cancelled = 0
        for link in db.query(FacilityWorkCalendarLink).filter(
            FacilityWorkCalendarLink.task_id == t.id,
            FacilityWorkCalendarLink.day >= today,
            FacilityWorkCalendarLink.cancelled.is_(False),
        ):
            ev = (
                db.query(CalendarEvent)
                .filter(CalendarEvent.id == link.event_id)
                .first()
                if link.event_id
                else None
            )
            if ev is not None:
                ev.is_cancelled = True
            link.cancelled, link.attendee_ids = True, []
            cancelled += 1
        audit(
            db,
            company_id,
            user_id,
            "task_retired",
            f"Retired {t.name}: {removed} future assignment{'' if removed == 1 else 's'} removed, "
            f"{cancelled} calendar entr{'y' if cancelled == 1 else 'ies'} cancelled.",
            t.id,
        )
        out["retired"] += 1
        out["assignments_removed"] += removed
        out["entries_cancelled"] += cancelled
    safe_commit(db)
    return out


# ── People ──────────────────────────────────────────────────────────────────


def staff_ids(db: Session, company_id: UUID) -> set[str]:
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    return {
        str(u)
        for (u,) in db.query(UserGroup.user_id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            SecurityGroup.app_name == "facility",
            SecurityGroup.name == STAFF_GROUP,
            UserGroup.company_id == company_id,
        )
    }


def _people(
    db: Session, company_id: UUID, first: date, last: date
) -> list[R.PersonInfo]:
    """Facility Work Staff with everything they are booked for."""
    from .people import terms_for
    from .staffing import load_people

    staff = staff_ids(db, company_id)
    if not staff:
        return []
    people = load_people(
        db,
        company_id,
        None,
        {},
        set(),
        [],
        first,
        last,
        company_zone(db, company_id),
        terms=terms_for(db, company_id),
    )
    return [p for p in people if p.user_id in staff]


def status_of(
    p: R.PersonInfo,
    task: FacilityWorkTask,
    day: date,
    on_it: set[str],
    extra: dict[str, list] | None = None,
) -> tuple[str, str | None]:
    """("ok" | "on_task" | "busy" | "hours" | "unavailable", why) for ``p`` on
    ``task`` that day. ``extra``: assignments made in this run."""
    if p.user_id in on_it:
        return "on_task", "Already on it"
    leave = next(((a, b) for a, b in p.leave if a <= day <= b), None)
    if leave:
        return "unavailable", "On approved leave"
    away = p.away(day)
    if away:
        return "unavailable", away
    s0, s1 = minutes(task.start_time), _end(task)
    mine = label(task)
    busy = [
        b
        for b in p.busy
        # This task's own day, already booked (re-checking a person on it).
        if not (b.source == "facility_work" and b.what == mine and b.date == day)
    ]
    busy += [
        R.Busy(d, a, b, what, "facility_work")
        for d, a, b, what in (extra or {}).get(p.user_id, [])
    ]
    for b in busy:
        if b.date == day and b.start < s1 and s0 < b.end:
            return "busy", f"Busy {_hhmm(b.start)}-{_hhmm(b.end)}: {b.what}"
    work = sum(b.end - b.start for b in busy if b.date == day and b.counts_as_work)
    if work + (s1 - s0) > p.max_daily_minutes:
        return "hours", f"Over the daily limit ({p.max_daily_minutes / 60:g} h)"
    if p.max_weekly_minutes:
        monday = day - timedelta(days=day.weekday())
        week = sum(
            b.end - b.start
            for b in busy
            if b.counts_as_work and monday <= b.date <= monday + timedelta(days=6)
        )
        if week + (s1 - s0) > p.max_weekly_minutes:
            return "hours", f"Over the weekly limit ({p.max_weekly_minutes / 60:g} h)"
    asked = p.leave_requested(day)
    return "ok", (
        f"Has asked for leave {asked[0]:%d %b} to {asked[1]:%d %b} (not approved yet)"
        if asked
        else None
    )


def _assigned(
    db: Session, company_id: UUID, first: date, last: date
) -> dict[tuple[str, date], list[str]]:
    out: dict[tuple[str, date], list[str]] = {}
    for tid, d, u in db.query(
        FacilityWorkAssignment.task_id,
        FacilityWorkAssignment.day,
        FacilityWorkAssignment.user_id,
    ).filter(
        FacilityWorkAssignment.company_id == company_id,
        FacilityWorkAssignment.day >= first,
        FacilityWorkAssignment.day <= last,
    ):
        out.setdefault((str(tid), d), []).append(str(u))
    return out


def _names(db: Session, ids: set[str]) -> dict[str, str]:
    return {u: _user_name(db, UUID(u)) for u in ids}


def candidates(
    db: Session, company_id: UUID, task_id: UUID, day: date
) -> list[dict[str, Any]]:
    t = _task(db, company_id, task_id)
    on_it = set(_assigned(db, company_id, day, day).get((str(t.id), day), []))
    order = {"ok": 0, "on_task": 1, "hours": 2, "busy": 3, "unavailable": 4}
    out = []
    for p in _people(db, company_id, day, day):
        st, why = status_of(p, t, day, on_it)
        out.append(
            {
                "user_id": p.user_id,
                "name": p.name,
                "status": st,
                "reason": why,
                "consultant": p.consultant,
            }
        )
    out.sort(key=lambda x: (order[x["status"]], x["reason"] is not None, x["name"]))
    return out


# ── The board ───────────────────────────────────────────────────────────────


def _range(first: date, last: date) -> None:
    if last < first:
        raise field_error("end", "End must be on or after Start.")
    if (last - first).days > MAX_DAYS:
        raise field_error("end", f"Show at most {MAX_DAYS} days.")


def _active(db: Session, company_id: UUID) -> list[FacilityWorkTask]:
    return (
        db.query(FacilityWorkTask)
        .filter(
            FacilityWorkTask.company_id == company_id,
            FacilityWorkTask.active.is_(True),
        )
        .all()
    )


def board(
    db: Session,
    company_id: UUID,
    first: date,
    last: date,
    *,
    user_id: UUID | None = None,
) -> dict[str, Any]:
    """Every day of every active task between the dates, with who is on it,
    the gap, and whether its calendar entry is current. ``user_id``: only the
    days that person is on (My facility work)."""
    from . import work_calendar

    _range(first, last)
    rooms = _rooms(db, company_id)
    assigned = _assigned(db, company_id, first, last)
    links = work_calendar.state(db, company_id, first, last)
    tz = company_zone(db, company_id)
    names = _names(db, {u for us in assigned.values() for u in us})
    items = []
    for t in _active(db, company_id):
        for d in occurrences(t, first, last):
            ids = assigned.get((str(t.id), d), [])
            if user_id and str(user_id) not in ids:
                continue
            room = rooms.get(str(t.room_id)) if t.room_id else None
            f = work_calendar.fields(t, d, room, tz)
            fp = work_calendar.fingerprint(f)
            items.append(
                {
                    "task_id": str(t.id),
                    "name": t.name,
                    "category": t.category,
                    "room": room,
                    "blocks_room": t.blocks_room,
                    "notes": t.notes,
                    "day": d,
                    "start": t.start_time.strftime("%H:%M"),
                    "end": _hhmm(_end(t)),
                    "needed": t.people_needed,
                    "people": sorted(
                        (
                            {"user_id": u, "name": names.get(u, "Former employee")}
                            for u in ids
                        ),
                        key=lambda p: p["name"].lower(),
                    ),
                    "gap": max(0, t.people_needed - len(ids)),
                    # none | current | changed (since last published)
                    "calendar": work_calendar.status_of(
                        links.get((str(t.id), d)), ids, fp
                    ),
                }
            )
    items.sort(key=lambda x: (x["day"], x["start"], x["name"].lower()))
    seen = {(i["task_id"], i["day"]) for i in items}
    stale = (
        0
        if user_id
        else sum(1 for k, link in links.items() if not link.cancelled and k not in seen)
    )
    return {
        "start": first,
        "end": last,
        "items": items,
        "gaps": sum(i["gap"] for i in items),
        "staff": len(staff_ids(db, company_id)),
        "to_publish": sum(
            1
            for i in items
            if i["calendar"] == "changed" or (i["calendar"] == "none" and i["people"])
        )
        + stale,
    }


# ── Assigning ───────────────────────────────────────────────────────────────


def _not_past(db: Session, company_id: UUID, day: date) -> None:
    if day < company_today(db, company_id):
        raise field_error("day", "That day has passed; past work stays as it was.")


def assign(
    db: Session, company_id: UUID, user_id: UUID, task_id: UUID, day: date, person: UUID
) -> dict[str, Any]:
    t = _task(db, company_id, task_id)
    _not_past(db, company_id, day)
    if day not in occurrences(t, day, day):
        raise field_error("day", "This work doesn't happen that day.")
    p = next(
        (x for x in _people(db, company_id, day, day) if x.user_id == str(person)), None
    )
    if p is None:
        raise field_error(
            "user_id",
            f"Only people in the {STAFF_GROUP} group can be put on facility work.",
        )
    on_it = set(_assigned(db, company_id, day, day).get((str(t.id), day), []))
    st, why = status_of(p, t, day, on_it)
    if st != "ok":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"{p.name}: {why}."
        )
    db.add(
        FacilityWorkAssignment(
            company_id=company_id,
            task_id=t.id,
            day=day,
            user_id=person,
            assigned_by_id=user_id,
        )
    )
    audit(
        db,
        company_id,
        user_id,
        "assigned",
        f"Put {p.name} on {t.name}, {day:%a %d %b %Y}."
        + (f" Note: {why}." if why else ""),
        t.id,
        {"day": day, "person_id": str(person)},
    )
    safe_commit(db)
    return {"assigned": p.name, "warning": why}


def unassign(
    db: Session, company_id: UUID, user_id: UUID, task_id: UUID, day: date, person: UUID
) -> None:
    t = _task(db, company_id, task_id)
    _not_past(db, company_id, day)
    gone = (
        db.query(FacilityWorkAssignment)
        .filter(
            FacilityWorkAssignment.task_id == t.id,
            FacilityWorkAssignment.day == day,
            FacilityWorkAssignment.user_id == person,
        )
        .delete(synchronize_session=False)
    )
    if not gone:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person isn't on this work that day.",
        )
    audit(
        db,
        company_id,
        user_id,
        "unassigned",
        f"Took {_user_name(db, person)} off {t.name}, {day:%a %d %b %Y}.",
        t.id,
        {"day": day, "person_id": str(person)},
    )
    safe_commit(db)


def fill(
    db: Session, company_id: UUID, user_id: UUID, first: date, last: date
) -> dict[str, Any]:
    """Fill every gap between the dates (from today) with free Facility Work
    Staff, sharing the work out evenly. Existing assignments are kept."""
    _range(first, last)
    first = max(first, company_today(db, company_id))
    if last < first:
        return {"added": 0, "gaps_left": 0}
    people = _people(db, company_id, first, last)
    assigned = _assigned(db, company_id, first, last)
    tasks = {str(t.id): t for t in _active(db, company_id)}
    load: dict[str, int] = {}
    for (tid, _d), us in assigned.items():
        if tid in tasks:
            for u in us:
                load[u] = load.get(u, 0) + tasks[tid].duration_minutes
    extra: dict[str, list] = {}
    added = left = 0
    lines: list[str] = []
    occ = sorted(
        (
            (d, minutes(t.start_time), t)
            for t in tasks.values()
            for d in occurrences(t, first, last)
        ),
        key=lambda x: (x[0], x[1], x[2].name),
    )
    for d, s0, t in occ:
        on_it = set(assigned.get((str(t.id), d), []))
        need = t.people_needed - len(on_it)
        while need > 0:
            free = [
                (p, why)
                for p in people
                for st, why in [status_of(p, t, d, on_it, extra)]
                if st == "ok"
            ]
            if not free:
                left += need
                break
            free.sort(
                key=lambda x: (
                    x[1] is not None,
                    x[0].last_resort,
                    load.get(x[0].user_id, 0),
                    x[0].name,
                )
            )
            p = free[0][0]
            db.add(
                FacilityWorkAssignment(
                    company_id=company_id,
                    task_id=t.id,
                    day=d,
                    user_id=UUID(p.user_id),
                    assigned_by_id=user_id,
                )
            )
            on_it.add(p.user_id)
            assigned.setdefault((str(t.id), d), []).append(p.user_id)
            extra.setdefault(p.user_id, []).append((d, s0, _end(t), label(t)))
            load[p.user_id] = load.get(p.user_id, 0) + t.duration_minutes
            lines.append(f"{p.name} on {t.name}, {d:%a %d %b}")
            added += 1
            need -= 1
    if added or left:
        audit(
            db,
            company_id,
            user_id,
            "filled",
            f"Filled gaps {first:%d %b %Y} to {last:%d %b %Y}: {added} added, {left} left."
            + (
                " " + "; ".join(lines[:50]) + ("…" if len(lines) > 50 else "")
                if lines
                else ""
            ),
            None,
            {"start": first, "end": last, "added": added, "gaps_left": left},
        )
    safe_commit(db)
    return {"added": added, "gaps_left": left}


def publish(
    db: Session, company_id: UUID, user_id: UUID, first: date, last: date
) -> dict[str, int]:
    """Put the facility work between the dates into people's calendars."""
    from . import work_calendar

    _range(first, last)
    occ = [(t, d) for t in _active(db, company_id) for d in occurrences(t, first, last)]
    summary = work_calendar.publish(
        db, company_id, user_id, first, last, _rooms(db, company_id), occ
    )
    audit(
        db,
        company_id,
        user_id,
        "published",
        f"Published {first:%d %b %Y} to {last:%d %b %Y}: {summary['created']} new, "
        f"{summary['updated']} updated, {summary['cancelled']} cancelled, "
        f"{summary['unchanged']} unchanged.",
        None,
        {"start": first, "end": last, **summary},
    )
    safe_commit(db)
    return summary


# ── Read by the study planner ───────────────────────────────────────────────


def busy_people(
    db: Session, company_id: UUID, users: list[str], first: date, last: date
) -> list[tuple[str, date, int, int, str]]:
    """(user, day, start minute, end minute, what) for facility work people are on."""
    if not users:
        return []
    rows = (
        db.query(
            FacilityWorkAssignment.user_id, FacilityWorkAssignment.day, FacilityWorkTask
        )
        .join(FacilityWorkTask, FacilityWorkTask.id == FacilityWorkAssignment.task_id)
        .filter(
            FacilityWorkAssignment.company_id == company_id,
            FacilityWorkAssignment.user_id.in_([UUID(u) for u in users]),
            FacilityWorkAssignment.day >= first,
            FacilityWorkAssignment.day <= last,
            FacilityWorkTask.active.is_(True),
        )
    )
    return [(str(u), d, minutes(t.start_time), _end(t), label(t)) for u, d, t in rows]


def blocked_rooms(
    db: Session, company_id: UUID, first: date, last: date
) -> list[tuple[str, date, int, int, str]]:
    """(room, day, start minute, end minute, what) for facility work that blocks its room."""
    out = []
    for t in (
        db.query(FacilityWorkTask)
        .filter(
            FacilityWorkTask.company_id == company_id,
            FacilityWorkTask.active.is_(True),
            FacilityWorkTask.blocks_room.is_(True),
            FacilityWorkTask.room_id.isnot(None),
        )
        .all()
    ):
        for d in occurrences(t, first, last):
            out.append((str(t.room_id), d, minutes(t.start_time), _end(t), label(t)))
    return out
