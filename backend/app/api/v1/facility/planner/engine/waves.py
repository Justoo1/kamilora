"""Dosing in waves: the study's animals split into groups of animals started on different days.

A wave is a slice of the study: some animals of each animal set (cohort), group and sex, with its
own first dose and so its own delivery, study days and necropsy. Every wave takes animals from
every group, so each necropsy day has control and treated animals (the design isn't confounded
with calendar time).

* ``suggest``: builds waves for a target wave size and a limit on animals on site. Each animal
  set with an end day is cut into waves of about that size. Short-stay sets (e.g. TK) are
  spread across the waves in cage pairs. Waves are placed longest first, each on the earliest
  weekday where its dose day and every terminal day fall on working days, the necropsy suite's
  daily limit holds, and the on-site limit holds for its whole stay.
* ``schedule_waves``: dated tasks for a set of waves (each wave scheduled with its own Day 1).
  Task ids get the wave number, study-level work done once per day is kept once, and a design
  limit such as "3/sex/group" is shared across the waves.
* ``summary``: animals and cages on site per day, terminal work, and dates that need attention.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from .expand import SEX, Expander, Settings, Task, apply_moves, schedule, study_date
from .library import LIBRARY, Library
from .model import StudyModel

Counts = dict[str, dict[int, dict[str, int]]]  # cohort key -> group -> sex -> animals


@dataclass
class Wave:
    name: str
    first_dose: date
    counts: Counts = field(default_factory=dict)

    def n(self, cohort: str | None = None) -> int:
        return sum(
            v
            for c, gs in self.counts.items()
            if cohort is None or c == cohort
            for sx in gs.values()
            for v in sx.values()
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "first_dose": self.first_dose.isoformat(),
            "counts": {
                c: {str(g): dict(sx) for g, sx in gs.items()}
                for c, gs in self.counts.items()
            },
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Wave:
        return Wave(
            str(d.get("name") or "Wave"),
            date.fromisoformat(str(d["first_dose"])),
            {
                str(c): {
                    int(g): {sx: int(n) for sx, n in (v or {}).items() if sx in SEX}
                    for g, v in (gs or {}).items()
                }
                for c, gs in (d.get("counts") or {}).items()
            },
        )


class WaveError(ValueError):
    pass


def check(m: StudyModel, waves: list[Wave]) -> None:
    """Every animal of the design in exactly one wave."""
    if not waves:
        raise WaveError("Add at least one wave.")
    keys = {c.key for c in m.cohorts}
    for w in waves:
        unknown = set(w.counts) - keys
        if unknown:
            raise WaveError(
                f"{w.name}: no animal set called {', '.join(sorted(unknown))} in the study model."
            )
    for c in m.cohorts:
        for g in {*c.counts, *(g for w in waves for g in (w.counts.get(c.key) or {}))}:
            for sx in SEX:
                have = sum(
                    ((w.counts.get(c.key) or {}).get(g) or {}).get(sx, 0) for w in waves
                )
                if have != c.n(g, sx):
                    raise WaveError(
                        f"{c.label}, group {g} {'males' if sx == 'M' else 'females'}: the waves hold "
                        f"{have}, the study model has {c.n(g, sx)}."
                    )


def _sub_model(m: StudyModel, w: Wave) -> StudyModel:
    sub = copy.deepcopy(m)
    cohorts = []
    for c in sub.cohorts:
        counts = {
            g: {sx: n for sx, n in v.items() if n}
            for g, v in (w.counts.get(c.key) or {}).items()
        }
        counts = {g: v for g, v in counts.items() if v}
        if counts:
            c.counts = counts
            cohorts.append(c)
    sub.cohorts = cohorts
    return sub


def _available(m: StudyModel, p, cohort_counts) -> dict[tuple, int]:
    """Animals a procedure's selector can draw on, per (group, sex) or per group, ignoring days."""
    who = p.who
    real = [t for t in (who.cohorts or []) if t not in ("remaining", "assigned")]
    out: dict[tuple, int] = {}
    for c in m.cohorts:
        if real and not c.matches(real):
            continue
        if c.matches(who.exclude_cohorts):
            continue
        for g, sxs in (cohort_counts(c) or {}).items():
            if who.groups is not None and g not in who.groups:
                continue
            for sx, n in sxs.items():
                if who.sexes and sx not in who.sexes:
                    continue
                k = (g, sx) if who.n_per_sex_group else (g,)
                out[k] = out.get(k, 0) + n
    return out


def _shared_caps(m: StudyModel, waves: list[Wave]) -> list[dict[str, dict[tuple, int]]]:
    """Split each "N/sex/group" limit across the waves in proportion to the animals each has
    (largest remainder), so the waves together take what the design takes, not N per wave."""
    caps: list[dict[str, dict[tuple, int]]] = [{} for _ in waves]
    for p in m.procedures:
        cap = p.who.n_per_sex_group or p.who.n_per_group
        if not cap:
            continue
        full = _available(m, p, lambda c: c.counts)
        per_wave = [_available(m, p, lambda c, w=w: w.counts.get(c.key)) for w in waves]
        for k, total in full.items():
            want = min(cap, total)
            shares = [want * pw.get(k, 0) / total if total else 0 for pw in per_wave]
            got = [
                min(math.floor(x), per_wave[i].get(k, 0)) for i, x in enumerate(shares)
            ]
            order = sorted(
                range(len(waves)), key=lambda i: -(shares[i] - math.floor(shares[i]))
            )
            for i in order:
                if sum(got) >= want:
                    break
                if got[i] < per_wave[i].get(k, 0):
                    got[i] += 1
            for i, n in enumerate(got):
                caps[i].setdefault(p.id, {})[k] = n
    return caps


def schedule_waves(
    m: StudyModel,
    waves: list[Wave],
    settings: Settings | None = None,
    library: Library | None = None,
) -> list[Task]:
    check(m, waves)
    s = settings or Settings()
    caps = _shared_caps(m, waves)
    tasks: list[Task] = []
    for i, w in enumerate(waves, start=1):
        sub = _sub_model(m, w)
        ws = copy.copy(s)
        ws.moves, ws.caps = {}, caps[i - 1]
        for t in schedule(sub, w.first_dose, ws, library):
            t.uid, t.wave = f"w{i}:{t.uid}", i
            t.detail = f"{w.name}" + (f" · {t.detail}" if t.detail else "")
            tasks.append(t)
    tasks = _once(tasks)
    if s.moves:
        apply_moves(tasks, s.moves)
    tasks.sort(
        key=lambda t: (
            t.date,
            t.start or datetime.combine(t.date, time(23, 59)),
            t.kind,
            t.name,
        )
    )
    return tasks


def _once(tasks: list[Task]) -> list[Task]:
    """Study-level work (formulation, reports...) is done once a day for all waves on it; a
    report due after the study is due once, after the last wave."""
    out: list[Task] = []
    seen: dict[tuple, Task] = {}
    last_end: dict[str, Task] = {}
    for t in tasks:
        if t.kind == "milestone" and t.key not in ("arrival",) and not t.groups:  # noqa: SIM102
            if "(due date to confirm)" in t.name or t.key in (
                "report",
                "archiving",
                "histopathology",
            ):
                if t.key not in last_end or t.date > last_end[t.key].date:
                    last_end[t.key] = t
                continue
        if t.animals == 0 and t.kind != "milestone":
            k = (t.date, t.start, t.kind, t.key, t.procedure_id, t.name)
            if k in seen:
                continue
            seen[k] = t
        out.append(t)
    for t in last_end.values():
        t.detail = t.detail.split(" · ", 1)[1] if " · " in t.detail else ""
        t.wave = 0
        out.append(t)
    return out


# ── Building waves ────────────────────────────────────────────────────────────


def _ends(m: StudyModel, w: Wave) -> list[int]:
    return sorted(
        {c.end_day for c in m.cohorts if c.end_day is not None and w.n(c.key)}
    )


def _terminal_counts(m: StudyModel, w: Wave) -> dict[int, int]:
    out: dict[int, int] = {}
    for c in m.cohorts:
        if (
            c.end_day is not None
            and c.end_kind in ("necropsy", "euthanasia")
            and w.n(c.key)
        ):
            out[c.end_day] = out.get(c.end_day, 0) + w.n(c.key)
    return out


def suggest(
    m: StudyModel,
    *,
    per_wave: int,
    start: date,
    max_on_site: int | None = None,
    spread: set[str] | None = None,
    suite_per_day: int | None = 40,
    holidays: set[date] | None = None,
    settings: Settings | None = None,
    library: Library | None = None,
    per_cage: int = 2,
    search_days: int = 730,
) -> list[Wave]:
    """Waves of about ``per_wave`` animals. ``spread``: animal sets (e.g. TK) spread across the
    waves instead of getting waves of their own. ``max_on_site`` limits the animals of the
    other sets on site on any day."""
    if per_wave < 1:
        raise WaveError("Animals per wave must be at least 1.")
    holidays = holidays or set()
    spread = set(spread or ()) & {c.key for c in m.cohorts}
    ex = Expander(m, settings or Settings(), library or LIBRARY)
    groups = sorted({g for c in m.cohorts for g in c.counts})
    main = [c for c in m.cohorts if c.key not in spread and c.end_day is not None]
    no_end = [c for c in m.cohorts if c.key not in spread and c.end_day is None]
    if no_end:
        raise WaveError(
            f"{', '.join(c.label for c in no_end)} has no end day in the study model, so it can't be "
            "put in waves. Set its end day first (Study model tab), or spread it across the waves."
        )
    if not main:
        raise WaveError("No animal set with an end day to make waves from.")

    waves: list[Wave] = []
    for c in sorted(main, key=lambda c: (-(c.end_day or 0), c.key)):
        k = max(1, math.ceil(c.total() / per_wave))
        made = [Wave(f"{c.label}", start, {c.key: {}}) for _ in range(k)]
        pointer = 0  # leftovers go round the waves in turn, so the waves come out the same size
        for g in groups:
            for sx in SEX:
                base, extra = divmod(c.n(g, sx), k)
                for i in range(k):
                    n = base + (1 if (i - pointer) % k < extra else 0)
                    if n:
                        made[i].counts[c.key].setdefault(g, {})[sx] = n
                pointer = (pointer + extra) % k
        waves += made

    # Spread sets: same group and sex in cage pairs, groups interleaved, to the wave with fewest so far.
    units: list[tuple[str, int, str, int]] = []
    for c in m.cohorts:
        if c.key in spread:
            for g in groups:
                for sx in SEX:
                    n = c.n(g, sx)
                    while n > 0:
                        units.append((c.key, g, sx, min(per_cage, n)))
                        n -= per_cage
    units.sort(key=lambda u: (-u[3], groups.index(u[1]) % 2, u[1], u[2]))
    load = [0] * len(waves)
    for ck, g, sx, n in units:
        i = min(range(len(waves)), key=lambda j: (load[j], j))
        sxs = waves[i].counts.setdefault(ck, {}).setdefault(g, {})
        sxs[sx] = sxs.get(sx, 0) + n
        load[i] += n

    # Placement.
    main_keys = {c.key for c in main}
    on_site: dict[date, int] = {}
    suite: dict[date, int] = {}

    def working(d: date) -> bool:
        return d.weekday() < 5 and d not in holidays

    for w in sorted(waves, key=lambda w: (-max(_ends(m, w)), w.name)):
        n_main = sum(w.n(k) for k in main_keys)
        terminal = _terminal_counts(m, w)
        main_end = max(c.end_day for c in main if w.n(c.key))
        d = start
        for _ in range(search_days):
            if working(d):
                arrive = study_date(d, ex.arrival)
                leave = study_date(d, main_end)
                tdays = {study_date(d, e): n for e, n in terminal.items()}
                ok = all(working(x) for x in tdays) and all(
                    suite_per_day is None or suite.get(x, 0) + n <= suite_per_day
                    for x, n in tdays.items()
                )
                if ok and max_on_site is not None:
                    x = arrive
                    while x <= leave:
                        if on_site.get(x, 0) + n_main > max_on_site:
                            ok = False
                            break
                        x += timedelta(days=1)
                if ok:
                    break
            d += timedelta(days=1)
        else:
            raise WaveError(
                f"Couldn't place {w.name} within {search_days} days of {start:%d %b %Y}: raise the "
                "limit on animals on site or the necropsy suite's daily limit, or make waves smaller."
            )
        w.first_dose = d
        x = study_date(d, ex.arrival)
        while x <= study_date(d, main_end):
            on_site[x] = on_site.get(x, 0) + n_main
            x += timedelta(days=1)
        for e, n in terminal.items():
            suite[study_date(d, e)] = suite.get(study_date(d, e), 0) + n

    waves.sort(key=lambda w: (w.first_dose, -max(_ends(m, w)), w.name))
    for i, w in enumerate(waves, start=1):
        w.name = f"Wave {i} ({w.name})"
    return waves


# ── What a set of waves means for rooms and people ──────────────────────────


def summary(
    m: StudyModel,
    waves: list[Wave],
    tasks: list[Task] | None = None,
    *,
    spread: set[str] | None = None,
    settings: Settings | None = None,
    library: Library | None = None,
    holidays: set[date] | None = None,
    per_cage: int = 2,
) -> dict[str, Any]:
    """Animals and cages on site per day (split into the waves' own sets and the spread sets),
    terminal work per wave, and dates that need attention."""
    holidays = holidays or set()
    ex = Expander(m, settings or Settings(), library or LIBRARY)
    if spread is None:
        spread = {c.key for c in m.cohorts if c.kind in ("tk", "satellite")}
    ends = {c.key: c.end_day for c in m.cohorts}
    days: dict[date, dict[str, int]] = {}
    rows = []
    # Terminal work: everything done to a set's animals on its last day (bleeds, euthanasia or
    # necropsy, tissue collection).
    term_by_wave: dict[int, dict[str, float]] = {}
    end_dates = {
        (i, ck): study_date(w.first_dose, ends[ck])
        for i, w in enumerate(waves, start=1)
        for ck in w.counts
        if ends.get(ck) is not None
    }
    for t in tasks or []:
        if not t.wave:
            continue
        for ck in t.cohorts:
            if end_dates.get((t.wave, ck)) == t.date:
                part = "spread" if ck in spread else "main"
                term_by_wave.setdefault(t.wave, {"main": 0.0, "spread": 0.0})[part] += (
                    t.minutes
                )
                break
    for i, w in enumerate(waves, start=1):
        arrive = study_date(w.first_dose, ex.arrival)
        terminal = {}
        cages = {"main": 0, "spread": 0}
        for ck, gs in w.counts.items():
            part = "spread" if ck in spread else "main"
            for _g, sxs in gs.items():
                for _sx, n in sxs.items():
                    cages[part] += math.ceil(n / per_cage)
            end = ends.get(ck)
            if end is None:
                continue
            last = study_date(w.first_dose, end)
            terminal.setdefault(last, 0)
            terminal[last] += w.n(ck)
            n_set = w.n(ck)
            cg = sum(
                math.ceil(n / per_cage) for sxs in gs.values() for n in sxs.values()
            )
            x = arrive
            while x <= last:
                day = days.setdefault(
                    x, {"main": 0, "spread": 0, "main_cages": 0, "spread_cages": 0}
                )
                day[part] += n_set
                day[f"{part}_cages"] += cg
                x += timedelta(days=1)
        tw = term_by_wave.get(i, {})
        rows.append(
            {
                "wave": i,
                "name": w.name,
                "arrive": arrive,
                "first_dose": w.first_dose,
                "main": sum(w.n(k) for k in w.counts if k not in spread),
                "spread": sum(w.n(k) for k in w.counts if k in spread),
                "main_cages": cages["main"],
                "spread_cages": cages["spread"],
                "terminal_days": [
                    {
                        "date": d,
                        "animals": n,
                        "weekend": d.weekday() >= 5,
                        "holiday": d in holidays,
                    }
                    for d, n in sorted(terminal.items())
                ],
                "main_terminal_hours": round(tw.get("main", 0) / 60, 1),
                "spread_terminal_hours": round(tw.get("spread", 0) / 60, 1),
                "dose_on_weekend": w.first_dose.weekday() >= 5
                or w.first_dose in holidays,
            }
        )
    suite: dict[date, int] = {}
    for r in rows:
        for t in r["terminal_days"]:
            suite[t["date"]] = suite.get(t["date"], 0) + t["animals"]

    def peak(key: str) -> tuple[int, date | None]:
        if not days:
            return 0, None
        d = max(days, key=lambda x: days[x][key])
        return days[d][key], d

    pm, pm_day = peak("main")
    spread_cage_days = sum(v["spread_cages"] for v in days.values())
    return {
        "waves": rows,
        "main_peak": pm,
        "main_peak_day": pm_day,
        "main_peak_cages": peak("main_cages")[0],
        "spread_peak": peak("spread")[0],
        "spread_peak_cages": peak("spread_cages")[0],
        "spread_cage_days": spread_cage_days,
        "main_cage_days": sum(v["main_cages"] for v in days.values()),
        "all_peak": max((v["main"] + v["spread"] for v in days.values()), default=0),
        "suite_max": max(suite.values(), default=0),
        "first_arrival": min((r["arrive"] for r in rows), default=None),
        "last_end": max(
            (t["date"] for r in rows for t in r["terminal_days"]), default=None
        ),
        "weekend_terminal_days": sorted(
            {
                t["date"]
                for r in rows
                for t in r["terminal_days"]
                if t["weekend"] or t["holiday"]
            }
        ),
        "main_terminal_hours": round(sum(r["main_terminal_hours"] for r in rows), 1),
        "spread_terminal_hours": round(
            sum(r["spread_terminal_hours"] for r in rows), 1
        ),
        "spread": sorted(spread),
        "by_day": [{"date": d, **v} for d, v in sorted(days.items())],
    }


def peak_by_group(
    m: StudyModel,
    waves: list[Wave],
    settings: Settings | None = None,
    library: Library | None = None,
) -> dict[int, int]:
    """Animals of each group on site on the busiest day (for sizing housing)."""
    ex = Expander(m, settings or Settings(), library or LIBRARY)
    ends = {c.key: c.end_day for c in m.cohorts}
    days: dict[date, dict[int, int]] = {}
    for w in waves:
        arrive = study_date(w.first_dose, ex.arrival)
        for ck, gs in w.counts.items():
            end = ends.get(ck)
            last = (
                study_date(w.first_dose, end)
                if end is not None
                else max(
                    study_date(x.first_dose, e)
                    for x in waves
                    for e in ends.values()
                    if e is not None
                )
            )
            for g, sxs in gs.items():
                n = sum(sxs.values())
                x = arrive
                while x <= last:
                    days.setdefault(x, {})[g] = days.get(x, {}).get(g, 0) + n
                    x += timedelta(days=1)
    if not days:
        return {}
    busiest = max(days, key=lambda d: sum(days[d].values()))
    return days[busiest]
