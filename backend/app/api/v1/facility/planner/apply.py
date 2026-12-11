"""Study planner, phase 2: dates for an approved study model, and applying the
plan to the reservation as ordinary Facility records.

Dates (ported from Alf Botchway's Study Scheduler v2 ``schedule``):

* one first dose, or one per group; Day 1 is the first dose, there is no Day 0;
* the engine works out every task's date and time;
* necropsies must fall on working days (not a weekend or a holiday): the
  preview lists first-dose dates that work, and a plan with an off-day
  necropsy is applied only with a written reason, which is kept and noted.

Applying (docs/FACILITY_STUDY_PLANNER_DESIGN.md, section 4):

* each procedure at one time of day becomes one schedule detail on the
  "custom" pattern with its dates, its Task Type (via the kind of work) and its
  room; each engine task becomes one Facility task with its own start, end and
  calendar event;
* work with no kind of work (the study report, a shipment) is shown in the
  plan but is not staff work, so it is not written;
* applying again updates the same records: occurrences are matched on the
  engine's task id, moved, added or removed; completed ones are never touched;
  hand-made schedule details are never touched;
* calendar events are written directly (as Facility's import does): one
  transaction, no invitations, and the coordinator applying the plan is not put
  on every task. People are planned in phase 3.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.validators import company_zone, field_error

from ..models import (
    FacilityChildTask,
    FacilityReservation,
    FacilityScheduleDetail,
    FacilityTask,
    Room,
    SchedulePattern,
)
from . import events as events_mod
from . import staffing
from .config import holidays_for, planner_settings, work_kind_map
from .design import (
    ANALYSIS_APPROVED,
    _analysis_or_404,
    _assert_plannable,
    _note,
    _reservation,
    _user_name,
    library_for,
)
from .engine import expand, serialize
from .engine import waves as engine_waves
from .models import PLAN_APPLIED, FacilityStudyPlan

SAFE_SEARCH_DAYS = 120
SAFE_SHOWN = 8
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
REASON_MAX = 500
MAX_TASK_MINUTES = 24 * 60
EVENT_MODEL = "facility_schedule_detail"
# Settings a plan may set; the engine's own defaults apply otherwise.
_TIME_SETTINGS = ("dose_time", "am", "pm")


# ── Inputs ──────────────────────────────────────────────────────────────────


def _parse_time(field: str, raw: Any) -> time:
    try:
        hh, mm = str(raw).split(":")[:2]
        return time(int(hh), int(mm))
    except (TypeError, ValueError) as exc:
        raise field_error(field, "Give a time as HH:MM.") from exc


def engine_settings(
    raw: dict[str, Any] | None,
) -> tuple[expand.Settings, dict[str, Any]]:
    """The engine's settings for a plan, and the cleaned values to keep."""
    s = expand.Settings()
    kept: dict[str, Any] = {}
    for k in _TIME_SETTINGS:
        v = (raw or {}).get(k)
        if v in (None, ""):
            continue
        t = _parse_time(k, v)
        setattr(s, k, t)
        kept[k] = t.strftime("%H:%M")
    acc = (raw or {}).get("acclimation_days")
    if acc not in (None, ""):
        try:
            acc = int(acc)
        except (TypeError, ValueError) as exc:
            raise field_error(
                "acclimation_days", "Acclimation days must be a whole number."
            ) from exc
        if not 0 <= acc <= 90:
            raise field_error(
                "acclimation_days", "Acclimation days must be between 0 and 90."
            )
        s.acclimation_days = acc
        kept["acclimation_days"] = acc
    moves = _moves((raw or {}).get("moves"))
    if moves:
        s.moves = moves
        kept["moves"] = moves
    return s, kept


MAX_MOVES = 2000


def _moves(raw: Any) -> dict[str, dict[str, int]]:
    """Tasks moved by hand: {engine task id: {"days": n, "minutes": n}}, up to a
    year and a day either way. The task keeps its id, so applying again moves
    the same Facility task (Alf's Study Scheduler ``moves``)."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise field_error("moves", "Moves: expected task ids with days and minutes.")
    out: dict[str, dict[str, int]] = {}
    for uid, mv in list(raw.items())[:MAX_MOVES]:
        try:
            days = int((mv or {}).get("days") or 0)
            minutes = int((mv or {}).get("minutes") or 0)
        except (TypeError, ValueError, AttributeError) as exc:
            raise field_error(
                "moves", "A move's days and minutes must be whole numbers."
            ) from exc
        if abs(days) > 366 or abs(minutes) > 24 * 60:
            raise field_error(
                "moves", "A task can be moved by up to 366 days and 24 hours."
            )
        if days or minutes:
            out[str(uid)[:300]] = {"days": days, "minutes": minutes}
    return out


MAX_WAVES = 200


def _waves(raw: Any) -> list[engine_waves.Wave]:
    if not isinstance(raw, list) or not raw or len(raw) > MAX_WAVES:
        raise field_error("waves", f"Give between 1 and {MAX_WAVES} waves.")
    try:
        return [engine_waves.Wave.from_dict(w) for w in raw]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise field_error(
            "waves", "Each wave needs a name, a first dose date and its animals."
        ) from exc


def _spread(m, raw: Any, default_short_stay: bool = True) -> set[str]:
    """Animal sets spread across the waves instead of getting waves of their
    own. Unset: none when suggesting waves; for the summary of given waves, the
    short-stay TK/satellite sets (Alf's defaults for each)."""
    keys = {c.key for c in m.cohorts}
    if raw is None:
        if not default_short_stay:
            return set()
        return {c.key for c in m.cohorts if c.kind in ("tk", "satellite")}
    return {str(x) for x in raw} & keys


def _first_dose(raw: Any, groups: list[int]) -> tuple[date | dict[int, date], Any]:
    """One date, or one per group of the model. Returns the engine's value and
    the JSON to keep."""
    try:
        if isinstance(raw, dict):
            per = {int(k): date.fromisoformat(str(v)) for k, v in raw.items() if v}
            missing = [g for g in groups if g not in per]
            unknown = [g for g in per if g not in groups]
            if unknown:
                raise field_error("first_dose", f"The study has no group {unknown[0]}.")
            if missing:
                raise field_error(
                    "first_dose",
                    f"Give the first dose of every group (group {missing[0]} has none).",
                )
            return per, {str(g): d.isoformat() for g, d in sorted(per.items())}
        if raw in (None, ""):
            raise field_error("first_dose", "First dose is required.")
        d = date.fromisoformat(str(raw))
        return d, d.isoformat()
    except (TypeError, ValueError) as exc:
        raise field_error("first_dose", "Give the first dose as a date.") from exc


def _reason(raw: Any) -> str | None:
    reason = str(raw or "").strip()
    if len(reason) > REASON_MAX:
        raise field_error(
            "necropsy_reason", f"Reason must be {REASON_MAX} characters or fewer."
        )
    return reason or None


# ── Necropsies on working days ──────────────────────────────────────────────


def _off_reason(d: date, holidays: dict[date, str]) -> str | None:
    if d in holidays:
        return f"holiday ({holidays[d]})"
    return "weekend" if d.weekday() >= 5 else None


def necropsy_offdays(
    tasks: list[dict[str, Any]], holidays: dict[date, str]
) -> list[dict[str, Any]]:
    by_day: dict[str, list[str]] = {}
    for t in tasks:
        if t.get("kind") == "terminal":
            by_day.setdefault(t["date"], []).append(t["name"])
    out = []
    for d, names in sorted(by_day.items()):
        why = _off_reason(date.fromisoformat(d), holidays)
        if why:
            out.append({"date": d, "why": why, "tasks": sorted(set(names))})
    return out


def on_site(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tasks done in the facility: milestones (a draft report's due date,
    a sample shipment) don't need the animals or a room booked."""
    return [t for t in tasks if t.get("kind") != "milestone"]


def _fmt(d: date) -> str:
    return f"{d:%d %b %Y}"


def safe_first_doses(
    tasks: list[dict[str, Any]],
    first_dose: date,
    holidays: dict[date, str],
    window: tuple[date, date] | None = None,
) -> dict[str, Any]:
    """First-dose dates that put every necropsy on a working day, and the
    weekdays that do so when no holiday is in the way. With ``window`` (the
    reservation's check-in and check-out), only dates whose whole plan fits it
    are offered, from the date asked for when it fits, else from the earliest
    that can; ``fits`` says
    whether any did (when none can, the working-day dates are offered as they
    are, beside the "outside the reservation" blocker)."""
    shifts = sorted(
        {
            (date.fromisoformat(t["date"]) - first_dose).days
            for t in tasks
            if t.get("kind") == "terminal"
        }
    )
    if not shifts:
        return {"dates": [], "weekdays": list(WEEKDAYS), "necropsy_days": 0}
    weekdays = [WEEKDAYS[w] for w in range(7) if all((w + s) % 7 < 5 for s in shifts)]

    def search(start: date, last_ok: date | None) -> list[str]:
        out: list[str] = []
        for i in range(SAFE_SEARCH_DAYS):
            c = start + timedelta(days=i)
            if last_ok is not None and c > last_ok:
                break
            if all(
                _off_reason(c + timedelta(days=s), holidays) is None for s in shifts
            ):
                out.append(c.isoformat())
                if len(out) >= SAFE_SHOWN:
                    break
        return out

    fits = None
    dates: list[str] = []
    if window is not None:
        # How far the plan reaches before and after its first dose.
        days = [
            (date.fromisoformat(t["date"]) - first_dose).days for t in on_site(tasks)
        ]
        before, after = min(days), max(days)
        earliest = window[0] - timedelta(days=before)
        latest = window[1] - timedelta(days=after)
        # From the date asked for when it fits, else from the earliest that can.
        start = first_dose if earliest <= first_dose <= latest else earliest
        dates = search(start, latest) if earliest <= latest else []
        fits = bool(dates)
    extend_to = None
    if not dates and window is not None:
        # None fits: dates whose animals arrive on or after check-in, and the
        # check-out the first of them needs.
        dates = search(
            max(earliest, first_dose) if first_dose <= latest else earliest, None
        )
        if dates:
            extend_to = (
                date.fromisoformat(dates[0]) + timedelta(days=after)
            ).isoformat()
    if not dates:
        dates = search(first_dose, None)
    return {
        "dates": dates,
        "weekdays": weekdays,
        "necropsy_days": len(shifts),
        "fits_reservation": fits,
        "extend_to": extend_to,
    }


# ── Working out the plan ────────────────────────────────────────────────────


def _hash(text_: str) -> str:
    return hashlib.sha1(text_.encode("utf-8")).hexdigest()[:12]


def task_key(uid: str) -> str:
    """The engine's task id, kept to fit plan_key (200)."""
    return uid if len(uid) <= 200 else f"{uid[:187]}:{_hash(uid)}"


def _start_of(t: dict[str, Any], s: expand.Settings) -> time:
    if t.get("start"):
        return datetime.fromisoformat(t["start"]).time()
    return s.dose_time


def _line_key(e: dict[str, Any], at: time) -> str:
    """One schedule line per procedure (and detail) at one time of day."""
    ident = f"{e['line']}|{at.strftime('%H:%M')}"
    return f"{(e.get('procedure') or 'task')[:60]}:{at.strftime('%H%M')}:{_hash(ident)}"


def _minutes(t: dict[str, Any]) -> int:
    raw = max(float(t.get("minutes") or 0), float(t.get("span_min") or 0))
    return max(1, min(MAX_TASK_MINUTES, math.ceil(raw)))


def _task_type_names(db: Session, ids: set[UUID]) -> dict[UUID, str]:
    from ..services import _task_type_names_by_id

    return _task_type_names_by_id(db, ids)


def work_out(
    db: Session,
    *,
    company_id: UUID,
    reservation_id: UUID,
    body: dict[str, Any],
) -> dict[str, Any]:
    """The dated plan for the current study model, and everything that stands
    in the way of applying it. Nothing is saved."""
    reservation = _reservation(db, reservation_id, company_id)
    a = _analysis_or_404(db, reservation)
    m = serialize.model_from_dict(a.model)
    lib = library_for(db, company_id)
    company = planner_settings(db, company_id)
    raw = dict(body.get("settings") or {})
    for k in ("dose_time", "am", "pm"):
        raw.setdefault(
            k, company.get(k)
        )  # the company's usual times, unless the plan sets its own
    settings, kept = engine_settings(raw)
    holidays = holidays_for(db, company_id)
    wave_summary = None
    if body.get("waves"):
        # Dosing in waves: each wave has its own Day 1 (and delivery, necropsy).
        waves = _waves(body["waves"])
        try:
            engine_tasks = engine_waves.schedule_waves(m, waves, settings, lib)
        except engine_waves.WaveError as exc:
            raise field_error("waves", str(exc)) from exc
        first: date | dict[int, date] = min(w.first_dose for w in waves)
        first_json: Any = first.isoformat()
        kept["waves"] = [w.to_dict() for w in waves]
        spread = _spread(m, body.get("waves_spread"))
        kept["waves_spread"] = sorted(spread)
        wave_summary = engine_waves.summary(
            m,
            waves,
            engine_tasks,
            spread=spread,
            settings=settings,
            library=lib,
            holidays=set(holidays),
        )
        wave_summary.pop("by_day", None)
    else:
        first, first_json = _first_dose(
            body.get("first_dose"), [g.number for g in m.groups]
        )
        engine_tasks = expand.schedule(m, first, settings, lib)
    tasks = [t.to_dict() for t in engine_tasks]
    for t in tasks:
        t["key_id"] = task_key(t["uid"])

    off = necropsy_offdays(tasks, holidays)
    necropsy: dict[str, Any] = {"offdays": off}
    if isinstance(first, date) and wave_summary is None:
        necropsy["safe"] = safe_first_doses(
            tasks,
            first,
            holidays,
            None
            if reservation.dates_from_plan
            else (reservation.checkin_date, reservation.checkout_date),
        )

    kinds = work_kind_map(db, company_id)
    blockers: list[dict[str, Any]] = []
    warnings: list[str] = []
    not_staff = [t for t in tasks if not events_mod.staffed(t)]

    # Rooms and people (phase 3): the engine's tasks as pieces of work, planned
    # by Alf's rules from current Facility, HR and Calendar data.
    latest = latest_applied(db, reservation.id)
    sticky = ((latest.staffing or {}).get("slots") if latest else None) or {}
    ctx = staffing.Context(
        db, reservation, a.model, tasks, kept.get("waves"), lib, sticky
    )
    pins = staffing.clean_pins(
        body.get("pins")
        if body.get("pins") is not None
        else staffing.load_pins(db, reservation.id)
    )
    staff_result = (
        ctx.plan(pins)
        if ctx.events
        else {
            "events": [],
            "warnings": [],
            "workload": [],
            "slot_counts": {},
            "housing": {},
            "counts": {},
        }
    )
    events = ctx.events

    unmapped = sorted(
        {
            e["skill"]
            for e in events
            if not (kinds.get(e["skill"].strip().lower()) or {}).get("task_type_id")
        }
    )
    if unmapped:
        blockers.append(
            {
                "code": "unmapped_kinds",
                "message": "Choose the Task Type for each kind of work: "
                + ", ".join(unmapped)
                + ".",
                "kinds": unmapped,
            }
        )
    site = on_site(tasks)
    if site:
        # The same days the suggested first doses are worked out from.
        first_day = min(date.fromisoformat(t["date"]) for t in site)
        last_day = max(date.fromisoformat(t["date"]) for t in site)
        span = (last_day - first_day).days + 1
        cin, cout = reservation.checkin_date, reservation.checkout_date
        # A reservation made by New Planning takes the plan's dates when applied.
        if not reservation.dates_from_plan and (first_day < cin or last_day > cout):
            room = (cout - cin).days + 1
            fit: dict[str, Any] = {
                "arrive": first_day.isoformat(),
                "last": last_day.isoformat(),
                "span_days": span,
                "checkin": cin.isoformat(),
                "checkout": cout.isoformat(),
                "reservation_days": room,
            }
            if span > room:
                fit["extend_to"] = (cin + timedelta(days=span - 1)).isoformat()
                fix = (
                    f"The plan needs {span} days from the animals' arrival to its last "
                    f"task; the reservation is {room}. Extend the check-out to at least "
                    f"{_fmt(cin + timedelta(days=span - 1))} (and the room lines with "
                    "it), then choose the first dose again."
                )
            elif isinstance(first, date):
                lo = first + timedelta(days=(cin - first_day).days)
                hi = first + timedelta(days=(cout - last_day).days)
                fit["first_from"], fit["first_until"] = lo.isoformat(), hi.isoformat()
                fix = (
                    f"Choose a first dose on {_fmt(lo)}."
                    if lo == hi
                    else f"Choose a first dose from {_fmt(lo)} to {_fmt(hi)}."
                )
            else:
                fix = "Move the waves, or change the reservation's dates."
            blockers.append(
                {
                    "code": "outside_reservation",
                    "message": (
                        f"The plan runs from {_fmt(first_day)} (animals arrive) to "
                        f"{_fmt(last_day)}, but the reservation is from {_fmt(cin)} "
                        f"to {_fmt(cout)}. {fix}"
                    ),
                    "needed": {
                        "from": first_day.isoformat(),
                        "to": last_day.isoformat(),
                    },
                    "fit": fit,
                }
            )
    for w in staff_result["warnings"]:
        # Unmapped kinds of work are reported once, above.
        if w["severity"] == "blocker" and not w["key"].startswith("role-unmapped|"):
            blockers.append(
                {"code": "staffing", "message": w["message"], "key": w["key"]}
            )
    animals = m.animals("M") + m.animals("F")
    if animals > reservation.no_of_test_systems:
        warnings.append(
            f"The design has {animals} animals; the reservation books {reservation.no_of_test_systems}."
        )

    # Each piece of work gets its room and people from the staffing result; one
    # schedule line per procedure at one time of day.
    planned = {e["key"]: e for e in staff_result["events"]}
    housing = staffing_housing(ctx)
    room_ids: set[UUID] = set()
    lines: dict[str, dict[str, Any]] = {}
    for e in events:
        kind = kinds.get(e["skill"].strip().lower()) or {}
        p = planned.get(e["key"]) or {}
        chosen = [UUID(r["id"]) for r in p.get("rooms") or []]
        room_id = (
            (chosen[0] if chosen else None) or kind.get("default_room_id") or housing
        )
        at = time(e["start"] // 60, e["start"] % 60)
        key = _line_key(e, at)
        line = lines.setdefault(
            key,
            {
                "key": key,
                "name": e["name"],
                "detail": e["detail"],
                "kind": e["kind"],
                "skill": e["skill"],
                "task_type_id": kind.get("task_type_id"),
                "room_id": room_id,
                "time": at.strftime("%H:%M"),
                "dates": [],
                "animals": 0,
                "minutes": 0,
                "events": [],
            },
        )
        line["dates"].append(e["date"])
        line["animals"] = max(line["animals"], int(e.get("animals") or 0))
        line["minutes"] = max(line["minutes"], max(1, e["end"] - e["start"]))
        line["events"].append(e)
        e["line_key"] = key
        e["room_id"] = room_id
        e["people"] = [
            s["user_id"]
            for s in p.get("slots") or []
            if s.get("user_id") and s["status"] in ("ok", "over_hours")
        ]
        if room_id:
            room_ids.add(room_id)
    rooms = (
        {
            r.id: r.name
            for r in db.query(Room.id, Room.name).filter(Room.id.in_(room_ids)).all()
        }
        if room_ids
        else {}
    )
    tt_names = _task_type_names(
        db, {ln["task_type_id"] for ln in lines.values() if ln["task_type_id"]}
    )
    lines_out = []
    for ln in sorted(
        lines.values(), key=lambda x: (min(x["dates"]), x["time"], x["name"])
    ):
        dates = sorted(set(ln["dates"]))
        lines_out.append(
            {
                "key": ln["key"],
                "name": ln["name"],
                "detail": ln["detail"],
                "kind": ln["kind"],
                "skill": ln["skill"],
                "task_type_id": ln["task_type_id"],
                "task_type_name": tt_names.get(ln["task_type_id"])
                if ln["task_type_id"]
                else None,
                "room_id": ln["room_id"],
                "room_name": rooms.get(ln["room_id"]) if ln["room_id"] else None,
                "time": ln["time"],
                "first_date": dates[0],
                "last_date": dates[-1],
                "days": len(dates),
                "occurrences": len(ln["events"]),
                "animals": ln["animals"],
                "minutes": ln["minutes"],
            }
        )

    days: dict[str, dict[str, Any]] = {}
    for t in tasks:
        d = days.setdefault(
            t["date"], {"date": t["date"], "day": t["day"], "tasks": 0, "minutes": 0}
        )
        d["tasks"] += 1
        d["minutes"] += _minutes(t)

    return {
        "reservation": reservation,
        "analysis": a,
        "model_status": a.status,
        "analysis_version": a.version,
        "first_dose": first_json,
        "settings": kept,
        "settings_used": {
            "dose_time": settings.dose_time.strftime("%H:%M"),
            "am": settings.am.strftime("%H:%M"),
            "pm": settings.pm.strftime("%H:%M"),
            "acclimation_days": settings.acclimation_days,
        },
        "tasks": tasks,
        "events": events,
        "not_staff": [
            {"date": t["date"], "name": t["name"], "kind": t["kind"]} for t in not_staff
        ],
        "lines": lines_out,
        "line_rows": lines,
        "days": sorted(days.values(), key=lambda d: d["date"]),
        "necropsy": necropsy,
        "span": (
            {
                "arrive": min(t["date"] for t in on_site(tasks)),
                "last": max(t["date"] for t in on_site(tasks)),
            }
            if on_site(tasks)
            else None
        ),
        "waves": wave_summary,
        "staffing": staff_result,
        "pins": pins,
        "ctx": ctx,
        "blockers": blockers,
        "warnings": warnings,
    }


def staffing_housing(ctx) -> UUID | None:
    """The reservation's first booked housing room: where work goes when the
    rules chose no room for it (a kind of work with no Task Type)."""
    return UUID(ctx.booked_housing[0]) if ctx.booked_housing else None


def _public(w: dict[str, Any]) -> dict[str, Any]:
    tasks = [
        {
            k: t.get(k)
            for k in (
                "date",
                "day",
                "time",
                "kind",
                "name",
                "detail",
                "skill",
                "animals",
                "groups",
                "cohorts",
                "room",
                "key_id",
                "uid",
                "moved",
                "wave",
            )
        }
        | {"minutes": _minutes(t)}
        for t in w["tasks"]
    ]
    st = w["staffing"]
    return {
        "analysis_version": w["analysis_version"],
        "model_status": w["model_status"],
        "first_dose": w["first_dose"],
        "settings": w["settings"],
        "settings_used": w["settings_used"],
        "lines": w["lines"],
        "days": w["days"],
        "tasks": tasks,
        "not_staff": w["not_staff"],
        "necropsy": w["necropsy"],
        "span": w["span"],
        "waves": w["waves"],
        "staffing": {
            "events": st.get("events", []),
            "housing": st.get("housing", {}),
            "warnings": [
                x for x in st.get("warnings", []) if x["severity"] != "blocker"
            ],
            "workload": st.get("workload", []),
            "slot_counts": st.get("slot_counts", {}),
            "score": st.get("score"),
            "species": w["ctx"].species_name,
        },
        "pins": w["pins"],
        "blockers": w["blockers"],
        "warnings": w["warnings"],
        "can_apply": w["model_status"] == ANALYSIS_APPROVED and not w["blockers"],
    }


def preview(
    db: Session, *, company_id: UUID, reservation_id: UUID, body: dict[str, Any]
) -> dict[str, Any]:
    return _public(
        work_out(db, company_id=company_id, reservation_id=reservation_id, body=body)
    )


def candidates(
    db: Session, *, company_id: UUID, reservation_id: UUID, body: dict[str, Any]
) -> list[dict[str, Any]]:
    """Everyone, with whether they could take a slot of one task and why not."""
    w = work_out(db, company_id=company_id, reservation_id=reservation_id, body=body)
    event_key, role = str(body.get("event_key") or ""), str(body.get("role") or "")
    if not any(e["key"] == event_key for e in w["events"]):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="This task isn't in the plan."
        )
    return w["ctx"].candidates(w["pins"], event_key, role)


def suggest_waves(
    db: Session, *, company_id: UUID, reservation_id: UUID, body: dict[str, Any]
) -> dict[str, Any]:
    """Waves for a wave size and limits (Alf's ``suggest``): each animal set is
    cut into waves of about that size, each placed on the earliest weekday where
    its dose day and every necropsy fall on working days. Saves nothing."""
    reservation = _reservation(db, reservation_id, company_id)
    a = _analysis_or_404(db, reservation)
    m = serialize.model_from_dict(a.model)
    lib = library_for(db, company_id)
    settings, _ = engine_settings(body.get("settings"))
    spread = _spread(m, body.get("spread"), default_short_stay=False)
    holidays = set(holidays_for(db, company_id))
    try:
        waves = engine_waves.suggest(
            m,
            per_wave=int(body["per_wave"]),
            start=date.fromisoformat(str(body["start"])),
            max_on_site=body.get("max_on_site"),
            spread=spread,
            suite_per_day=body.get("suite_per_day"),
            holidays=holidays,
            settings=settings,
            library=lib,
        )
        tasks = engine_waves.schedule_waves(m, waves, settings, lib)
    except engine_waves.WaveError as exc:
        raise field_error("per_wave", str(exc)) from exc
    s = engine_waves.summary(
        m,
        waves,
        tasks,
        spread=spread,
        settings=settings,
        library=lib,
        holidays=holidays,
    )
    s.pop("by_day", None)
    return {"waves": [w.to_dict() for w in waves], "summary": s}


# ── Applying ────────────────────────────────────────────────────────────────


# ── Applying ────────────────────────────────────────────────────────────────


def _local_to_utc(day: str, at: time, zone) -> datetime:
    return datetime.combine(date.fromisoformat(day), at, tzinfo=zone).astimezone(UTC)


def _title(e: dict[str, Any], reservation: FacilityReservation) -> str:
    detail = (e.get("detail") or "").strip()
    head = f"{e['name']} ({detail})" if detail else e["name"]
    return f"{head} — {reservation.reservation_no}"[:255]


def _description(e: dict[str, Any], version: int) -> str:
    return " · ".join(
        x for x in [e.get("details") or "", f"Study plan version {version}"] if x
    )[:4000]


def _sync_attendees(db: Session, event, users: list[str], owner_id: UUID) -> int:
    """Put exactly ``users`` on the event (apart from the organizer). People
    who declined keep their declined row; anyone else no longer planned is
    taken off. Returns how many people were added."""
    from api.v1.calendar.models import AttendeeStatus, CalendarAttendee

    want = {UUID(u) for u in users}
    rows = (
        db.query(CalendarAttendee).filter(CalendarAttendee.event_id == event.id).all()
    )
    have = {r.user_id: r for r in rows if not r.is_organizer}
    added = 0
    for uid, row in have.items():
        if uid not in want and row.status != AttendeeStatus.declined:
            db.delete(row)
    for uid in want - set(have):
        db.add(
            CalendarAttendee(
                company_id=event.company_id,
                event_id=event.id,
                user_id=uid,
                status=AttendeeStatus.needs_action,
                is_organizer=False,
            )
        )
        added += 1
    return added


def apply_plan(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    body: dict[str, Any],
) -> dict[str, Any]:
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    w = work_out(db, company_id=company_id, reservation_id=reservation_id, body=body)
    reservation: FacilityReservation = w["reservation"]
    a = w["analysis"]
    _assert_plannable(reservation)
    expected = body.get("analysis_version")
    if expected is not None and int(expected) != a.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"The study model changed meanwhile (now version {a.version}). "
                "Preview the plan again before applying it."
            ),
        )
    if a.status != ANALYSIS_APPROVED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Approve the study model before applying a plan from it.",
        )
    if w["blockers"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=w["blockers"][0]["message"]
        )
    reason = _reason(body.get("necropsy_reason"))
    off = w["necropsy"]["offdays"]
    if off and not reason:
        when = "; ".join(f"{o['date']} ({o['why']})" for o in off[:4])
        hint = (w["necropsy"].get("safe") or {}).get("dates") or []
        raise field_error(
            "necropsy_reason",
            "Necropsies must fall on working days. This plan has necropsy on "
            + when
            + (f" and {len(off) - 4} more day(s)" if len(off) > 4 else "")
            + ". Choose another first dose"
            + (f" (the next that works: {hint[0]})" if hint else "")
            + ", or give a reason for the exception.",
        )

    zone = company_zone(db, company_id)
    st = w["staffing"]
    if reservation.dates_from_plan:
        # New Planning: the reservation's dates, rooms and numbers come from the plan.
        from .start import follow_plan

        site = on_site(w["tasks"])
        changed = follow_plan(
            db,
            reservation,
            model=a.model,
            arrive=min(date.fromisoformat(t["date"]) for t in site),
            last=max(date.fromisoformat(t["date"]) for t in site),
            housing_rooms=[
                r["id"] for r in (st.get("housing") or {}).get("rooms") or []
            ],
            species_id=w["ctx"].species_id,
            user_id=user_id,
        )
        if changed:
            _note(
                db,
                reservation,
                user_id,
                "**Reservation set from the plan**: " + ", ".join(changed) + ".",
            )
    slots = {
        s["key"]: s["user_id"]
        for e in st.get("events", [])
        for s in e.get("slots", [])
        if s.get("user_id") and s["status"] in ("ok", "over_hours")
    }
    plan = FacilityStudyPlan(
        company_id=company_id,
        reservation_id=reservation.id,
        analysis_id=a.id,
        analysis_version=a.version,
        first_dose=w["first_dose"],
        settings=w["settings"],
        tasks=_public(w)["tasks"],
        necropsy_exception={"reason": reason, "dates": [o["date"] for o in off]}
        if off
        else None,
        status=PLAN_APPLIED,
        created_by_id=user_id,
        staffing={
            "slots": slots,
            "rooms": {
                e["key"]: [r["id"] for r in e.get("rooms") or []]
                for e in st.get("events", [])
            },
            "slot_counts": st.get("slot_counts", {}),
        },
    )
    db.add(plan)
    _save_pins(db, reservation, user_id, w["pins"])
    safe_flush(db)

    existing_details = {
        d.plan_key: d
        for d in db.query(FacilityScheduleDetail)
        .filter(
            FacilityScheduleDetail.reservation_id == reservation.id,
            FacilityScheduleDetail.plan_key.isnot(None),
        )
        .all()
    }
    existing_tasks = dict(w["ctx"].own_tasks)
    event_rows = (
        {
            e.id: e
            for e in db.query(CalendarEvent)
            .filter(
                CalendarEvent.id.in_(
                    [
                        t.calendar_event_id
                        for t in existing_tasks.values()
                        if t.calendar_event_id
                    ]
                )
            )
            .all()
        }
        if existing_tasks
        else {}
    )
    room_names = {
        r.id: r.name
        for r in db.query(Room.id, Room.name)
        .filter(Room.id.in_({e["room_id"] for e in w["events"] if e.get("room_id")}))
        .all()
    }
    counts = defaultdict(int)

    details: dict[str, FacilityScheduleDetail] = {}
    for key, ln in w["line_rows"].items():
        dates = sorted({date.fromisoformat(d) for d in ln["dates"]})
        values = {
            "task_type_id": ln["task_type_id"],
            "no_of_test_systems": max(
                1, min(ln["animals"] or 1, reservation.no_of_test_systems or 1)
            ),
            "schedule_pattern": SchedulePattern.custom,
            "selected_dates": [d.isoformat() for d in dates],
            "start_date": None,
            "start_time": time.fromisoformat(ln["time"]),
            "room_id": ln["room_id"],
            "duration_minutes": ln["minutes"],
            "plan_id": plan.id,
        }
        d = existing_details.pop(key, None)
        if d is None:
            d = FacilityScheduleDetail(
                company_id=company_id,
                reservation_id=reservation.id,
                plan_key=key,
                **values,
            )
            db.add(d)
            counts["schedules_created"] += 1
        else:
            for k, v in values.items():
                setattr(d, k, v)
            counts["schedules_updated"] += 1
        details[key] = d
    safe_flush(db)

    first_event: dict[str, UUID] = {}
    seen: set[str] = set()
    for e in sorted(w["events"], key=lambda x: (x["date"], x["start"])):
        key = e["key"]
        seen.add(key)
        d = details[e["line_key"]]
        ln = w["line_rows"][e["line_key"]]
        start = _local_to_utc(e["date"], time(e["start"] // 60, e["start"] % 60), zone)
        end = _local_to_utc(e["date"], time(e["end"] // 60, e["end"] % 60), zone)
        title = _title(e, reservation)
        location = room_names.get(e["room_id"])
        task = existing_tasks.get(key)
        if task is not None and task.is_completed:
            counts["kept_completed"] += 1
            if task.calendar_event_id:
                first_event.setdefault(e["line_key"], task.calendar_event_id)
            continue
        if task is None:
            event = CalendarEvent(
                company_id=company_id,
                owner_id=user_id,
                title=title,
                description=_description(e, a.version),
                location=location,
                start_at=start,
                end_at=end,
                timezone=zone.key,
                allow_overtime=True,
                res_model=EVENT_MODEL,
                res_id=d.id,
            )
            db.add(event)
            safe_flush(db)
            counts["people_added"] += _sync_attendees(db, event, e["people"], user_id)
            db.add(
                FacilityTask(
                    company_id=company_id,
                    reservation_id=reservation.id,
                    task_type_id=ln["task_type_id"],
                    room_id=e["room_id"],
                    schedule_detail_id=d.id,
                    scheduled_start=start,
                    scheduled_end=end,
                    calendar_event_id=event.id,
                    plan_id=plan.id,
                    plan_key=key,
                    plan_kind=e["kind"],
                )
            )
            counts["tasks_created"] += 1
            first_event.setdefault(e["line_key"], event.id)
            continue
        moved = (
            task.scheduled_start != start
            or task.scheduled_end != end
            or task.room_id != e["room_id"]
        )
        task.task_type_id = ln["task_type_id"]
        task.plan_kind = e["kind"]
        task.room_id = e["room_id"]
        task.schedule_detail_id = d.id
        task.scheduled_start, task.scheduled_end = start, end
        task.plan_id = plan.id
        event = (
            event_rows.get(task.calendar_event_id) if task.calendar_event_id else None
        )
        if event is not None:
            event.title, event.location = title, location
            event.description = _description(e, a.version)
            event.start_at, event.end_at = start, end
            event.res_id = d.id
            event.is_cancelled = False
            counts["people_added"] += _sync_attendees(db, event, e["people"], user_id)
            first_event.setdefault(e["line_key"], event.id)
        counts["tasks_moved" if moved else "tasks_unchanged"] += 1

    for key, task in existing_tasks.items():
        if key in seen:
            continue
        if task.is_completed:
            counts["kept_completed"] += 1
            continue
        event = (
            event_rows.get(task.calendar_event_id) if task.calendar_event_id else None
        )
        if event is not None:
            has_people = (
                db.query(CalendarAttendee.id)
                .filter(
                    CalendarAttendee.event_id == event.id,
                    CalendarAttendee.is_organizer.is_(False),
                )
                .first()
                is not None
            )
            if has_people:
                event.is_cancelled = True  # the people on it see it cancelled
            else:
                db.query(CalendarAttendee).filter(
                    CalendarAttendee.event_id == event.id
                ).delete()
                db.delete(event)
        db.delete(task)
        counts["tasks_removed"] += 1
    safe_flush(db)

    for key, d in details.items():
        d.calendar_event_id = first_event.get(key)

    for d in existing_details.values():
        busy = (
            db.query(FacilityTask.id)
            .filter(FacilityTask.schedule_detail_id == d.id)
            .first()
            is not None
            or db.query(FacilityChildTask.id)
            .filter(FacilityChildTask.schedule_detail_id == d.id)
            .first()
            is not None
        )
        if busy:
            d.plan_id = plan.id
            counts["schedules_kept"] += 1
        else:
            db.delete(d)
            counts["schedules_removed"] += 1

    sc = st.get("slot_counts", {})
    counts["slots_filled"] = int(sc.get("ok", 0)) + int(sc.get("over_hours", 0))
    counts["slot_gaps"] = int(sc.get("gap", 0))
    plan.result = dict(counts)
    plan.applied_at = datetime.now(UTC)
    first_text = (
        w["first_dose"]
        if isinstance(w["first_dose"], str)
        else ", ".join(f"group {g}: {v}" for g, v in w["first_dose"].items())
    )
    parts = [
        f"{counts['tasks_created']} added",
        f"{counts['tasks_moved']} moved",
        f"{counts['tasks_removed']} removed",
    ]
    if counts["kept_completed"]:
        parts.append(f"{counts['kept_completed']} already done kept")
    staffed_text = f" People: {counts['slots_filled']} slot(s) filled" + (
        f", {counts['slot_gaps']} still open." if counts["slot_gaps"] else "."
    )
    _note(
        db,
        reservation,
        user_id,
        f"**Study plan applied** from study model version {a.version}. First dose {first_text}. "
        f"{len(details)} schedule(s), {len(w['events'])} task(s): "
        + ", ".join(parts)
        + "."
        + staffed_text
        + (
            f" Necropsy on a non-working day ({', '.join(o['date'] for o in off)}): {reason}"
            if off
            else ""
        ),
    )
    safe_commit(db)
    return {"plan": plan_out(db, plan), "result": dict(counts)}


def _save_pins(
    db: Session, reservation: FacilityReservation, user_id: UUID, pins: dict[str, Any]
) -> None:
    from .models import FacilityPlanPins

    row = (
        db.query(FacilityPlanPins)
        .filter(FacilityPlanPins.reservation_id == reservation.id)
        .first()
    )
    if row is None:
        row = FacilityPlanPins(
            company_id=reservation.company_id, reservation_id=reservation.id, pins={}
        )
        db.add(row)
    row.pins = pins
    row.updated_by_id = user_id


# ── Saved plans ─────────────────────────────────────────────────────────────


def plan_out(db: Session, p: FacilityStudyPlan) -> dict[str, Any]:
    return {
        "id": p.id,
        "status": p.status,
        "analysis_version": p.analysis_version,
        "first_dose": p.first_dose,
        "settings": p.settings or {},
        "necropsy_exception": p.necropsy_exception,
        "result": p.result or {},
        "tasks": len(p.tasks or []),
        "created_by": _user_name(db, p.created_by_id),
        "applied_at": p.applied_at,
    }


def latest_applied(db: Session, reservation_id: UUID) -> FacilityStudyPlan | None:
    return (
        db.query(FacilityStudyPlan)
        .filter(
            FacilityStudyPlan.reservation_id == reservation_id,
            FacilityStudyPlan.status == PLAN_APPLIED,
        )
        .order_by(
            FacilityStudyPlan.applied_at.desc(), FacilityStudyPlan.created_at.desc()
        )
        .first()
    )


def list_plans(
    db: Session, *, company_id: UUID, reservation_id: UUID
) -> list[dict[str, Any]]:
    reservation = _reservation(db, reservation_id, company_id)
    rows = (
        db.query(FacilityStudyPlan)
        .filter(FacilityStudyPlan.reservation_id == reservation.id)
        .order_by(FacilityStudyPlan.created_at.desc())
        .all()
    )
    return [plan_out(db, p) for p in rows]
