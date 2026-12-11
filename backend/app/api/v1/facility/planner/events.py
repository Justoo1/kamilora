"""The engine's dated tasks as pieces of staffed work (phase 3). Pure: no database.

Ported from Alf Botchway's Study Scheduler ``v2/staffing.py`` (``_merge``,
``tasks_to_events``, ``_key_dates``, ``housing_groups``):

* tasks of one procedure at the same time for different groups are one piece of
  work (the team doses group 1, then 2 ... in the same room), so they merge;
* each piece of work needs a number of people: necropsies one prosector per
  ``animals_per_prosector`` animals, other work one person per block of minutes,
  and nobody's share longer than a working day allows;
* on large animals a second person restrains for the same time (the procedure
  library's ``restrain`` species);
* work in the formulation lab or the necropsy suite on a day goes one after
  another.

An event's key comes from the engine's task ids (procedure, groups, study day,
time point), not its date or clock time, so when dosing moves, or a task is
moved by hand, the same Facility task and calendar entry move with it.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

ROOM_HOUSING = "Housing room"
ROOM_PROCEDURE = "Procedure room"
ROOM_NECROPSY = "Necropsy suite"
ROOM_FORMULATION = "Formulation lab"
ROOM_HISTOLOGY = "Histology lab"
ROOM_LABEL = {
    "animal room": ROOM_HOUSING,
    "housing room": ROOM_HOUSING,
    "procedure room": ROOM_PROCEDURE,
    "necropsy room": ROOM_NECROPSY,
    "formulation lab": ROOM_FORMULATION,
    "histology lab": ROOM_HISTOLOGY,
    "surgery suite": "Surgery suite",
}
SEQUENCED_ROOMS = (ROOM_FORMULATION, ROOM_NECROPSY)
RESTRAINT_ROLE = "Restraint"
HOUSING_ROLE = "Animal housing"
#: Library kinds of work that are not bench work, so nobody is staffed for them.
NOT_STAFFED_SKILLS = {"study director"}
NOT_STAFFED = ("milestone",)
KEY_MAX = 200  # plan_key


def role_of(skill: str | None) -> str | None:
    skill = (skill or "").strip()
    if not skill or skill.lower() in NOT_STAFFED_SKILLS:
        return None
    return skill


def staffed(t: dict[str, Any]) -> bool:
    return t["kind"] not in NOT_STAFFED and role_of(t.get("skill")) is not None


def _kind(t: dict[str, Any]) -> str:
    if t["kind"] == "terminal":
        return "necropsy"
    if t["kind"] == "dose":
        return "dosing"
    if t["kind"] == "formulation":
        return "formulation"
    if t["kind"] == "prep":
        return "fasting"
    if t["key"] == "arrival":
        return "arrival"
    if (t.get("room") or "").lower() in ("animal room", "housing room"):
        return "routine"  # done where the animals live
    return "procedure"


def _minute(start: str | None, default: int) -> int:
    if not start or len(start) < 16:
        return default
    return int(start[11:13]) * 60 + int(start[14:16])


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def merge(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple, dict[str, Any]] = {}
    for t in tasks:
        k = (
            t["date"],
            t.get("start"),
            t["kind"],
            t["key"],
            t.get("procedure_id") or "",
            t["name"],
            t.get("room") or "",
        )
        m = merged.get(k)
        if m is None:
            merged[k] = {
                **t,
                "groups": list(t.get("groups") or []),
                "cohorts": list(t.get("cohorts") or []),
                "_details": [(t.get("groups") or [], t.get("detail") or "")],
                "uids": [t["uid"]] if t.get("uid") else [],
            }
            continue
        if t.get("uid"):
            m["uids"].append(t["uid"])
        m["groups"] = sorted(set(m["groups"]) | set(t.get("groups") or []))
        m["cohorts"] = sorted(set(m["cohorts"]) | set(t.get("cohorts") or []))
        m["animals"] = int(m.get("animals") or 0) + int(t.get("animals") or 0)
        m["minutes"] = float(m.get("minutes") or 0) + float(t.get("minutes") or 0)
        m["span_min"] = max(
            float(m.get("span_min") or 0), float(t.get("span_min") or 0)
        )
        m["_details"].append((t.get("groups") or [], t.get("detail") or ""))
    out = []
    for m in merged.values():
        texts = {d for _, d in m["_details"] if d}
        if len(texts) <= 1:
            m["detail"] = next(iter(texts), "")
        else:
            m["detail"] = "; ".join(
                (f"G{','.join(str(g) for g in gs)}: " if gs else "") + d
                for gs, d in m["_details"]
                if d
            )[:400]
        m.pop("_details")
        out.append(m)
    return out


def tasks_to_events(
    tasks: list[dict[str, Any]],
    settings: dict[str, Any],
    restrain: set[str] | frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """The tasks that need people, as events for ``rules.plan_resources``. Each
    event also carries ``name``, ``skill``, ``detail``, ``line`` (what makes it
    one schedule line in Facility) and ``uids`` (the engine tasks it covers)."""
    routine_block = max(15, int(settings.get("routine_block_minutes") or 120))
    block = max(15, int(settings.get("procedure_block_minutes") or 240))
    per_prosector = max(1, int(settings.get("animals_per_prosector") or 10))
    default_start = int(settings.get("default_start_minute") or 8 * 60)
    per_person_max = max(60, int(settings.get("max_task_minutes_per_person") or 7 * 60))
    out: list[dict[str, Any]] = []
    used: set[str] = set()
    for t in merge([t for t in tasks if staffed(t)]):
        role = role_of(t.get("skill"))
        kind = _kind(t)
        start = _minute(t.get("start"), default_start)
        minutes = max(5, math.ceil(float(t.get("minutes") or 0)))
        animals = int(t.get("animals") or 0)
        if kind == "necropsy":
            heads = max(1, math.ceil(animals / per_prosector)) if animals else 1
        else:
            heads = max(
                1,
                math.ceil(
                    minutes
                    / (routine_block if kind in ("routine", "fasting") else block)
                ),
            )
        heads = max(heads, math.ceil(minutes / per_person_max))
        groups = sorted(int(g) for g in (t.get("groups") or []))
        first_uid = (
            min(t["uids"]) if t.get("uids") else f"{t['key']}:{t['date']}:{start}"
        )
        digest = hashlib.sha1(first_uid.encode()).hexdigest()[:16]
        base = f"{_slug(t['key'])[:40]}-{digest}"
        key, n = base, 1
        while key in used:
            n += 1
            key = f"{base}-{n}"
        used.add(key)
        who = []
        if groups:
            who.append(
                ("Group " if len(groups) == 1 else "Groups ")
                + ", ".join(str(g) for g in groups)
            )
        if t.get("cohorts"):
            who.append(", ".join(t["cohorts"]))
        details = " · ".join(
            x
            for x in [
                "; ".join(who),
                f"Day {t['day']}" if t.get("day") else "",
                t.get("detail") or "",
                f"Moved by hand ({t['moved']})" if t.get("moved") else "",
                f"{minutes} min of work"
                + (f", shared by {heads} people" if heads > 1 else ""),
            ]
            if x
        )
        restrained = ("dosing" if t["kind"] == "dose" else t.get("key")) in restrain
        out.append(
            {
                "key": key,
                "kind": kind,
                "procedure": t.get("key"),
                "date": t["date"],
                "start": start,
                # A post-dose sample ties the bleeder up until the last animal dosed is
                # sampled (span_min), even when the bleeding itself is quicker.
                "end": start
                + max(
                    10,
                    math.ceil(minutes / heads),
                    math.ceil(float(t.get("span_min") or 0)),
                ),
                "title": f"{t['name']} · {animals} animals" if animals else t["name"],
                "room": ROOM_LABEL.get(
                    (t.get("room") or "").lower(),
                    (t.get("room") or ROOM_PROCEDURE).capitalize(),
                ),
                "skills": [{"skill": role, "people": heads}]
                + ([{"skill": RESTRAINT_ROLE, "people": heads}] if restrained else []),
                "groups": groups,
                "animals": animals,
                "study_day": t.get("day"),
                "details": details,
                "tentative": False,
                # Facility's own fields.
                "name": t["name"],
                "skill": role,
                "detail": t.get("detail") or "",
                "line": "|".join(
                    str(x)
                    for x in (
                        t["kind"],
                        t["key"],
                        t.get("procedure_id") or "",
                        t["name"],
                        t.get("detail") or "",
                    )
                ),
                "uids": sorted(t.get("uids") or []),
                "moved": t.get("moved") or "",
                "wave": t.get("wave"),
            }
        )
    by_place: dict[tuple, list[dict[str, Any]]] = {}
    for e in out:
        if e["kind"] not in ("routine", "fasting", "arrival", "dosing"):
            by_place.setdefault((e["date"], e["room"]), []).append(e)
    for (_, room), evs in by_place.items():
        whole_day = room in SEQUENCED_ROOMS
        evs.sort(key=lambda e: (e["start"], e["key"]))
        free, last_start = 0, None
        for e in evs:
            tie = last_start is not None and e["start"] == last_start
            last_start = e["start"]
            if e["start"] < free and (whole_day or tie):
                length = e["end"] - e["start"]
                e["start"], e["end"] = free, free + length
                e["details"] += " · Starts after the previous task in the same room."
            free = max(free, e["end"])
    for e in out:
        e["end"] = min(e["end"], 24 * 60 - 1)
        e["start"] = min(e["start"], e["end"] - 1)
    return out


def key_dates(tasks: list[dict[str, Any]]) -> dict[str, str]:
    dated = [t for t in tasks if t["kind"] not in NOT_STAFFED]
    if not dated:
        return {}
    arrival = next(
        (t["date"] for t in dated if t["key"] == "arrival"),
        min(t["date"] for t in dated),
    )
    ends = [t["date"] for t in dated if t["kind"] == "terminal"] or [
        max(t["date"] for t in dated)
    ]
    return {
        "animals_arrive": arrival,
        "last_necropsy": max(ends),
        "study_end": max(ends),
    }


def housing_groups(
    model: dict[str, Any], waves: list[dict[str, Any]] | None = None
) -> tuple[list[dict[str, Any]], int]:
    """Animals per group for housing in the shape ``rules.plan_resources`` takes
    (it counts 2 × the per-sex numbers, so the total is halved), and spares per
    sex. Dosed in waves: the animals on site on the busiest day."""
    total: dict[int, int] = {g["number"]: 0 for g in model.get("groups", [])}
    if waves:
        from .engine import serialize
        from .engine import waves as engine_waves

        m = serialize.model_from_dict(model)
        peak = engine_waves.peak_by_group(
            m, [engine_waves.Wave.from_dict(w) for w in waves]
        )
        for g, n in peak.items():
            total[int(g)] = n
    for c in [] if waves else model.get("cohorts", []):
        for g, n in (c.get("counts") or {}).items():
            total[int(g)] = (
                total.get(int(g), 0) + int(n.get("M", 0) or 0) + int(n.get("F", 0) or 0)
            )
    shared = bool(model.get("shared_animals"))
    groups = [
        {
            "number": g,
            "main_male": n / 2,
            "recovery_male": 0,
            "tk_male": 0,
            "shared_animals": shared,
        }
        for g, n in sorted(total.items())
    ]
    sp = (model.get("stated") or {}).get("spares") or {}
    spares = int(sp.get("per_sex") or 0) or math.ceil(int(sp.get("total") or 0) / 2)
    return groups, spares
