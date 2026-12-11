"""Rooms and people for every task of a dosed study (Facility study planner, phase 3).

Alf Botchway's Study Scheduler ``resources.py`` (lab-scheduling hand-over of
2026-11-27), kept as close to his copy as possible; only the "Fix:" messages
name Facility's own pages.

Pure functions: no database, no network. The loader (``resource_data.py``) turns
Kamilora's Facility, HR and calendar records into the plain inputs below; this module
decides, explains and never writes.

Rules (owner decisions, DECISIONS.md, and INSTRUCTIONS.md section 4):

Housing
* A study's animals live in one housing room for the whole in-life span (arrival
  to last necropsy) plus the turnaround days. Rooms are used by one study at a
  time (GLP), so any other occupancy in that window excludes the room.
* A housing room is a room whose *room type* allows the "Animal housing" task
  type. Capacity is the room's capacity for the study species (Facility's
  per-species capacity), else the room's general capacity.
* If no single room holds the study, a split across two rooms (whole groups per
  room) is proposed; it needs approval (Facility Plan Approver).

Rooms for tasks
* Arrival, pretest and TK sampling happen in the group's housing room.
* Every other task needs a room whose room type allows the task's facility task
  type (its first skill). The room must be free (blocks, maintenance, facility
  tasks, recurring tasks, other studies), and a necropsy room must have animal
  capacity left that day.

People
* A person can do a skill on a date when HR has an *approved* hands-on record
  for that skill and species (owner, 2026-11-24: once trained, a person stays
  qualified; there is no expiry date); they are not on approved leave; they are free at that time
  (calendar, facility tasks, other studies, this study); and the day's work
  stays within their daily hour cap.
* Nobody fills two slots of one task. Assignments are sticky (whoever had a
  slot last time keeps it if still eligible), then the least-loaded person.
* A slot nobody can fill is a *gap*: highlighted, not blocking (owner decision).
* A pinned (manually chosen) person who is double booked is *held back*: kept on
  the plan, left off at publish. A pinned person without a current competency or
  on leave is *invalid* and must be changed (GLP; no override).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

HOUSING_ROLE = "Animal housing"
HOUSED_KINDS = ("arrival", "pretest", "tk", "routine", "fasting")


# ── Inputs ──────────────────────────────────────────────────────────────────


@dataclass
class Busy:
    date: date
    start: int  # minutes after midnight, local time
    end: int
    what: str
    source: str  # calendar | facility | study | block | recurring
    counts_as_work: bool = True


@dataclass
class RoomInfo:
    id: str
    name: str
    type_name: str | None
    task_types: set[str]
    capacity: int  # animals of the study species
    available: bool = True  # active and not under maintenance
    status_note: str | None = None
    connections: set[str] = field(default_factory=set)
    # 2026-12-01: a room with no Room Rules may be used for any work.
    any_task: bool = False
    busy: list[Busy] = field(default_factory=list)
    occupied: list[tuple[date, date, str]] = field(
        default_factory=list
    )  # other studies' housing
    blocked: list[tuple[date, date, str]] = field(
        default_factory=list
    )  # whole days blocked
    animals_booked: dict[date, int] = field(
        default_factory=dict
    )  # other studies' necropsies


#: Trained is qualified (owner, 2026-11-24): an approved hands-on record never runs out.
NO_EXPIRY = date.max
WEEKDAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass
class PersonInfo:
    user_id: str
    name: str
    max_daily_minutes: int
    qualified_until: dict[
        str, date
    ]  # skill id -> NO_EXPIRY when trained for it (study species)
    not_qualified: dict[str, str] = field(default_factory=dict)  # skill id -> why not
    leave: list[tuple[date, date]] = field(default_factory=list)
    busy: list[Busy] = field(default_factory=list)
    # Consultants (owner, 2026-11-24): HR employment type Contractor. They are booked only on
    # their agreed dates and weekdays, and (last_resort) employees first: a consultant gets a task when no
    # TRAINED employee is free for it - so work only a consultant is trained for always goes to them.
    consultant: bool = False
    last_resort: bool = False
    available_from: date | None = None
    available_to: date | None = None
    weekdays: tuple[int, ...] = ()  # 0 = Monday; empty = any day
    # Owner, 2026-11-26: HR's "approved to train" also qualifies a person, but people competent to
    # perform come first. Skill ids this person holds only through approval to train:
    train_only: set[str] = field(default_factory=set)
    # Owner, 2026-11-26 (ideas from the old facility_reservation module):
    max_weekly_minutes: int = (
        0  # HR's weekly hours (Monday-Sunday); 0 = no weekly limit
    )
    pending_leave: list[tuple[date, date]] = field(
        default_factory=list
    )  # requested, not yet approved

    def week_work(self, d: date) -> int:
        """Minutes of work already in this person's calendar in the week (Mon-Sun) of ``d``."""
        wk = week_of(d)
        return sum(
            b.end - b.start
            for b in self.busy
            if b.counts_as_work and week_of(b.date) == wk
        )

    def leave_requested(self, d: date) -> tuple[date, date] | None:
        return next(((a, b) for a, b in self.pending_leave if a <= d <= b), None)

    def away(self, d: date) -> str | None:
        """Why a consultant can't be booked on ``d`` (outside their agreed dates or days)."""
        if self.available_from and d < self.available_from:
            return f"Consultant: available from {_fmt(self.available_from)}"
        if self.available_to and d > self.available_to:
            return f"Consultant: available until {_fmt(self.available_to)}"
        if self.weekdays and d.weekday() not in self.weekdays:
            return (
                "Consultant: works "
                + ", ".join(WEEKDAY_SHORT[i] for i in sorted(self.weekdays))
                + " only"
            )
        return None


@dataclass
class Role:
    label: str
    task_type_id: str | None
    skill_id: (
        str | None
    )  # what people need; for "no training needed" a NO_TRAINING key everyone holds
    # Owner, 2026-11-26: a kind of work anyone can do (cage changes, cleaning, shipping...).
    no_training: bool = False
    hr_skill_id: str | None = (
        None  # the Task Type's HR Training Skill, whatever skill_id says
    )


#: skill_id of a "no training needed" kind of work: every person is given it.
NO_TRAINING = "no-training:"


def week_of(d: date) -> date:
    """The Monday of ``d``'s week (weekly hours run Monday to Sunday)."""
    return d - timedelta(days=d.weekday())


# ── Helpers ─────────────────────────────────────────────────────────────────


def _overlaps(a0: int, a1: int, b0: int, b1: int) -> bool:
    return a0 < b1 and b0 < a1


def _d(x: Any) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x))


def _fmt(d: date) -> str:
    return f"{d:%a %d %b %Y}"


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def slot_key(event_key: str, role: str, index: int) -> str:
    return f"{event_key}|{role}|{index}"


# ── Housing ─────────────────────────────────────────────────────────────────


def _housing_check(
    room: RoomInfo, start: date, end: date, turnaround: int
) -> list[str]:
    why = []
    if not room.available:
        why.append(room.status_note or "Not available")
    for a, b, what in room.occupied:
        if a <= end and b + timedelta(days=turnaround) >= start:
            why.append(
                f"Occupied by {what} {a:%d %b} - {b:%d %b %Y} (+{turnaround} days turnaround)"
            )
    for a, b, what in room.blocked:
        if a <= end and b >= start:
            why.append(f"Blocked {a:%d %b} - {b:%d %b %Y}: {what}")
    return why


def plan_housing(
    rooms: list[RoomInfo],
    housing_type: str | None,
    need: int,
    group_animals: dict[int, int],
    spares: int,
    start: date,
    end: date,
    turnaround: int,
    pinned: list[str] | None,
    split_approved: bool,
) -> dict[str, Any]:
    span_end = end + timedelta(days=turnaround)
    candidates = []
    for r in rooms:
        if not r.any_task and (
            housing_type is None or housing_type not in r.task_types
        ):
            continue
        why = _housing_check(r, start, span_end, turnaround)
        fits = r.capacity >= need
        if not why and not fits:
            why_size = f"Too small: holds {r.capacity}, needs {need}"
        else:
            why_size = None
        score = None
        if not why and fits:
            waste = (r.capacity - need) / r.capacity if r.capacity else 1
            score = round(100 - 60 * waste + (10 if r.connections else 0))
        candidates.append(
            {
                "room_id": r.id,
                "name": r.name,
                "type": r.type_name,
                "capacity": r.capacity,
                "free": not why,
                "fits": fits,
                "reasons": why + ([why_size] if why_size else []),
                "score": score,
            }
        )
    candidates.sort(key=lambda c: (c["score"] is None, -(c["score"] or 0), c["name"]))
    by_id = {r.id: r for r in rooms}
    result: dict[str, Any] = {
        "need": need,
        "start": start,
        "end": span_end,
        # The animals' last day and the turnaround after it (owner, 2026-11-24: one turnaround
        # between studies - other plans' bookings are read back up to animals_out, and the
        # turnaround is added once, in _housing_check).
        "animals_out": end,
        "turnaround": turnaround,
        "candidates": candidates,
        "rooms": [],
        "group_room": {},
        "split": False,
        "needs_approval": False,
        "pinned": bool(pinned),
        "problem": None,
    }

    def assign_groups(room_ids: list[str]) -> dict[int, str] | None:
        free = {rid: by_id[rid].capacity for rid in room_ids}
        out: dict[int, str] = {}
        for g, n in sorted(group_animals.items(), key=lambda x: -x[1]):
            rid = max(free, key=lambda k: free[k])
            if free[rid] < n:
                return None
            out[g] = rid
            free[rid] -= n
        rid = max(free, key=lambda k: free[k])
        if free[rid] < spares:
            return None
        return out

    if housing_type is None and not candidates:
        # Rooms with no Room Rules may house animals even then (2026-12-01).
        result["problem"] = (
            "“Animal housing” has no Task Type yet, so no housing room can be chosen. "
            "Fix: Facility → Configuration → Kinds of Work."
        )
        return result
    if pinned:
        bad = [c for c in candidates if c["room_id"] in pinned and not c["free"]]
        missing = [
            rid for rid in pinned if rid not in {c["room_id"] for c in candidates}
        ]
        groups = assign_groups(pinned) if not missing else None
        result.update(rooms=pinned, split=len(pinned) > 1)
        if missing or bad:
            result["problem"] = "The chosen housing room can't be used: " + "; ".join(
                [f"{c['name']}: {', '.join(c['reasons'])}" for c in bad]
                + (["not a housing room"] if missing else [])
            )
        elif groups is None:
            result["problem"] = f"The chosen housing room(s) can't hold {need} animals."
        else:
            result["group_room"] = groups
            result["needs_approval"] = len(pinned) > 1 and not split_approved
        return result
    best = next((c for c in candidates if c["free"] and c["fits"]), None)
    if best:
        result["rooms"] = [best["room_id"]]
        result["group_room"] = {g: best["room_id"] for g in group_animals}
        return result
    # No single room: propose two free rooms (whole groups per room).
    free = [c for c in candidates if c["free"]]
    pairs = []
    for i, a in enumerate(free):
        for b in free[i + 1 :]:
            if a["capacity"] + b["capacity"] >= need:
                groups = assign_groups([a["room_id"], b["room_id"]])
                if groups is not None:
                    pairs.append((a["capacity"] + b["capacity"], a, b, groups))
    if pairs:
        _, a, b, groups = min(pairs, key=lambda p: p[0])
        result.update(
            rooms=[a["room_id"], b["room_id"]],
            group_room=groups,
            split=True,
            needs_approval=not split_approved,
        )
        return result
    result["problem"] = (
        f"No free housing room (or pair of rooms) holds {need} animals from {_fmt(start)} to {_fmt(span_end)}."
    )
    return result


# ── Rooms for tasks, then people ────────────────────────────────────────────


def plan_resources(
    timeline: dict[str, Any],
    groups: list[dict[str, Any]],
    spares_per_sex: int,
    rooms: list[RoomInfo],
    people: list[PersonInfo],
    roles: dict[str, Role],
    settings: dict[str, Any],
    pins: dict[str, Any] | None = None,
    sticky: dict[str, str] | None = None,
    declined: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """``timeline``: timeline.Timeline.to_dict(). ``pins``: {"housing": [room ids],
    "split_approved": bool, "rooms": {event key: room id}, "staff": {slot key: user id}}.
    ``sticky``: {slot key: user id} from the last saved plan."""
    pins = pins or {}
    sticky = sticky or {}
    declined = declined or {}
    turnaround = int(settings.get("room_turnaround_days", 3))
    suite_default = int(settings.get("necropsy_suite_daily_limit", 40))
    events = [dict(e, date=_d(e["date"])) for e in timeline["events"]]
    kd = timeline.get("key_dates") or {}
    warnings: list[dict[str, Any]] = []

    def warn(key, severity, overridable, message, d=None, groups=()):
        warnings.append(
            {
                "key": key,
                "severity": severity,
                "overridable": overridable,
                "date": d,
                "groups": list(groups),
                "message": message,
            }
        )

    # Roles the plan needs that aren't mapped to a task type.
    needed = {s["skill"] for e in events for s in e["skills"]} | {HOUSING_ROLE}
    for label in sorted(needed):
        r = roles.get(label)
        if r is not None and r.no_training and r.task_type_id is None:
            continue  # done where the animals are housed (see Rooms for tasks)
        if r is None or r.task_type_id is None:
            warn(
                f"role-unmapped|{label}",
                "blocker",
                False,
                f"“{label}” has no Task Type yet, so no room or trained person can be chosen for it. "
                "Fix: Facility → Configuration → Kinds of Work, choose its Task Type "
                "(Facility → Configuration → Task Types). That Task Type's Training Skill "
                "(HR → Training Setup → Training Skills) decides who is trained for it.",
            )

    group_animals = {
        g["number"]: 2 * (g["main_male"] + g.get("recovery_male", 0) + g["tk_male"])
        for g in groups
    }
    if any(g.get("shared_animals") for g in groups) and group_animals:
        # Crossover: every group is the same animals - house them once.
        first = min(group_animals)
        per = max(group_animals.values())
        group_animals = {g: (per if g == first else 0) for g in group_animals}
    need = sum(group_animals.values()) + 2 * (spares_per_sex or 0)
    by_room = {r.id: r for r in rooms}
    housing = {
        "rooms": [],
        "group_room": {},
        "candidates": [],
        "problem": "No dose plan yet.",
    }
    if kd.get("animals_arrive"):
        housing = plan_housing(
            rooms,
            (roles.get(HOUSING_ROLE) or Role(HOUSING_ROLE, None, None)).task_type_id,
            need,
            group_animals,
            spares_per_sex or 0,
            _d(kd["animals_arrive"]),
            _d(kd.get("study_end") or kd["last_necropsy"]),
            turnaround,
            pins.get("housing"),
            bool(pins.get("split_approved")),
        )
        if housing["problem"]:
            warn("housing", "blocker", False, housing["problem"])
        elif housing["needs_approval"]:
            names = " + ".join(by_room[r].name for r in housing["rooms"])
            warn(
                "housing-split",
                "blocker",
                False,
                f"Housing is split across {names} (whole groups per room). The split needs approval.",
            )

    # Rooms for tasks.
    # Owner, 2026-11-26: not every euthanasia needs a necropsy suite. Euthanasia may be done in
    # one of the study's own rooms - its housing room(s), or a room its other tasks for the same
    # groups use that day (e.g. the TK bleed room) - whatever that room's type allows, and alongside
    # the study's own work there. It goes to such a room first. A necropsy may also use one at the
    # end of the study: chosen by hand, or when no suite is free. Terminal tasks are placed last so
    # the study's rooms for the day are known.
    own_busy: dict[str, list[Busy]] = {}
    own_animals: dict[tuple[str, date], int] = {}
    own_day: dict[
        date, list[tuple[str, set]]
    ] = {}  # rooms the study's other tasks use, by day
    room_of: dict[str, list[str]] = {}
    for e in sorted(events, key=lambda e: e["kind"] == "necropsy"):
        if e["tentative"]:
            continue
        if e["kind"] in HOUSED_KINDS or e["room"] == "Housing room":
            rids = (
                sorted(
                    {
                        housing["group_room"][g]
                        for g in e["groups"]
                        if g in housing["group_room"]
                    }
                )
                if e["groups"]
                else list(housing["rooms"])
            )
            room_of[e["key"]] = rids
            continue
        primary = e["skills"][0]["skill"] if e["skills"] else None
        role = roles.get(primary) if primary else None
        tt = role.task_type_id if role else None
        if tt is None:
            # A "no training needed" kind of work with no Task Type is done in the housing room(s).
            room_of[e["key"]] = (
                sorted(
                    {
                        housing["group_room"][g]
                        for g in e["groups"]
                        if g in housing["group_room"]
                    }
                )
                or list(housing["rooms"])
                if role is not None and role.no_training
                else []
            )
            continue
        housing_rooms = set(housing["rooms"])
        terminal = e["kind"] == "necropsy"
        euthanasia = terminal and e.get("procedure") == "euthanasia"
        same_day = {
            rid
            for rid, gs in own_day.get(e["date"], [])
            if not e["groups"] or not gs or gs & set(e["groups"])
        }
        study_rooms = (housing_rooms | same_day) if terminal else set()

        def room_ok(r: RoomInfo, e=e, tt=tt, study_rooms=study_rooms) -> str | None:
            own_room = r.id in study_rooms
            if not r.any_task and tt not in r.task_types and not own_room:
                return "Room type doesn't allow this task"
            if not r.available:
                return r.status_note or "Not available"
            for a, b, what in r.blocked:
                if a <= e["date"] <= b:
                    return f"Blocked: {what}"
            for b in r.busy + ([] if own_room else own_busy.get(r.id, [])):
                if b.date == e["date"] and _overlaps(
                    e["start"], e["end"], b.start, b.end
                ):
                    return f"Booked {_hhmm(b.start)}-{_hhmm(b.end)}: {b.what}"
            if own_room:
                return None  # the study's own room: no suite capacity to check
            if e["kind"] in ("necropsy", "tissue") and e["animals"]:
                cap = r.capacity or suite_default
                used = r.animals_booked.get(e["date"], 0) + own_animals.get(
                    (r.id, e["date"]), 0
                )
                if used + e["animals"] > cap:
                    return f"Full that day: {used} of {cap} animals already booked"
            return None

        pin = (pins.get("rooms") or {}).get(e["key"])
        chosen = None
        if pin:
            r = by_room.get(pin)
            why = room_ok(r) if r else "Room not found"
            if why is None:
                chosen = r
            else:
                warn(
                    f"room-pinned|{e['key']}",
                    "blocker",
                    False,
                    f"{e['title']}: the chosen room can't be used ({why}).",
                    e["date"],
                    e["groups"],
                )
        if chosen is None:
            ok = [r for r in rooms if room_ok(r) is None]
            if (
                euthanasia
            ):  # the room its other work uses that day, then housing, then a suite
                ok.sort(
                    key=lambda r: (
                        r.id not in same_day,
                        r.id not in housing_rooms,
                        not (r.connections & housing_rooms),
                        r.name,
                    )
                )
            else:  # a necropsy uses one of the study's own rooms only when no suite is free
                ok.sort(
                    key=lambda r: (
                        r.id in study_rooms,
                        # A room with no rules (any work) comes after the rooms
                        # whose rules allow this, the study's own room first.
                        r.any_task and r.id not in housing_rooms,
                        not (r.connections & housing_rooms),
                        r.name,
                    )
                )
            chosen = ok[0] if ok else None
        if chosen is None:
            room_of[e["key"]] = []
            warn(
                f"room-none|{e['key']}",
                "blocker",
                False,
                f"No {e['room'].lower()} is free for {e['title']} on {_fmt(e['date'])} "
                f"{_hhmm(e['start'])}-{_hhmm(e['end'])}.",
                e["date"],
                e["groups"],
            )
            continue
        room_of[e["key"]] = [chosen.id]
        own_busy.setdefault(chosen.id, []).append(
            Busy(e["date"], e["start"], e["end"], e["title"], "study")
        )
        if not terminal:
            own_day.setdefault(e["date"], []).append(
                (chosen.id, set(e["groups"] or ()))
            )
        if e["kind"] in ("necropsy", "tissue") and chosen.id not in study_rooms:
            own_animals[(chosen.id, e["date"])] = (
                own_animals.get((chosen.id, e["date"]), 0) + e["animals"]
            )

    # People.
    by_user = {p.user_id: p for p in people}
    assigned: dict[str, list[Busy]] = {}
    minutes_day: dict[tuple[str, date], int] = {}
    minutes_total: dict[str, int] = {}
    minutes_week: dict[tuple[str, date], int] = {}
    slots_out: dict[str, list[dict[str, Any]]] = {}

    def status_for(p: PersonInfo, skill_id: str | None, e):
        """(problem kind, reason) or (None, None) when the person can take the slot."""
        if skill_id is None:
            return "invalid", "This kind of work has no Task Type with a Training Skill"
        if p.user_id in declined.get(e["key"], ()):
            return "invalid", "Declined this task in the calendar"
        if skill_id not in p.qualified_until:
            return "invalid", p.not_qualified.get(
                skill_id, "No approved Hands-On Training for this kind of work"
            )
        for a, b in p.leave:
            if a <= e["date"] <= b:
                return "invalid", f"On approved leave {a:%d %b} - {b:%d %b}"
        away = p.away(e["date"])
        if away:
            return "invalid", away
        for b in p.busy + assigned.get(p.user_id, []):
            if b.date == e["date"] and _overlaps(e["start"], e["end"], b.start, b.end):
                return "busy", f"Busy {_hhmm(b.start)}-{_hhmm(b.end)}: {b.what}"
        work = sum(
            b.end - b.start for b in p.busy if b.date == e["date"] and b.counts_as_work
        )
        work += minutes_day.get((p.user_id, e["date"]), 0)
        if work + (e["end"] - e["start"]) > p.max_daily_minutes:
            return (
                "hours",
                f"Over the daily limit ({p.max_daily_minutes / 60:g} h) on {e['date']:%d %b}",
            )
        if p.max_weekly_minutes:
            wk = week_of(e["date"])
            week = p.week_work(e["date"]) + minutes_week.get((p.user_id, wk), 0)
            if week + (e["end"] - e["start"]) > p.max_weekly_minutes:
                return (
                    "hours",
                    f"Over the weekly limit ({p.max_weekly_minutes / 60:g} h) in the week of {wk:%d %b}",
                )
        return None, None

    def take(p: PersonInfo, e) -> None:
        assigned.setdefault(p.user_id, []).append(
            Busy(e["date"], e["start"], e["end"], e["title"], "study")
        )
        minutes_day[(p.user_id, e["date"])] = (
            minutes_day.get((p.user_id, e["date"]), 0) + e["end"] - e["start"]
        )
        minutes_total[p.user_id] = (
            minutes_total.get(p.user_id, 0) + e["end"] - e["start"]
        )
        wk = (p.user_id, week_of(e["date"]))
        minutes_week[wk] = minutes_week.get(wk, 0) + e["end"] - e["start"]

    staff_pins = pins.get("staff") or {}
    routine_gaps: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for e in events:
        if e["tentative"] or not e["skills"]:
            continue
        used: set[str] = set()
        out = []
        for s in e["skills"]:
            role = roles.get(s["skill"])
            skill_id = role.skill_id if role else None
            for i in range(s["people"]):
                key = slot_key(e["key"], s["skill"], i)
                slot = {
                    "key": key,
                    "role": s["skill"],
                    "user_id": None,
                    "name": None,
                    "status": "gap",
                    "reason": None,
                    "pinned": False,
                }
                pin = staff_pins.get(key)
                if pin:
                    p = by_user.get(pin)
                    slot.update(
                        pinned=True, user_id=pin, name=p.name if p else "Unknown person"
                    )
                    kind, why = (
                        status_for(p, skill_id, e)
                        if p
                        else ("invalid", "Not a schedulable person")
                    )
                    if pin in used:
                        kind, why = "invalid", "Already on another slot of this task"
                    if kind == "invalid":
                        slot.update(status="invalid", reason=why)
                        warn(
                            f"staff-invalid|{key}",
                            "blocker",
                            False,
                            f"{slot['name']} can't do {s['skill'].lower()} for {e['title']}: {why}.",
                            e["date"],
                            e["groups"],
                        )
                    elif kind == "busy":
                        slot.update(status="held", reason=why)
                        warn(
                            f"held|{key}",
                            "check",
                            False,
                            f"{slot['name']} is double booked for {e['title']} ({why}). They'll be left off "
                            "this task when it's published; everyone else publishes as normal.",
                            e["date"],
                            e["groups"],
                        )
                    else:
                        slot.update(
                            status="ok" if kind is None else "over_hours", reason=why
                        )
                        if kind == "hours":
                            warn(
                                f"hours|{key}",
                                "check",
                                False,
                                f"{slot['name']}: {why}.",
                                e["date"],
                                e["groups"],
                            )
                        take(p, e)
                    used.add(pin)
                    out.append(slot)
                    continue
                pool = [
                    p
                    for p in people
                    if p.user_id not in used and status_for(p, skill_id, e)[0] is None
                ]
                prev = sticky.get(key)
                pool.sort(
                    key=lambda p, sk=skill_id: (
                        p.last_resort,  # trained employees first, then consultants
                        sk
                        in p.train_only,  # competent to perform before approved to train only
                        p.leave_requested(e["date"])
                        is not None,  # leave requested that day: others first
                        p.user_id != prev,
                        minutes_total.get(p.user_id, 0),
                        p.name,
                    )
                )
                if pool:
                    p = pool[0]
                    slot.update(user_id=p.user_id, name=p.name, status="ok")
                    take(p, e)
                    used.add(p.user_id)
                elif e["kind"] == "routine":
                    # Routine gaps are counted per routine, not one warning each.
                    slot["reason"] = "Nobody qualified is free"
                    routine = re.sub(r"-\d{4}-\d{2}-\d{2}(-pm)?$", "", e["key"])
                    routine_gaps.setdefault((routine, s["skill"]), []).append(e)
                else:
                    slot["reason"] = "Nobody qualified is free"
                    warn(
                        f"gap|{key}",
                        "check",
                        False,
                        f"No qualified, free person for {s['skill'].lower()} on {e['title']} "
                        f"({_fmt(e['date'])} {_hhmm(e['start'])}). It can be published with the gap and filled later.",
                        e["date"],
                        e["groups"],
                    )
                out.append(slot)
        slots_out[e["key"]] = out

    for (routine, skill), es in sorted(routine_gaps.items()):
        days = sorted({x["date"] for x in es})
        shown = ", ".join(_fmt(d) for d in days[:3]) + (
            f" and {len(days) - 3} more day(s)" if len(days) > 3 else ""
        )
        title = es[0]["title"].split(" · ")[0].replace(" (PM)", "")
        warn(
            f"gap-routine|{routine}|{skill}",
            "check",
            False,
            f"{title}: no qualified, free person for {len(es)} slot(s) ({shown}). "
            "It can be published with the gaps and filled later.",
            days[0],
            [],
        )

    events_out = []
    for e in events:
        events_out.append(
            {
                "key": e["key"],
                "kind": e["kind"],
                "date": e["date"],
                "start": e["start"],
                "end": e["end"],
                "title": e["title"],
                "details": e.get("details", ""),
                "animals": e.get("animals", 0),
                "room_need": e["room"],
                "tentative": e["tentative"],
                "groups": e["groups"],
                "rooms": [
                    {"id": rid, "name": by_room[rid].name}
                    for rid in room_of.get(e["key"], [])
                    if rid in by_room
                ],
                "room_pinned": bool((pins.get("rooms") or {}).get(e["key"])),
                "slots": slots_out.get(e["key"], []),
            }
        )
    workload = sorted(
        (
            {
                "user_id": u,
                "name": by_user[u].name,
                "hours": round(m / 60, 1),
                "tasks": len(assigned.get(u, [])),
            }
            for u, m in minutes_total.items()
            if u in by_user
        ),
        key=lambda x: -x["hours"],
    )
    slots = [s for e in events_out for s in e["slots"]]
    counts = {
        k: sum(1 for s in slots if s["status"] == k)
        for k in ("ok", "gap", "held", "invalid", "over_hours")
    }
    housing_rooms = [
        {
            "id": rid,
            "name": by_room[rid].name,
            "capacity": by_room[rid].capacity,
            "groups": sorted(g for g, r in housing["group_room"].items() if r == rid),
        }
        for rid in housing["rooms"]
        if rid in by_room
    ]
    return {
        "housing": {**housing, "rooms": housing_rooms},
        "events": events_out,
        "warnings": warnings,
        "workload": workload,
        "slot_counts": counts,
    }


def candidates_for(
    result: dict[str, Any],
    timeline: dict[str, Any],
    event_key: str,
    role_label: str,
    people: list[PersonInfo],
    roles: dict[str, Role],
    declined: dict[str, set[str]] | None = None,
) -> list[dict[str, Any]]:
    """Everyone, with whether they could take this slot and why not."""
    e = next(
        (
            dict(x, date=_d(x["date"]))
            for x in timeline["events"]
            if x["key"] == event_key
        ),
        None,
    )
    if e is None:
        return []
    role = roles.get(role_label)
    skill_id = role.skill_id if role else None
    # Other assignments in the plan count as busy, except this task's own.
    busy_by_user: dict[str, list[Busy]] = {}
    on_task: set[str] = set()
    for ev in result["events"]:
        for s in ev["slots"]:
            if not s["user_id"] or s["status"] in ("invalid", "held"):
                continue
            if ev["key"] == event_key:
                on_task.add(s["user_id"])
                continue
            busy_by_user.setdefault(s["user_id"], []).append(
                Busy(_d(ev["date"]), ev["start"], ev["end"], ev["title"], "study")
            )
    out = []
    for p in people:
        status, why = "ok", None
        if p.user_id in (declined or {}).get(event_key, ()):
            status, why = "unavailable", "Declined this task in the calendar"
        elif skill_id is None:
            status, why = "unavailable", "Kind of work has no Training Skill"
        elif skill_id not in p.qualified_until:
            status, why = (
                "unavailable",
                p.not_qualified.get(skill_id, "No approved Hands-On Training"),
            )
        elif any(a <= e["date"] <= b for a, b in p.leave):
            status, why = "unavailable", "On approved leave"
        elif p.away(e["date"]):
            status, why = "unavailable", p.away(e["date"])
        else:
            for b in p.busy + busy_by_user.get(p.user_id, []):
                if b.date == e["date"] and _overlaps(
                    e["start"], e["end"], b.start, b.end
                ):
                    status, why = (
                        "busy",
                        f"Busy {_hhmm(b.start)}-{_hhmm(b.end)}: {b.what}",
                    )
                    break
        if status == "ok" and p.user_id in on_task:
            status, why = "on_task", "Already on this task"
        train_only = bool(skill_id and skill_id in p.train_only)
        out.append(
            {
                "user_id": p.user_id,
                "name": p.name,
                "status": status,
                "reason": why,
                "consultant": p.consultant,
                "train_only": train_only,
            }
        )
    order = {"ok": 0, "on_task": 1, "busy": 2, "unavailable": 3}
    out.sort(key=lambda x: (order[x["status"]], x["train_only"], x["name"]))
    return out


def score_plan(result: dict[str, Any]) -> tuple[int, int, int]:
    """Lower is better: (blockers, gaps, other checks). Used to rank dose plans."""
    w = result["warnings"]
    return (
        sum(1 for x in w if x["severity"] == "blocker"),
        result["slot_counts"]["gap"],
        sum(1 for x in w if x["severity"] == "check"),
    )
