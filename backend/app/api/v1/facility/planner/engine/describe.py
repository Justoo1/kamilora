"""Plain-English descriptions of rules and models, for review pages."""

from __future__ import annotations

from typing import Any

from .expand import Settings, Task, schedule
from .model import Rule, StudyModel


def _h(x) -> str:
    if x == "pre":
        return "pre-dose"
    if x == "eoi":
        return "end of infusion"
    if x == "mid":
        return "mid-infusion"
    x = float(x)
    return f"{round(x * 60)} min" if x < 1 else f"{x:g} h"


def _days(days: list[int]) -> str:
    if not days:
        return ""
    if len(days) > 3 and days == list(range(days[0], days[-1] + 1)):
        return f"Days {days[0]}-{days[-1]}"
    return ("Day " if len(days) == 1 else "Days ") + ", ".join(map(str, days))


def describe_rule(r: Rule) -> str:
    tp = ""
    if r.timepoints:
        nums = [x for x in r.timepoints if x not in ("pre", "eoi", "mid")]
        after = " after the end of infusion" if r.anchor == "end" else " after dosing"
        tp = " at " + ", ".join(_h(x) for x in r.timepoints) + (after if nums else "")
    if r.window:
        tp = f" {_h(r.window[0])}-{_h(r.window[1])} after dosing"
    rel = {
        "predose": " before dosing",
        "postdose": " after dosing" if not (r.timepoints or r.window) else "",
    }.get(r.relation, "")
    slots = f" ({' and '.join(r.slots)})" if r.slots else ""
    text = {
        "daily": ("twice daily" if len(r.slots) == 2 else "daily")
        + (" on days without sample collection" if r.except_collection_days else ""),
        "days": _days(r.days),
        "each_dose": "after every dose" if r.every_dose else "every dose day",
        "weeks": ("Week " if len(r.weeks) == 1 else "Weeks ")
        + ", ".join(map(str, r.weeks)),
        "every": f"every {r.every_n} days"
        if r.every_n and r.every_n != 2
        else "every other day",
        "preparations": "from the "
        + ", ".join(r.which)
        + " preparation"
        + ("s" if len(r.which) > 1 else ""),
        "pretest": "pretest",
        "weekly": "weekly" + (" from Day 8" if r.start == "after" else " from Day 1"),
        "near_end_dosing": "near the end of dosing",
        "necropsy": "at the primary necropsy"
        if r.start == "primary"
        else "on each scheduled necropsy day",
        "end": "on the last day",
        "after_day": f"after the final Day {r.days[0]} collections"
        if r.days
        else "after the last collection",
        "each_collection": "at each sample collection",
        "once": "once",
    }.get(r.kind, r.kind)
    if r.kind == "daily":
        slots = ""
    out = f"{text}{slots}{rel}{tp}"
    if r.phase:
        out += f" (during {r.phase})"
    if r.day_who:
        out += " - " + "; ".join(
            f"{'pretest' if k == -1 else k}: {', '.join(v)}"
            for k, v in r.day_who.items()
        )
    if r.assumed:
        out += " (assumed)"
    return out


def model_json(m: StudyModel, tasks: list[Task] | None = None) -> dict[str, Any]:
    tasks = tasks if tasks is not None else []
    return {
        "title": m.title,
        "glp": m.glp,
        "protocol": m.protocol,
        "species": m.species.__dict__ | {"source": m.species.source.__dict__},
        "shared_animals": m.shared_animals,
        "phases": m.phases,
        "animals": {"M": m.animals("M"), "F": m.animals("F")},
        "groups": [
            {
                "number": g.number,
                "label": g.label,
                "article": g.article,
                "dose": g.dose.text,
                "tbd": g.dose.tbd,
                "route": g.route,
                "method": g.method,
                "condition": g.condition,
                "footnote": g.footnote,
                "extras": g.extras,
                "dose_days": m.dose_days(g.number),
            }
            for g in m.groups
        ],
        "cohorts": [
            {
                "key": c.key,
                "label": c.label,
                "kind": c.kind,
                "end_day": c.end_day,
                "end_kind": c.end_kind,
                "counts": {str(k): v for k, v in c.counts.items()},
                "total": {"M": c.total("M"), "F": c.total("F")},
                "note": c.note,
            }
            for c in m.cohorts
        ],
        "regimens": [
            {
                "groups": r.groups,
                "days": r.days,
                "per_day": r.per_day,
                "continuous": r.continuous,
                "segments": [s.__dict__ for s in r.segments],
                "staggered": r.staggered,
                "method": r.method,
                "steps": [
                    {
                        "first_day": s.first_day,
                        "last_day": s.last_day,
                        "dose": s.dose.text,
                    }
                    for s in r.steps
                ],
                "washout_days": r.washout_days,
                "conditional": r.conditional,
                "phase": r.phase,
                "offset": r.offset,
                "infusion": r.infusion.__dict__ if r.infusion else None,
                "interval_h": r.interval_h,
                "cohort_days": r.cohort_days,
                "recovery_days": r.recovery_days,
            }
            for r in m.regimens
        ],
        "procedures": [
            {
                "id": p.id,
                "key": p.key,
                "name": p.name,
                "who": p.who.describe(),
                "when": [describe_rule(r) for r in p.rules],
                "details": {
                    k: v for k, v in p.details.items() if k not in ("timepoints",)
                },
                "source": p.source.__dict__,
            }
            for p in m.procedures
        ],
        "milestones": [
            {
                "key": x.key,
                "name": x.name,
                "after": x.after,
                "day": x.day,
                "offset_days": x.offset_days,
                "event": x.event,
                "source": x.source.__dict__,
            }
            for x in m.milestones
        ],
        "questions": [
            {
                "id": q.id,
                "severity": q.severity,
                "text": q.text,
                "source": q.source.__dict__,
                "options": q.options,
                "default": q.default,
            }
            for q in m.questions
        ],
        "checks": [c.__dict__ for c in m.checks],
        "unread": [u.__dict__ for u in m.unread],
        "notes": m.stated.get("notes", []),
        "stated": {
            k: v for k, v in m.stated.items() if k not in ("notes", "necropsy_addons")
        },
        "tasks": [t.to_dict() for t in tasks],
    }


__all__ = ["describe_rule", "model_json", "schedule", "Settings"]
