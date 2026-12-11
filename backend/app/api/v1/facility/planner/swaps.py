"""Filling gaps by rearranging people (owner, 2026-11-19).

The planner fills slots in time order, so a person can end up on a task someone else
could do while a later task that only they can do is left with nobody. After planning,
each gap (hardest first: fewest qualified people) is tried again:

* someone qualified who is free takes it; or
* someone qualified who is busy only with other tasks in this plan takes it, and those
  tasks go to others (up to two steps of such moves).

Never moved: hand-picked people, and tasks already published to the person (in their
calendar, whether accepted or not: owner's rule "only tasks that haven't been published
or accepted yet"). Other studies' bookings are never touched. A person is only placed
where they are qualified on the day, not on leave, not declined that task, free of
calendar/facility/other-study bookings, not on the same task twice and within their daily
hours.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from . import rules as resources

MAX_DEPTH = 2  # gap <- person A; A's task <- B; B's task <- C
MAX_CONFLICTS = 2  # a person freed from at most this many of their tasks at each step


def _d(x: Any) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x))


def _fmt(d: date) -> str:
    return f"{d:%a %d %b}"


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


class _Plan:
    def __init__(
        self,
        result: dict,
        people: list[resources.PersonInfo],
        roles: dict,
        declined: dict,
        locked: dict[str, set[str]],
    ):
        self.events = [e for e in result.get("events", []) if not e.get("tentative")]
        self.people = {p.user_id: p for p in people}
        self.roles, self.declined, self.locked = roles, declined or {}, locked or {}
        self.refs: list[tuple[dict, dict]] = [
            (e, s) for e in self.events for s in e.get("slots", [])
        ]
        self.by_user_day: dict[tuple[str, date], list[tuple[dict, dict]]] = {}
        for e, s in self.refs:
            if s.get("user_id") and s["status"] in ("ok", "over_hours"):
                self.by_user_day.setdefault((s["user_id"], _d(e["date"])), []).append(
                    (e, s)
                )
        self.log: list[
            tuple[dict, dict, dict]
        ] = []  # (event, slot, previous slot fields)

    # ── facts about a person ────────────────────────────────────────────────

    def skill_ok(self, p: resources.PersonInfo, role: str, d: date) -> bool:
        r = self.roles.get(role)
        return bool(
            r and r.skill_id and r.skill_id in p.qualified_until
        )  # trained = qualified

    def externally_free(self, p: resources.PersonInfo, e: dict) -> bool:
        d = _d(e["date"])
        if p.user_id in self.declined.get(e["key"], ()):
            return False
        if p.away(d):
            return False
        if any(a <= d <= b for a, b in p.leave):
            return False
        return not any(
            b.date == d and b.start < e["end"] and e["start"] < b.end for b in p.busy
        )

    def plan_conflicts(self, uid: str, e: dict, slot: dict) -> list[tuple[dict, dict]]:
        return [
            (x, s)
            for x, s in self.by_user_day.get((uid, _d(e["date"])), [])
            if s is not slot and x["start"] < e["end"] and e["start"] < x["end"]
        ]

    def on_event(self, uid: str, e: dict, slot: dict) -> bool:
        return any(
            s.get("user_id") == uid
            and s is not slot
            and s["status"] in ("ok", "over_hours", "held")
            for s in e.get("slots", [])
        )

    def hours_ok(
        self, p: resources.PersonInfo, e: dict, freed: list[tuple[dict, dict]]
    ) -> bool:
        d = _d(e["date"])
        work = sum(b.end - b.start for b in p.busy if b.date == d and b.counts_as_work)
        work += sum(
            x["end"] - x["start"]
            for x, s in self.by_user_day.get((p.user_id, d), [])
            if not any(s is f for _, f in freed)
        )
        if work + (e["end"] - e["start"]) > p.max_daily_minutes:
            return False
        return self.week_ok(p, e, [s for _, s in freed])

    def week_ok(self, p: resources.PersonInfo, e: dict, leaving: list[dict]) -> bool:
        """Within HR's weekly hours (Mon-Sun) if ``p`` takes ``e`` and gives up ``leaving``
        (owner, 2026-11-26)."""
        if not p.max_weekly_minutes:
            return True
        d = _d(e["date"])
        monday = resources.week_of(d)
        week = p.week_work(d)
        for i in range(7):
            week += sum(
                x["end"] - x["start"]
                for x, s in self.by_user_day.get(
                    (p.user_id, monday + timedelta(days=i)), []
                )
                if not any(s is f for f in leaving)
            )
        return week + (e["end"] - e["start"]) <= p.max_weekly_minutes

    def movable(self, e: dict, s: dict) -> bool:
        return not s.get("pinned") and s.get("user_id") not in self.locked.get(
            e["key"], set()
        )

    def load(self, uid: str) -> int:
        return sum(
            x["end"] - x["start"]
            for (u, _), refs in self.by_user_day.items()
            if u == uid
            for x, _ in refs
        )

    # ── changes, with undo ──────────────────────────────────────────────────

    def set(self, e: dict, s: dict, p: resources.PersonInfo | None) -> None:
        self.log.append(
            (
                e,
                s,
                {
                    k: s.get(k)
                    for k in ("user_id", "name", "status", "reason", "swapped")
                },
            )
        )
        old = s.get("user_id") if s["status"] in ("ok", "over_hours") else None
        if old:
            refs = self.by_user_day.get((old, _d(e["date"])), [])
            self.by_user_day[(old, _d(e["date"]))] = [r for r in refs if r[1] is not s]
        if p is None:
            s.update(
                user_id=None, name=None, status="gap", reason="Nobody qualified is free"
            )
        else:
            s.update(
                user_id=p.user_id, name=p.name, status="ok", reason=None, swapped=True
            )
            self.by_user_day.setdefault((p.user_id, _d(e["date"])), []).append((e, s))

    def undo(self, to: int) -> None:
        while len(self.log) > to:
            e, s, before = self.log.pop()
            now = s.get("user_id") if s["status"] in ("ok", "over_hours") else None
            if now:
                refs = self.by_user_day.get((now, _d(e["date"])), [])
                self.by_user_day[(now, _d(e["date"]))] = [
                    r for r in refs if r[1] is not s
                ]
            s.update(before)
            if s.get("swapped") is None:
                s.pop("swapped", None)
            if s.get("user_id") and s["status"] in ("ok", "over_hours"):
                self.by_user_day.setdefault((s["user_id"], _d(e["date"])), []).append(
                    (e, s)
                )

    # ── the search ──────────────────────────────────────────────────────────

    def qualified_people(self, e: dict, s: dict) -> list[resources.PersonInfo]:
        d = _d(e["date"])
        return [p for p in self.people.values() if self.skill_ok(p, s["role"], d)]

    def fill(
        self, e: dict, s: dict, depth: int, banned: set[str], frozen: set[int]
    ) -> bool:
        mark = len(self.log)
        r = self.roles.get(s["role"])
        sk = r.skill_id if r else None
        d = _d(e["date"])
        for p in sorted(
            self.qualified_people(e, s),
            key=lambda p: (
                p.last_resort,
                sk in p.train_only,
                p.leave_requested(d) is not None,
                self.load(p.user_id),
                p.name,
            ),
        ):
            if (
                p.user_id in banned
                or not self.externally_free(p, e)
                or self.on_event(p.user_id, e, s)
            ):
                continue
            confl = self.plan_conflicts(p.user_id, e, s)
            if not self.hours_ok(p, e, confl):
                continue
            if not confl:
                self.set(e, s, p)
                return True
            if depth == 0 or len(confl) > MAX_CONFLICTS:
                continue
            if any(id(c) in frozen or not self.movable(x, c) for x, c in confl):
                continue
            for x, c in confl:
                self.set(x, c, None)
            self.set(e, s, p)
            inner = frozen | {id(s)} | {id(c) for _, c in confl}
            if all(
                self.fill(x, c, depth - 1, banned | {p.user_id}, inner)
                for x, c in confl
            ):
                return True
            self.undo(mark)
        return False


def repair(
    result: dict,
    people: list[resources.PersonInfo],
    roles: dict,
    declined: dict,
    locked: dict[str, set[str]],
) -> list[dict[str, Any]]:
    """Fill what gaps it can by rearranging people (changes ``result`` in place). Returns one
    entry per gap filled, with the moves it took."""
    plan = _Plan(result, people, roles, declined, locked)
    gaps = [(e, s) for e, s in plan.refs if s["status"] == "gap"]
    gaps.sort(
        key=lambda r: (len(plan.qualified_people(*r)), _d(r[0]["date"]), r[0]["start"])
    )
    filled: list[dict[str, Any]] = []
    for e, s in gaps:
        if s["status"] != "gap":
            continue  # filled on the way
        mark = len(plan.log)
        if not plan.fill(e, s, MAX_DEPTH, set(), set()):
            continue
        moves = []
        seen: set[int] = set()
        for x, c, prev in plan.log[mark:]:
            if id(c) in seen or c is s:
                continue
            seen.add(id(c))
            if c.get("name") and c.get("name") != prev.get("name"):
                moves.append(
                    f"{c['name']} takes {c['role'].lower()} on {x['title'].split(' · ')[0]} "
                    f"({_fmt(_d(x['date']))} {_hhmm(x['start'])}) instead of {prev.get('name')}"
                )
        filled.append(
            {
                "slot_key": s["key"],
                "event_key": e["key"],
                "date": _d(e["date"]),
                "message": (
                    f"Filled by moving people: {s['name']} does {s['role'].lower()} on "
                    f"{e['title'].split(' · ')[0]} ({_fmt(_d(e['date']))} {_hhmm(e['start'])})"
                    + (f"; {'; '.join(moves)}" if moves else "")
                    + "."
                ),
            }
        )
    _tidy(result, filled, plan)
    return filled


def _tidy(result: dict, filled: list[dict[str, Any]], plan: _Plan) -> None:
    """Counts, workload and warnings after the moves. Routine gaps are grouped per routine
    (task name and role), so a daily check with no one shows once, not once a day."""
    filled_keys = {f["slot_key"] for f in filled}
    warnings = [
        w
        for w in result.get("warnings", [])
        if not (w["key"].startswith("gap|") and w["key"][4:] in filled_keys)
        and not w["key"].startswith("gap-routine|")
    ]
    groups: dict[tuple[str, str], list[dict]] = {}
    for e in plan.events:
        if e.get("kind") != "routine":
            continue
        for s in e.get("slots", []):
            if s["status"] == "gap":
                groups.setdefault(
                    (e["title"].split(" · ")[0].replace(" (PM)", ""), s["role"]), []
                ).append(e)
    for (title, role), es in sorted(groups.items()):
        days = sorted({_d(x["date"]) for x in es})
        shown = ", ".join(_fmt(d) for d in days[:3]) + (
            f" and {len(days) - 3} more day(s)" if len(days) > 3 else ""
        )
        warnings.append(
            {
                "key": f"gap-routine|{title}|{role}",
                "severity": "check",
                "overridable": False,
                "date": days[0],
                "groups": [],
                "message": f"{title}: no qualified, free person for {len(es)} slot(s) ({shown}). "
                "It can be published with the gaps and filled later.",
            }
        )
    for f in filled:
        warnings.append(
            {
                "key": f"swap|{f['slot_key']}",
                "severity": "info",
                "overridable": False,
                "date": f["date"],
                "groups": [],
                "message": f["message"],
            }
        )
    result["warnings"] = warnings
    slots = [s for e in result.get("events", []) for s in e.get("slots", [])]
    result["slot_counts"] = {
        k: sum(1 for s in slots if s["status"] == k)
        for k in ("ok", "gap", "held", "invalid", "over_hours")
    }
    minutes: dict[str, int] = {}
    tasks: dict[str, int] = {}
    for e in result.get("events", []):
        for s in e.get("slots", []):
            if s.get("user_id") and s["status"] in ("ok", "over_hours"):
                minutes[s["user_id"]] = (
                    minutes.get(s["user_id"], 0) + e["end"] - e["start"]
                )
                tasks[s["user_id"]] = tasks.get(s["user_id"], 0) + 1
    result["workload"] = sorted(
        (
            {
                "user_id": u,
                "name": plan.people[u].name if u in plan.people else u,
                "hours": round(m / 60, 1),
                "tasks": tasks[u],
            }
            for u, m in minutes.items()
        ),
        key=lambda x: -x["hours"],
    )
    result["swaps"] = len(filled)
