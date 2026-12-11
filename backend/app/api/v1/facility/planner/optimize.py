"""Improving a rooms & staff plan with local search (ideas from Timefold Solver, re-implemented here).

The planner builds a first plan greedily (a construction heuristic) and ``swaps.repair`` fills
what gaps it can. This pass then improves the people assigned, the way Timefold does:

* **Score** with three levels, compared in order (``HardMediumSoftScore``):
  - hard: nothing may break a rule. Moves that would (wrong competency, leave, declined, a clash,
    over the daily hours limit, the same person twice on a task) are never made, so the plan stays
    feasible;
  - medium: every slot left with nobody (Timefold's "overconstrained planning": a gap is allowed
    but costs more than any soft gain);
  - soft: workload fairness, "the busiest person as un-busy as possible" (squared deviation of each
    person's hours from the average, Timefold's ``loadBalance``), plus a charge for every person
    changed against the plan already saved (non-disruptive replanning), so people are only moved
    when it is clearly worth it.
* **Pinning:** hand-picked people and tasks already published to someone (in their calendar) are
  never moved (``@PlanningPin``). Held-back and not-allowed slots stay as they are.
* **Local search:** Late Acceptance (Burke & Bykov): a move is taken if it is no worse than the
  current plan or than the plan of a fixed number of steps ago, so the search can leave a local
  optimum. Moves: give a slot to another qualified, free person; swap the people of two slots.
  It runs a fixed number of steps with a fixed seed, so the same data always gives the same plan.
* **Score analysis:** what each constraint costs and why, for the page (Timefold's
  ``ScoreAnalysis`` with justifications).

Added 2026-11-21 (owner: "go ahead and build"; Timefold is never run, only its ideas used):

* **Continuity:** a daily routine (same routine, role and slot) done by a different person than
  the day before costs a little, so the same tech tends to keep a routine for a run of days.
* **Staff day preferences:** a task on a day someone asked to avoid costs; one on a day they
  prefer earns a little. Never a rule: work still gets done.
* **Weights** for the soft goals come from the Planner settings page (off / low / normal / high).
* **Nearby moves:** swaps are mostly tried between slots of the same role (and often the same day),
  and a "follow" move gives a routine to whoever did it the day before, so the search finds
  useful moves quickly on big studies.
* ``rank_for_slot``: the score effect of each possible person for one slot (Timefold's
  "assignment recommendation"), used to order replacement suggestions.
"""

from __future__ import annotations

import copy
import random
from collections import defaultdict
from datetime import date
from typing import Any

from . import rules as resources
from .swaps import _d, _Plan

LATE_SIZE = 400  # Timefold's default lateAcceptanceSize
DISRUPTION_HOURS2 = 30  # a person changed against the saved plan must cut squared hour deviation by this
#: The soft goals at "normal". Fairness is a percentage; the others are in squared hours of
#: workload spread, like the disruption charge (so they trade off against even workloads).
DEFAULT_WEIGHTS: dict[str, float] = {
    "fairness": 100,
    "stability": DISRUPTION_HOURS2,
    "continuity": 8,
    "preferences": 40,
}
#: A last-resort consultant's hour costs this much (squared hours of workload spread), far more
#: than any fairness gain, so the plan uses employees wherever one is free; a gap still costs more
#: (medium level), so a consultant fills work nobody else can do (owner, 2026-11-24).
CONSULTANT_HOUR_H2 = 400
#: An hour given to someone approved only to train (not competent to perform) that kind of work
#: costs this much, so people competent to perform it are chosen first wherever one is free; a
#: gap still costs more, so work nobody else can do goes to them (owner, 2026-11-26). Less than a
#: consultant's hour: a trainer who is an employee comes before a last-resort consultant.
TRAIN_ONLY_HOUR_H2 = 200
CONTINUITY_GAP_DAYS = (
    3  # a routine's run continues across up to this many days without it
)
FOLLOW_SHARE, CHANGE_SHARE = 0.15, 0.45  # move mix; the rest are swaps


def _chain_key(e: dict, s: dict) -> tuple | None:
    if e.get("kind") != "routine":
        return None
    return (e["title"].split(" · ")[0], s["role"], s["key"].rsplit("|", 1)[-1])


def _who(s: dict) -> str | None:
    return s.get("user_id") if s["status"] in ("ok", "over_hours") else None


class Prefs:
    """Staff day preferences: {user id: [(kind, weekday or None, date or None)]}, kind "prefer"/"avoid"."""

    def __init__(
        self, rows: dict[str, list[tuple[str, int | None, date | None]]] | None = None
    ):
        self.rows = rows or {}

    def of(self, uid: str | None, d: date) -> int:
        """+1 a day they prefer, -1 a day they asked to avoid, 0 otherwise (a date beats a weekday)."""
        if not uid or uid not in self.rows:
            return 0
        best = 0
        for kind, wd, day in self.rows[uid]:
            if day is not None and day == d:
                return 1 if kind == "prefer" else -1
            if wd is not None and wd == d.weekday() and best == 0:
                best = 1 if kind == "prefer" else -1
        return best


class _Opt:
    def __init__(
        self,
        result: dict,
        people: list[resources.PersonInfo],
        roles: dict,
        declined: dict,
        locked: dict[str, set[str]],
        baseline: dict[str, str] | None,
        weights: dict[str, float] | None = None,
        prefs: Prefs | None = None,
    ):
        self.p = _Plan(result, people, roles, declined, locked)
        self.baseline = baseline or {}
        self.weights = {**DEFAULT_WEIGHTS, **(weights or {})}
        self.prefs = prefs or Prefs()
        self.slots: list[tuple[dict, dict]] = []
        self.domain: dict[int, list[str]] = {}
        for e, s in self.p.refs:
            if (
                s.get("pinned")
                or s["status"] not in ("ok", "gap")
                or not self.p.movable(e, s)
            ):
                continue
            d = _d(e["date"])
            dom = [
                p.user_id
                for p in self.p.people.values()
                if self.p.skill_ok(p, s["role"], d) and self.p.externally_free(p, e)
            ]
            if dom or s["status"] == "ok":
                self.domain[id(s)] = sorted(dom)
                self.slots.append((e, s))
        # Fairness counts everyone who can take part in this plan's work, except last-resort
        # consultants (their hours are kept low, not shared out).
        self.last_resort = {u for u, p in self.p.people.items() if p.last_resort}
        self.pool = sorted(
            (
                {u for dom in self.domain.values() for u in dom}
                | {
                    s["user_id"]
                    for _, s in self.p.refs
                    if s.get("user_id") and s["status"] in ("ok", "over_hours")
                }
            )
            - self.last_resort
        )
        self.pool_set = set(self.pool)
        self.load: dict[str, int] = defaultdict(int)
        for e, s in self.p.refs:
            if s.get("user_id") and s["status"] in ("ok", "over_hours"):
                self.load[s["user_id"]] += e["end"] - e["start"]
        n = max(1, len(self.pool))
        self.n = n
        w = self.weights
        # All soft costs in one integer unit: fairness (n·Σload² − (Σload)², minutes²) times its
        # percentage; the others in squared hours of spread, times 100 to match.
        self.wf = int(round(w["fairness"]))
        self.w_dis = int(round(100 * n * w["stability"] * 3600))
        self.w_cont = int(round(100 * n * w["continuity"] * 3600))
        self.w_avoid = int(round(100 * n * w["preferences"] * 3600))
        self.w_pref = self.w_avoid // 4
        self.w_cons = int(
            round(100 * n * CONSULTANT_HOUR_H2 * 3600 / 60)
        )  # per consultant minute
        self.w_train = int(
            round(100 * n * TRAIN_ONLY_HOUR_H2 * 3600 / 60)
        )  # per train-only minute
        self._chains()
        # Running totals, so a move is scored in constant time.
        self.S = sum(self.load.get(u, 0) for u in self.pool)
        self.Q = sum(self.load.get(u, 0) ** 2 for u in self.pool)
        self.n_gaps = sum(1 for _, s in self.p.refs if s["status"] == "gap")
        self.n_changed = sum(1 for _, s in self.slots if self._is_changed(s))
        self.n_breaks = sum(self._broken(a, b) for a, b in self.pairs)
        self.n_avoid = self.n_prefer = 0
        self.cons_min = sum(self.load.get(u, 0) for u in self.last_resort)
        self.train_min = sum(
            self._train_only(s.get("user_id"), s) * (e["end"] - e["start"])
            for e, s in self.p.refs
            if s["status"] in ("ok", "over_hours")
        )
        for e, s in self.p.refs:
            v = self.prefs.of(_who(s), _d(e["date"]))
            self.n_avoid += v < 0
            self.n_prefer += v > 0
        self.log: list[tuple[dict, dict, dict]] = []
        # Nearby selection: movable slots by role, and by role and day.
        self.by_role: dict[str, list[int]] = defaultdict(list)
        self.by_role_day: dict[tuple[str, date], list[int]] = defaultdict(list)
        for i, (e, s) in enumerate(self.slots):
            self.by_role[s["role"]].append(i)
            self.by_role_day[(s["role"], _d(e["date"]))].append(i)
        self.followable = [
            i for i, (_, s) in enumerate(self.slots) if self.pairs_of.get(id(s))
        ]

    def _chains(self) -> None:
        """Pairs of slots that continue a daily routine (day before → day after)."""
        groups: dict[tuple, dict[date, list[tuple[dict, dict]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for e, s in self.p.refs:
            k = _chain_key(e, s)
            if k is not None:
                groups[k][_d(e["date"])].append((e, s))
        self.pairs: list[tuple[dict, dict]] = []
        self.pairs_of: dict[int, list[tuple[dict, dict]]] = defaultdict(list)
        for by_day in groups.values():
            days = sorted(by_day)
            for d0, d1 in zip(days, days[1:], strict=False):
                if (d1 - d0).days > CONTINUITY_GAP_DAYS:
                    continue
                a = sorted(by_day[d0], key=lambda r: (r[0]["start"], r[0]["key"]))
                b = sorted(by_day[d1], key=lambda r: (r[0]["start"], r[0]["key"]))
                for (_, x), (_, y) in zip(a, b, strict=False):
                    self.pairs.append((x, y))
                    self.pairs_of[id(x)].append((x, y))
                    self.pairs_of[id(y)].append((x, y))

    @staticmethod
    def _broken(x: dict, y: dict) -> int:
        a, b = _who(x), _who(y)
        return int(bool(a and b and a != b))

    def _local(self, e: dict, s: dict) -> tuple[int, int, int]:
        """This slot's share of the continuity and preference counts."""
        br = sum(self._broken(a, b) for a, b in self.pairs_of.get(id(s), ()))
        v = self.prefs.of(_who(s), _d(e["date"]))
        return br, int(v < 0), int(v > 0)

    def _is_changed(self, s: dict) -> bool:
        return (
            s["key"] in self.baseline
            and (s.get("user_id") if s["status"] in ("ok", "over_hours") else None)
            != self.baseline[s["key"]]
        )

    # ── score ───────────────────────────────────────────────────────────────

    def fairness(self) -> int:
        return self.n * self.Q - self.S * self.S

    def changed(self) -> int:
        return self.n_changed

    def soft_cost(self) -> int:
        return (
            self.wf * self.fairness()
            + self.w_dis * self.n_changed
            + self.w_cont * self.n_breaks
            + self.w_avoid * self.n_avoid
            - self.w_pref * self.n_prefer
            + self.w_cons * self.cons_min
            + self.w_train * self.train_min
        )

    def score(self) -> tuple[int, int, int]:
        return (0, -self.n_gaps, -self.soft_cost())

    def hours2(self, cost: int) -> float:
        """A soft cost in squared hours of workload spread (what the page shows)."""
        return round(cost / (100 * self.n * self.n * 3600), 1)

    # ── moves (feasible only) ───────────────────────────────────────────────

    def can_take(self, uid: str, e: dict, s: dict, leaving: list[dict]) -> bool:
        """Can ``uid`` take slot ``s`` if they leave the slots in ``leaving``?"""
        p = self.p.people[uid]
        if self.p.on_event(uid, e, s):
            return False
        busy = [
            (x, y)
            for x, y in self.p.by_user_day.get((uid, _d(e["date"])), [])
            if y is not s and all(y is not z for z in leaving)
        ]
        if any(x["start"] < e["end"] and e["start"] < x["end"] for x, _ in busy):
            return False
        d = _d(e["date"])
        work = sum(b.end - b.start for b in p.busy if b.date == d and b.counts_as_work)
        work += sum(x["end"] - x["start"] for x, _ in busy)
        if work + (e["end"] - e["start"]) > p.max_daily_minutes:
            return False
        return self.p.week_ok(
            p, e, [s] + list(leaving)
        )  # HR's weekly hours (owner, 2026-11-26)

    def _train_only(self, uid: str | None, s: dict) -> bool:
        """Is ``uid`` on slot ``s`` only through HR approval to train (not competent to perform)?"""
        p = self.p.people.get(uid) if uid else None
        r = self.p.roles.get(s["role"])
        return bool(p and r and r.skill_id and r.skill_id in p.train_only)

    def _add_load(self, uid: str, minutes: int) -> None:
        old = self.load.get(uid, 0)
        self.load[uid] = old + minutes
        if uid in self.last_resort:
            self.cons_min += minutes
            return
        self.S += minutes
        self.Q += (old + minutes) ** 2 - old**2

    def _set(self, e: dict, s: dict, uid: str | None, record: bool = True) -> None:
        if record:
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
        dur = e["end"] - e["start"]
        old = s.get("user_id") if s["status"] in ("ok", "over_hours") else None
        was_gap, was_changed = s["status"] == "gap", self._is_changed(s)
        br0, av0, pr0 = self._local(e, s)
        if old:
            self._add_load(old, -dur)
            self.train_min -= self._train_only(old, s) * dur
        self.p.set(e, s, self.p.people[uid] if uid else None)
        self.p.log.clear()  # this pass keeps its own undo log
        if uid:
            self._add_load(uid, dur)
            self.train_min += self._train_only(uid, s) * dur
        self.n_gaps += (s["status"] == "gap") - was_gap
        self.n_changed += self._is_changed(s) - was_changed
        br1, av1, pr1 = self._local(e, s)
        self.n_breaks += br1 - br0
        self.n_avoid += av1 - av0
        self.n_prefer += pr1 - pr0

    def change(self, i: int, uid: str):
        e, s = self.slots[i]
        if s.get("user_id") == uid or not self.can_take(uid, e, s, []):
            return None
        mark = len(self.log)
        self._set(e, s, uid)
        return mark

    def swap(self, i: int, j: int):
        (e1, s1), (e2, s2) = self.slots[i], self.slots[j]
        a, b = s1.get("user_id"), s2.get("user_id")
        if (
            not a
            or not b
            or a == b
            or e1 is e2
            or s1["status"] != "ok"
            or s2["status"] != "ok"
        ):
            return None
        if b not in self.domain[id(s1)] or a not in self.domain[id(s2)]:
            return None
        if not (self.can_take(b, e1, s1, [s2]) and self.can_take(a, e2, s2, [s1])):
            return None
        mark = len(self.log)
        self._set(e1, s1, None)
        self._set(e2, s2, None)
        self._set(e1, s1, b)
        self._set(e2, s2, a)
        if not (
            self._ok(b, e1) and self._ok(a, e2)
        ):  # a clash only visible once both moved
            self.undo(mark)
            return None
        return mark

    def nearby(self, i: int, rnd: random.Random) -> int:
        """A swap partner: mostly the same role on the same day, else the same role, rarely any slot."""
        e, s = self.slots[i]
        r = rnd.random()
        if r < 0.5:
            same = self.by_role_day.get((s["role"], _d(e["date"])))
            if same and len(same) > 1:
                return rnd.choice(same)
        if r < 0.95:
            return rnd.choice(self.by_role[s["role"]])
        return rnd.randrange(len(self.slots))

    def follow(self, i: int, rnd: random.Random):
        """Give a routine slot to whoever has it the day before or after."""
        e, s = self.slots[i]
        others = [_who(y if x is s else x) for x, y in self.pairs_of[id(s)]]
        others = [u for u in others if u and u != _who(s) and u in self.domain[id(s)]]
        if not others:
            return None
        return self.change(i, rnd.choice(others))

    def _ok(self, uid: str, e: dict) -> bool:
        day = self.p.by_user_day.get((uid, _d(e["date"])), [])
        return (
            sum(1 for x, _ in day if x["start"] < e["end"] and e["start"] < x["end"])
            <= 1
        )

    def undo(self, mark: int) -> None:
        while len(self.log) > mark:
            e, s, before = self.log.pop()
            prev = (
                before.get("user_id")
                if before.get("status") in ("ok", "over_hours")
                else None
            )
            self._set(e, s, prev, record=False)
            s.update({k: v for k, v in before.items() if k != "swapped"})
            if before.get("swapped") is None:
                s.pop("swapped", None)
            else:
                s["swapped"] = before["swapped"]

    # ── search ──────────────────────────────────────────────────────────────

    def run(self, steps: int, seed: int) -> dict[str, Any]:
        rnd = random.Random(seed)
        if not self.slots:
            return {"steps": 0, "improved": False}
        start = self.score()
        cur, best = start, start
        start_state = {
            id(s): (
                s.get("user_id"),
                s.get("name"),
                s["status"],
                s.get("reason"),
                s.get("swapped"),
            )
            for _, s in self.slots
        }
        best_state = {
            id(s): (
                s.get("user_id"),
                s.get("name"),
                s["status"],
                s.get("reason"),
                s.get("swapped"),
            )
            for _, s in self.slots
        }
        late = [cur] * LATE_SIZE
        idx = list(range(len(self.slots)))
        for step in range(steps):
            r = rnd.random()
            if r < FOLLOW_SHARE and self.followable:
                mark = self.follow(rnd.choice(self.followable), rnd)
            elif r < FOLLOW_SHARE + CHANGE_SHARE:
                i = rnd.choice(idx)
                dom = self.domain[id(self.slots[i][1])]
                if not dom:
                    continue
                mark = self.change(i, rnd.choice(dom))
            else:
                i = rnd.choice(idx)
                mark = self.swap(i, self.nearby(i, rnd))
            if mark is None:
                continue
            new = self.score()
            if new >= cur or new >= late[step % LATE_SIZE]:
                cur = new
                if new > best:
                    best = new
                    best_state = {
                        id(s): (
                            s.get("user_id"),
                            s.get("name"),
                            s["status"],
                            s.get("reason"),
                            s.get("swapped"),
                        )
                        for _, s in self.slots
                    }
            else:
                self.undo(mark)
            self.log.clear()
            late[step % LATE_SIZE] = cur
        # Go back to the best plan found.
        for e, s in self.slots:
            uid, name, st, reason, swapped = best_state[id(s)]
            if s.get("user_id") != uid or s["status"] != st:
                self._set(e, s, uid if st in ("ok", "over_hours") else None)
            s.update(name=name, reason=reason)
            if swapped:
                s["swapped"] = True
        self.log.clear()
        reverted = self._undo_needless(start_state)
        return {
            "steps": steps,
            "improved": self.score() > start,
            "start": start,
            "best": self.score(),
            "reverted": reverted,
        }

    def _undo_needless(self, start_state: dict[int, tuple]) -> int:
        """Moves the search made on the way that don't help the final score are put back, so people
        are only moved when it pays (fewer changes for them, and a stable plan when planned again)."""
        reverted = 0
        for _ in range(3):
            changed_any = False
            for e, s in self.slots:
                uid, name, st, reason, swapped = start_state[id(s)]
                now = s.get("user_id") if s["status"] in ("ok", "over_hours") else None
                was = uid if st in ("ok", "over_hours") else None
                if now == was:
                    continue
                before = self.score()
                mark = len(self.log)
                if was is not None:
                    holder = next(
                        (
                            (x, y)
                            for x, y in self.p.by_user_day.get((was, _d(e["date"])), [])
                            if y is not s
                            and x["start"] < e["end"]
                            and e["start"] < x["end"]
                        ),
                        None,
                    )
                    if holder is not None or not self.can_take(was, e, s, []):
                        continue
                self._set(e, s, was)
                if self.score() >= before:
                    s.update(name=name, reason=reason)
                    if not swapped:
                        s.pop("swapped", None)
                    reverted += 1
                    changed_any = True
                else:
                    self.undo(mark)
                self.log.clear()
            if not changed_any:
                break
        return reverted


def improve(
    result: dict,
    people: list[resources.PersonInfo],
    roles: dict,
    declined: dict,
    locked: dict[str, set[str]],
    baseline: dict[str, str] | None,
    seed: int,
    steps: int | None = None,
    weights: dict[str, float] | None = None,
    prefs: Prefs | None = None,
) -> dict[str, Any]:
    """Improve the people assigned in ``result`` (in place) and add a score analysis to it."""
    opt = _Opt(result, people, roles, declined, locked, baseline, weights, prefs)
    n = len(opt.slots)
    stats = opt.run(steps if steps is not None else min(60_000, 40 * n), seed)
    _refresh(result, opt)
    result["score"] = analysis(result, opt, stats)
    return result


def rank_for_slot(
    result: dict,
    people: list[resources.PersonInfo],
    roles: dict,
    declined: dict,
    slot_key: str,
    uids: list[str],
    weights: dict[str, float] | None = None,
    prefs: Prefs | None = None,
) -> dict[str, dict[str, Any]]:
    """For one slot, what putting each person on it does to the plan (best first by score).
    Works on a copy; ``result`` is not changed."""
    opt = _Opt(copy.deepcopy(result), people, roles, declined, {}, None, weights, prefs)
    ref = next(((e, s) for e, s in opt.p.refs if s["key"] == slot_key), None)
    if ref is None:
        return {}
    e, s = ref
    d = _d(e["date"])
    mean = (opt.S / opt.n) if opt.n else 0
    out: dict[str, dict[str, Any]] = {}
    for uid in uids:
        if uid not in opt.p.people:
            continue
        mark = len(opt.log)
        opt._set(e, s, None)
        opt._set(e, s, uid)
        notes = []
        same = sum(
            1 for x, y in opt.pairs_of.get(id(s), ()) if _who(y if x is s else x) == uid
        )
        if same:
            notes.append("Does this routine the day before or after")
        pv = opt.prefs.of(uid, d)
        if pv > 0:
            notes.append(
                f"Prefers {d:%A}s"
                if not any(day == d for _, _, day in opt.prefs.rows.get(uid, ()))
                else "Prefers this day"
            )
        elif pv < 0:
            notes.append("Asked to avoid this day")
        h = opt.load.get(uid, 0) / 60
        notes.append(
            f"{h:.0f} h on this study with it (team average {mean / 60:.0f} h)"
        )
        out[uid] = {
            "cost": opt.soft_cost(),
            "hours": round(h, 1),
            "same_routine": same,
            "preference": pv,
            "notes": notes,
        }
        opt.undo(mark)
        opt.log.clear()
    order = sorted(out, key=lambda u: (out[u]["cost"], u))
    for rank, u in enumerate(order, 1):
        out[u]["rank"] = rank
        out[u]["best"] = rank == 1
    return out


def _refresh(result: dict, opt: _Opt) -> None:
    """Counts, workload and gap warnings after the people changed."""
    filled = {s["key"] for _, s in opt.p.refs if s["status"] != "gap"}
    result["warnings"] = [
        w
        for w in result.get("warnings", [])
        if not (w["key"].startswith("gap|") and w["key"][4:] in filled)
    ]
    slots = [s for e in result.get("events", []) for s in e.get("slots", [])]
    result["slot_counts"] = {
        k: sum(1 for s in slots if s["status"] == k)
        for k in ("ok", "gap", "held", "invalid", "over_hours")
    }
    tasks: dict[str, int] = defaultdict(int)
    for e in result.get("events", []):
        for s in e.get("slots", []):
            if s.get("user_id") and s["status"] in ("ok", "over_hours"):
                tasks[s["user_id"]] += 1
    result["workload"] = sorted(
        (
            {
                "user_id": u,
                "name": opt.p.people[u].name if u in opt.p.people else u,
                "hours": round(opt.load.get(u, 0) / 60, 1),
                "tasks": tasks[u],
            }
            for u in tasks
        ),
        key=lambda x: -x["hours"],
    )


def analysis(result: dict, opt: _Opt, stats: dict[str, Any]) -> dict[str, Any]:
    """Score analysis: each constraint, its cost and the cases behind it."""
    gaps = [(e, s) for e, s in opt.p.refs if s["status"] == "gap"]
    by_role: dict[str, list[str]] = defaultdict(list)
    for e, s in gaps:
        label = (
            f"{_d(e['date']):%a %d %b} {e['start'] // 60:02d}:{e['start'] % 60:02d} "
            f"{e['title'].split(' · ')[0]}"
        )
        if label not in by_role[s["role"]]:
            by_role[s["role"]].append(label)
    slots_by_role: dict[str, int] = defaultdict(int)
    for _, s in gaps:
        slots_by_role[s["role"]] += 1
    loads = {u: opt.load.get(u, 0) for u in opt.pool}
    names = {u: (opt.p.people[u].name if u in opt.p.people else u) for u in opt.pool}
    hours = sorted(
        ((names[u], round(m / 60, 1)) for u, m in loads.items()), key=lambda x: -x[1]
    )
    mean = sum(loads.values()) / len(loads) if loads else 0
    spread = (
        (sum((m - mean) ** 2 for m in loads.values()) / len(loads)) ** 0.5 / 60
        if loads
        else 0
    )
    changed = opt.changed()
    held = sum(1 for _, s in opt.p.refs if s["status"] == "held")
    invalid = sum(1 for _, s in opt.p.refs if s["status"] == "invalid")
    hard = held + invalid
    filled = [
        (e, x)
        for e, x in opt.p.refs
        if x["status"] in ("ok", "over_hours") and x.get("user_id")
    ]
    published = sum(
        1 for e, x in filled if x["user_id"] in opt.p.locked.get(e["key"], set())
    )
    by_hand = sum(
        1
        for e, x in filled
        if x.get("pinned") and x["user_id"] not in opt.p.locked.get(e["key"], set())
    )
    fixed_note = ""
    if published or by_hand:
        parts = (
            [f"{published} already in people's calendars"] if published else []
        ) + ([f"{by_hand} picked by hand"] if by_hand else [])
        fixed_note = (
            f" Of {len(filled)} filled slot(s), {' and '.join(parts)} stay as they are"
            + (
                "; the rest were free to move."
                if len(opt.slots)
                else ", so nothing was rebalanced automatically; change people task by task if needed."
            )
        )
    # Continuity: which routines change hands most.
    breaks: dict[str, int] = defaultdict(int)
    event_of = {id(s): e for e, s in opt.p.refs}
    for x, y in opt.pairs:
        if opt._broken(x, y):
            ev = event_of[id(y)]
            breaks[f"{ev['title'].split(' · ')[0]} ({y['role'].lower()})"] += 1
    worst = sorted(breaks.items(), key=lambda kv: -kv[1])
    # Preferences met and not met, per person.
    avoided: dict[str, int] = defaultdict(int)
    preferred: dict[str, int] = defaultdict(int)
    for e, x in opt.p.refs:
        v = opt.prefs.of(_who(x), _d(e["date"]))
        if v:
            nm = names.get(x["user_id"]) or (
                opt.p.people[x["user_id"]].name if x["user_id"] in opt.p.people else ""
            )
            (avoided if v < 0 else preferred)[nm] += 1
    w = opt.weights
    soft = -opt.hours2(opt.soft_cost())
    return {
        "hard": -hard,
        "medium": -len(gaps),
        "soft": soft,
        "text": f"{-hard}hard/{-len(gaps)}medium/{soft}soft",
        "weights": dict(w),
        "improved": bool(stats.get("improved")),
        "steps": stats.get("steps", 0),
        "fixed": {
            "published": published,
            "by_hand": by_hand,
            "movable": len(opt.slots),
        },
        "constraints": [
            {
                "name": "Rules broken by hand-made choices",
                "level": "hard",
                "count": hard,
                "explain": f"{held} held back (double booked), {invalid} not allowed. The planner never breaks a rule; "
                "these come from people picked by hand."
                if hard
                else "None.",
            },
            {
                "name": "Slots with nobody",
                "level": "medium",
                "count": len(gaps),
                "explain": "; ".join(
                    f"{role}: {slots_by_role[role]} slot(s) on {len(v)} task(s) "
                    f"({', '.join(v[:3])}{' …' if len(v) > 3 else ''})"
                    for role, v in sorted(by_role.items())
                )
                or "None.",
                "by_role": dict(slots_by_role),
            },
            {
                "name": "Workload fairness",
                "level": "soft",
                "count": len(loads),
                "explain": (
                    f"Hours on this study per person range from {hours[-1][1]} to {hours[0][1]} "
                    f"(average {round(mean / 60, 1)}, spread ±{round(spread, 1)} h). The planner keeps the busiest "
                    "person as un-busy as it can." + fixed_note
                )
                if hours
                else "No one assigned.",
                "hours": hours[:30],
            },
            {
                "name": "People changed against the saved plan",
                "level": "soft",
                "count": changed,
                "explain": (
                    f"{changed} slot(s) would get a different person than the saved plan; each change must cut "
                    f"the workload spread by at least {w['stability']:g} squared hours to be made."
                )
                if opt.baseline
                else "No saved plan to compare with.",
            },
            {
                "name": "Same person on daily routines",
                "level": "soft",
                "count": opt.n_breaks,
                "explain": (
                    (
                        f"{opt.n_breaks} of {len(opt.pairs)} day-to-day hand-overs go to a different person"
                        + (
                            f"; most: {', '.join(f'{k} {v}' for k, v in worst[:3])}."
                            if worst
                            else "."
                        )
                        + (
                            ""
                            if w["continuity"]
                            else " (Turned off in Planner settings.)"
                        )
                    )
                    if opt.pairs
                    else "No daily routines in this plan."
                ),
            },
            {
                "name": "Staff day preferences",
                "level": "soft",
                "count": opt.n_avoid,
                "explain": (
                    (
                        f"{opt.n_avoid} slot(s) on days people asked to avoid"
                        + (
                            f" ({', '.join(f'{k} {v}' for k, v in sorted(avoided.items()))})"
                            if avoided
                            else ""
                        )
                        + f"; {opt.n_prefer} on days they prefer."
                        + (
                            ""
                            if w["preferences"]
                            else " (Turned off in Planner settings.)"
                        )
                    )
                    if opt.prefs.rows
                    else "No day preferences entered (Planner settings)."
                ),
            },
            _consultant_constraint(opt),
            _train_only_constraint(opt),
        ],
    }


def _train_only_constraint(opt: _Opt) -> dict[str, Any]:
    """Slots given to someone approved only to train that work (owner, 2026-11-26): people
    competent to perform it come first; a trainer gets it when none of them is free."""
    n = sum(
        1
        for e, s in opt.p.refs
        if s["status"] in ("ok", "over_hours") and opt._train_only(s.get("user_id"), s)
    )
    return {
        "name": "Approved to train, not to perform",
        "level": "soft",
        "count": n,
        "explain": (
            f"{n} slot(s) went to someone HR approved to train that work but not as competent to "
            "perform it, because nobody competent to perform it was free."
        )
        if n
        else "Every filled slot has someone competent to perform the work.",
    }


def _consultant_constraint(opt: _Opt) -> dict[str, Any]:
    """Consultants used (owner, 2026-11-24): kept to work no trained employee is free for, which
    includes all work only a consultant is trained for."""
    people = [p for p in opt.p.people.values() if p.consultant]
    used = sorted(
        (
            (p.name, round(opt.load.get(p.user_id, 0) / 60, 1))
            for p in people
            if opt.load.get(p.user_id, 0)
        ),
        key=lambda x: -x[1],
    )
    if not people:
        return {
            "name": "Consultants",
            "level": "soft",
            "count": 0,
            "explain": "No consultants in HR.",
        }
    return {
        "name": "Consultants",
        "level": "soft",
        "count": len(used),
        "explain": (
            (
                "Booked: "
                + ", ".join(f"{n} {h} h" for n, h in used)
                + '. With "Employees first", a consultant gets a task when no trained employee is free '
                "for it, including all work only they are trained for."
            )
            if used
            else "No consultant needed: trained employees cover every filled slot."
        ),
    }
