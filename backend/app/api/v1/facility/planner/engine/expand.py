"""Study model → work: occurrences in study days, then dated tasks.

``occurrences`` works in study days only (no calendar), so the count checks
can use it before any dates are chosen. ``schedule`` maps the occurrences to
dates and clock times and adds dosing, formulation, diet changes, terminal
work, fasts and milestones.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from .library import LIBRARY, Library
from .model import Procedure, Rule, StudyModel

SEX = ("M", "F")
SPECIAL = ("remaining", "assigned")  # resolved per day, not cohort names
SAMPLING = ("blood_pk", "blood_ada", "blood_biomarker")
METHOD_LABEL = {
    "gavage": "oral gavage",
    "tablet": "tablet",
    "capsule": "capsule",
    "diet": "diet",
    "drinking_water": "drinking water",
    "iv_bolus": "IV bolus",
    "iv_infusion": "IV infusion",
    "sc": "subcutaneous",
    "im": "intramuscular",
    "ip": "intraperitoneal",
    "ia": "intra-articular",
    "dermal": "dermal",
    "intranasal": "intranasal",
    "ocular": "ocular",
    "intrathecal": "intrathecal",
    "other": "",
}


@dataclass
class _At:
    """One time a rule fires: day, AM/PM, hours after the dose, a window, a group,
    a set of cohort keys it is limited to, and hours added for the n-th dose of a day."""

    day: int
    slot: str = ""
    offset: float | None = None
    window: tuple = ()
    group: int | None = None
    cohorts: set | None = None
    shift: float = 0.0


@dataclass
class Settings:
    acclimation_days: int | None = None  # None = the species' default
    pretest_day: int = -1  # pretest measurements/observations
    pretest_exam_day: int = (
        -7
    )  # pretest exams (ophthalmology, ECG) and clinical pathology
    near_end_offset: int = 3  # "near end of dosing" = last dose day - this
    am: time = time(8, 0)
    pm: time = time(15, 0)
    dose_time: time = time(9, 0)
    predose_minutes: int = 30  # a pre-dose sample/measurement this long before the dose
    dose_interval_h: float = 6  # hours between doses when a design doses more than once a day and gives no interval
    weekly_from_first_dose: bool = True
    # Tasks moved by hand: {task uid: {"days": n, "minutes": n}}. Applied after the
    # schedule is worked out; the task keeps its uid, so people and calendar entries follow it.
    moves: dict[str, dict[str, int]] = field(default_factory=dict)
    # Per-procedure limits that replace "3/sex/group" inside one dosing wave (set by waves.py, so a
    # design's limit is shared across the waves instead of applied in full to each).
    caps: dict[str, dict[tuple, int]] = field(default_factory=dict)


@dataclass
class Occ:
    proc: str  # procedure id
    key: str
    day: int  # study day (the dose day for dose-relative times; see roll)
    slot: str = ""  # AM | PM | ""
    offset_h: float | None = None  # hours after the dose (negative = before)
    window: list[float] = field(default_factory=list)
    group: int | None = None
    cohort: str | None = None
    sex: str | None = None
    animals: int = 0
    rule: int = 0
    label: str = ""  # e.g. "end of infusion", "0.5 h after end of infusion"

    @property
    def actual_day(self) -> int:
        """The study day it happens, with time points past 24 h rolled over."""
        if self.offset_h is None or self.offset_h < 24:
            return self.day
        return _add_days(self.day, int(self.offset_h // 24))


def _add_days(day: int, n: int) -> int:
    """Study days skip 0: Day -1 + 1 = Day 1."""
    d = day + n
    if day < 0 <= d or (day > 0 and d <= 0):
        d += 1 if n > 0 else -1
    return d


def _range(a: int, b: int) -> list[int]:
    return [d for d in range(a, b + 1) if d != 0]


class Expander:
    def __init__(
        self,
        m: StudyModel,
        settings: Settings | None = None,
        library: Library | None = None,
    ):
        self.m = m
        self.s = settings or Settings()
        self.lib = library or LIBRARY
        sp = self.lib.species_entry(m.species.name)
        self.acclimation = (
            self.s.acclimation_days
            if self.s.acclimation_days is not None
            else (sp.acclimation_days if sp else 7)
        )
        self.arrival = -self.acclimation if self.acclimation else 1
        earliest = min(
            [
                d
                for p in m.procedures
                for r in p.rules
                if r.kind == "days"
                for d in r.days
                if d < 0
            ],
            default=0,
        )
        if earliest and self.acclimation and earliest <= self.arrival + 1:
            self.arrival = _add_days(
                earliest, -self.acclimation
            )  # animals acclimate before e.g. catheter surgery
        surgery = [
            d
            for p in m.procedures
            if p.key == "catheter_surgery"
            for r in p.rules
            for d in r.days
        ]
        self.surgery_day = min(surgery) if surgery else None
        self.last_dose = m.last_dose_day() or 1
        self.last_treatment = m.last_treatment_day() or self.last_dose
        self._collection_days: set[int] | None = None

    # ── animals ──
    def cells(
        self,
        p: Procedure,
        day: int,
        rule: Rule | None = None,
        only: set[str] | None = None,
    ):
        """(group, cohort key, sex, animals) the procedure covers on this day."""
        m, who = self.m, p.who
        groups = [
            g.number for g in m.groups if who.groups is None or g.number in who.groups
        ]
        if m.shared_animals and (
            rule is None
            or rule.kind not in ("each_dose",)
            and not (rule.kind == "days" and rule.timepoints)
        ):
            groups = groups[:1]  # the same animals: count them once
        real = [tok for tok in (who.cohorts or []) if tok not in SPECIAL]
        for c in m.cohorts:
            if only is not None and c.key not in only:
                continue
            if real and not c.matches(real):
                continue
            if c.matches(who.exclude_cohorts):
                continue
            if c.end_day is not None and day > c.end_day:
                continue
            if day < self.arrival:
                continue
            if (
                rule is not None
                and rule.kind in ("daily",)
                and p.details.get("weigh_in_out")
                and c.end_day
                and day >= c.end_day
            ):
                continue  # the last weigh-in would be weighed out after the animals have gone
            for g in groups:
                start = m.group_start(g)
                if start > 1:
                    if day < _add_days(
                        start, -self.acclimation if self.acclimation else 0
                    ):
                        continue
                    if rule is not None and rule.kind == "daily" and day < start:
                        e = self.lib.by_key.get(p.key)
                        if not (e and e.scope == "arrival"):
                            continue
                for sx in SEX:
                    if who.sexes and sx not in who.sexes:
                        continue
                    n = c.n(g, sx)
                    if not n:
                        continue
                    yield g, c.key, sx, n

    def _limit(self, p: Procedure, cells: list[tuple]) -> list[tuple]:
        """Apply "3/sex/group" or "3 animals per group" across the cohorts selected."""
        who = p.who
        if not (who.n_per_group or who.n_per_sex_group):
            return cells
        out, taken = [], {}
        for g, c, sx, n in cells:
            k = (g, sx) if who.n_per_sex_group else (g,)
            cap = (self.s.caps.get(p.id) or {}).get(
                k, who.n_per_sex_group or who.n_per_group
            )
            left = cap - taken.get(k, 0)
            if left <= 0:
                continue
            use = min(n, left)
            taken[k] = taken.get(k, 0) + use
            out.append((g, c, sx, use))
        return out

    # ── rules → days ──
    def dose_days(self, group: int | None) -> list[int]:
        if group is None:
            return sorted(
                {d for g in self.m.groups for d in self.m.dose_days(g.number)}
            )
        return self.m.dose_days(group)

    def cohort_end(self) -> int:
        return (
            max((c.end_day or self.last_treatment) for c in self.m.cohorts)
            if self.m.cohorts
            else self.last_treatment
        )

    def pretest_day(self, p: Procedure) -> int:
        e = self.lib.by_key.get(p.key)
        if e and e.category in ("exam", "lab"):
            return (
                max(self.arrival, self.s.pretest_exam_day) if self.acclimation else -1
            )
        return self.s.pretest_day

    def collection_days(self) -> set[int]:
        if self._collection_days is None:
            self._collection_days = set()
            for p in self.m.procedures:
                if p.key in SAMPLING:
                    self._collection_days |= {
                        o.actual_day for o in self.for_procedure(p, collections=False)
                    }
        return self._collection_days

    def for_procedure(self, p: Procedure, collections: bool = True) -> list[Occ]:
        out: list[Occ] = []
        e = self.lib.by_key.get(p.key)
        tp_by_group = p.details.get("timepoint_counts") or {}
        first_dose = min(self.dose_days(None) or [1])
        for ri, r in enumerate(p.rules):
            for at in self._rule_days(p, r, collections):
                day = at.day
                if (
                    e is not None
                    and e.within == "dosing"
                    and not (first_dose <= day <= self.last_dose)
                ):
                    continue
                cells = list(self.cells(p, day, r, at.cohorts))
                if at.group is not None:
                    cells = [c for c in cells if c[0] == at.group]
                if r.kind in (
                    "necropsy",
                    "end",
                ):  # only the animals whose last day it is
                    cells = [
                        c
                        for c in cells
                        if (self.m.cohort(c[1]) and self.m.cohort(c[1]).end_day == day)
                    ]
                if r.phase in ("recovery", "dosing", "pretest"):
                    cells = [
                        c for c in cells if self._in_phase(r.phase, c[1], c[0], day)
                    ]
                cells = self._limit(p, cells)
                slot_by_group = p.details.get("slot_by_group") or {}
                for g, c, sx, n in cells:
                    sl = at.slot or (
                        slot_by_group.get(g) or slot_by_group.get(str(g)) or ""
                    )
                    offsets = [at.offset]
                    labels: list[str] = []
                    if at.offset is None and r.timepoints:
                        offsets = [
                            self.tp_offset(x, r, g) + at.shift for x in r.timepoints
                        ]
                        if r.anchor == "end" or any(
                            x in ("eoi", "mid") for x in r.timepoints
                        ):
                            labels = [_tp_label(x, r.anchor) for x in r.timepoints]
                    elif (
                        at.offset is None
                        and tp_by_group
                        and r.kind in ("days", "each_dose")
                    ):
                        k = tp_by_group.get(str(g), tp_by_group.get("all"))
                        hours = p.details.get("timepoint_hours") or {}
                        hs = hours.get(str(g), hours.get("all"))
                        if (
                            hs
                        ):  # how many, not when: the planned times (owner's spacing)
                            offsets = [self.tp_offset(x, r, g) + at.shift for x in hs]
                        elif k:  # the number of time points is known, their times are not (a decision)
                            for i in range(int(k)):
                                out.append(
                                    Occ(
                                        p.id,
                                        p.key,
                                        day,
                                        f"TP{i + 1}/{int(k)}",
                                        None,
                                        [],
                                        g,
                                        c,
                                        sx,
                                        n,
                                        ri,
                                    )
                                )
                            continue
                    elif at.offset is not None:
                        offsets = [at.offset + at.shift]
                    for i, off in enumerate(offsets):
                        out.append(
                            Occ(
                                p.id,
                                p.key,
                                day,
                                sl,
                                off,
                                list(at.window),
                                g,
                                c,
                                sx,
                                n,
                                ri,
                                labels[i] if i < len(labels) else "",
                            )
                        )
        return out

    def infusion_hours(self, group: int | None) -> float:
        """How long one infusion lasts for this group (0 when not infused or continuous)."""
        reg = self.m.regimen_for(group) if group is not None else None
        inf = reg.infusion if reg else None
        if inf is None or inf.continuous or inf.duration_h is None:
            return 0.0
        return float(inf.duration_h)

    def tp_offset(self, x, r: Rule, group: int | None) -> float:
        """Hours after the start of dosing for a time point: "pre", "eoi" (end of
        infusion), "mid" (mid-infusion), or hours (after the end of infusion when
        the rule says so)."""
        dur = self.infusion_hours(group)
        if x == "pre":
            return -self.s.predose_minutes / 60
        if x == "eoi":
            return dur
        if x == "mid":
            return dur / 2
        return float(x) + (dur if r.anchor == "end" else 0.0)

    def _in_phase(self, phase: str, cohort_key: str, group: int, day: int) -> bool:
        c = self.m.cohort(cohort_key)
        last = self.m.cohort_last_dose(c, group) if c else self.last_dose
        last = last or self.last_dose
        if phase == "pretest":
            return day < self.m.group_start(group)
        return day > last if phase == "recovery" else day <= last

    def _resolve(self, tokens: list[str], day: int) -> set[str] | None:
        """Cohort keys for a per-day note: "all animals", "assigned animals" (the
        animals ending next, e.g. the interim ones), "13 weeks test systems only"."""
        from .selectors import parse_selector

        keys: set[str] = set()
        for text in tokens:
            t = text.lower()
            if re.search(r"\ball\b", t) and not re.search(r"remaining|other", t):
                return None
            sel, _ = parse_selector(text, None, None, loose=True)
            toks = [x for x in (sel.cohorts or []) if x not in SPECIAL]
            if toks:
                keys |= {c.key for c in self.m.cohorts if c.matches(toks)}
            elif "assigned" in t:
                ending = sorted(
                    {
                        c.end_day
                        for c in self.m.cohorts
                        if c.end_day and c.end_day >= day
                    }
                )
                if (
                    len(ending) > 1
                ):  # the set that ends next; the last-ending ones carry on
                    keys |= {c.key for c in self.m.cohorts if c.end_day == ending[0]}
        return keys or None

    def _rule_days(self, p: Procedure, r: Rule, collections: bool) -> list[_At]:
        m, s = self.m, self.s
        end = self.cohort_end()
        slots = r.slots or [""]
        pre = -s.predose_minutes / 60
        out: list[_At] = []
        if r.kind == "daily":
            e = self.lib.by_key.get(p.key)
            start = (
                self.arrival
                if (e and e.scope == "arrival") or r.start == "arrival"
                else 1
            )
            skip = (
                self.collection_days()
                if (r.except_collection_days and collections)
                else set()
            )
            for d in _range(start, end):
                if d not in skip:
                    out += [_At(d, sl) for sl in slots]
        elif r.kind == "days":
            rel = pre if r.relation == "predose" else None
            for d in r.days:
                who = self._resolve(r.day_who[d], d) if d in r.day_who else None
                out += [_At(d, sl, rel, tuple(r.window), cohorts=who) for sl in slots]
        elif r.kind == "each_dose":
            reg_per_day = {
                g.number: (
                    m.regimen_for(g.number).per_day if m.regimen_for(g.number) else 1
                )
                for g in m.groups
            }
            for g in m.groups:
                reg = m.regimen_for(g.number)
                interval = (
                    reg.interval_h if reg and reg.interval_h else s.dose_interval_h
                )
                doses = range(reg_per_day[g.number]) if r.every_dose else range(1)
                for d in m.dose_days(g.number):
                    dosed = {
                        c.key
                        for c in m.cohorts
                        if (m.cohort_last_dose(c, g.number) or 0) >= d
                    }
                    if not dosed:
                        continue
                    if r.relation == "predose":
                        off = pre
                    elif r.window:
                        off = r.window[0]
                    else:
                        off = (
                            None
                            if r.timepoints
                            else (
                                float(p.details.get("post_dose_h", 0.5))
                                if r.relation == "postdose"
                                else None
                            )
                        )
                    for i in doses:
                        out.append(
                            _At(
                                d,
                                "",
                                off,
                                tuple(r.window),
                                g.number,
                                dosed,
                                i * interval,
                            )
                        )
        elif r.kind == "pretest":
            starts: dict[int, list[int]] = {}
            for g in m.groups:
                if p.who.groups is None or g.number in p.who.groups:
                    starts.setdefault(m.group_start(g.number), []).append(g.number)
            if len(starts) <= 1:
                out.append(
                    _At(
                        _add_days(
                            next(iter(starts), 1),
                            self.pretest_day(p) - (0 if self.pretest_day(p) < 0 else 1),
                        )
                        if next(iter(starts), 1) != 1
                        else self.pretest_day(p)
                    )
                )
            else:
                for start, gs in sorted(starts.items()):
                    day = (
                        self.pretest_day(p)
                        if start == 1
                        else _add_days(start, self.pretest_day(p))
                    )
                    out += [_At(day, group=gn) for gn in gs]
        elif r.kind == "weekly":
            first = 8 if r.start == "after" else 1
            out += [_At(d) for d in range(first, end + 1, 7)]
        elif r.kind == "every":
            first = 1
            if r.phase == "pretest":
                first = self.arrival
                if p.key == "catheter_patency" and self.surgery_day is not None:
                    first = _add_days(
                        self.surgery_day, 1
                    )  # catheters exist from surgery
            out += [_At(d) for d in _range(first, end)[:: max(1, r.every_n or 1)]]
        elif r.kind == "weeks":
            off = (
                float(p.details.get("post_dose_h", 2))
                if p.details.get("around_cmax")
                else None
            )
            for w in r.weeks:
                restrict = (
                    self._resolve(r.day_who[w], 7 * w) if w in r.day_who else None
                )
                by_day: dict[int, set[str]] = {}
                for c in m.cohorts:
                    if restrict is not None and c.key not in restrict:
                        continue
                    if c.end_day is not None and c.end_day <= 7 * (w - 1):
                        continue  # gone before that week
                    last = m.cohort_last_dose(c) or 7 * w
                    day = (
                        min(7 * w, last)
                        if last >= 7 * (w - 1) + 1
                        else min(7 * w, (c.end_day or 7 * w + 1) - 1)
                    )
                    by_day.setdefault(day, set()).add(c.key)
                out += [
                    _At(d, "", off, cohorts=keys) for d, keys in sorted(by_day.items())
                ]
        elif r.kind == "preparations":
            preps = sorted(
                {
                    o.day
                    for q in m.procedures
                    if q.key == "formulation_prep"
                    for o in self.for_procedure(q)
                }
            )
            if preps:
                pick = {
                    "first": preps[0],
                    "mid": preps[(len(preps) - 1) // 2],
                    "last": preps[-1],
                }
                out += [_At(d) for d in sorted({pick[w] for w in r.which if w in pick})]
        elif r.kind == "near_end_dosing":
            if p.key == "formulation_sampling":
                out.append(_At(self._final_week_prep_day()))
            else:
                off = (
                    float(p.details.get("post_dose_h", 2))
                    if p.details.get("around_cmax")
                    else None
                )
                by_day: dict[int, set[str]] = {}
                for c in m.cohorts:
                    if c.kind in ("tk",) and not (
                        p.who.cohorts and c.matches(p.who.cohorts)
                    ):
                        pass
                    last = m.cohort_last_dose(c) or self.last_dose
                    explicit = [d for d in r.days if d <= last and d > last - 7]
                    day = explicit[0] if explicit else max(1, last - s.near_end_offset)
                    by_day.setdefault(day, set()).add(c.key)
                out += [
                    _At(d, "", off, cohorts=keys) for d, keys in sorted(by_day.items())
                ]
        elif r.kind == "necropsy":
            real = [tok for tok in (p.who.cohorts or []) if tok not in SPECIAL]
            for c in m.cohorts:
                if real and not c.matches(real):
                    continue
                if c.matches(p.who.exclude_cohorts):
                    continue
                if r.start == "primary" and c.kind in ("recovery",):
                    continue
                if c.end_kind in ("transfer", "none") or c.end_day is None:
                    continue
                out.append(_At(c.end_day))
            out = list({a.day: a for a in out}.values())
        elif r.kind == "end":
            out += [_At(d) for d in sorted({c.end_day for c in m.cohorts if c.end_day})]
        elif r.kind == "after_day":
            out.append(_At(self._after_collections(r.days[0] if r.days else None)))
        elif r.kind == "each_collection":
            if collections:
                seen = set()
                for q in m.procedures:
                    if q.key not in SAMPLING:
                        continue
                    for o in self.for_procedure(q, collections=False):
                        k = (o.day, o.offset_h, o.slot, o.group)
                        if k not in seen:
                            seen.add(k)
                            out.append(_At(o.day, o.slot, o.offset_h, group=o.group))
        elif r.kind == "once":
            out.append(_At(1, "", pre))
        return out

    def _after_collections(self, day: int | None) -> int:
        last = None
        for q in self.m.procedures:
            if q.key not in SAMPLING:
                continue
            for o in self.for_procedure(q, collections=False):
                if day is None or o.day == day:
                    last = max(last or o.actual_day, o.actual_day)
        return last or (day or self.last_dose)

    def _final_week_prep_day(self) -> int:
        preps = [
            o.day
            for q in self.m.procedures
            if q.key == "formulation_prep"
            for o in self.for_procedure(q)
        ]
        final = [d for d in preps if d > self.last_dose - 7]
        return min(final) if final else max(1, self.last_dose - 6)

    # ── public ──
    def occurrences(self) -> list[Occ]:
        out: list[Occ] = []
        for p in self.m.procedures:
            out += self.for_procedure(p)
        return out


def occurrences(m: StudyModel, settings: Settings | None = None) -> list[Occ]:
    return Expander(m, settings).occurrences()


def sample_count(m: StudyModel, p: Procedure, settings: Settings | None = None) -> int:
    """Samples a procedure produces: one per animal per collection."""
    return sum(o.animals for o in Expander(m, settings).for_procedure(p))


# ── dated tasks ─────────────────────────────────────────────────────────────


@dataclass
class Task:
    date: date
    day: int
    start: datetime | None
    kind: str  # procedure | dose | formulation | diet | terminal | prep | milestone
    key: str
    name: str
    groups: list[int]
    cohorts: list[str]
    animals: int
    minutes: float
    skill: str
    room: str
    detail: str = ""
    source: str = ""
    procedure_id: str = ""
    occupancy_min: float = (
        0  # how long the animals/equipment are tied up (e.g. a 1-hour infusion)
    )
    equipment: dict[str, int] = field(default_factory=dict)  # e.g. {"infusion pump": 6}
    # Stable identity: what the task is (procedure, groups, animal sets, study day, time point), not
    # when it falls. Moving the first dose or the dose time keeps it; see task_uids().
    uid: str = ""
    moved: str = ""  # "+1 day, -2 h" when moved by hand
    wave: int = 0  # dosing wave number (0 = the study isn't dosed in waves)
    # Clock minutes from the first to the last animal when that is longer than the work itself:
    # a post-dose sample is due a fixed time after EACH animal's dose, and the animals are dosed
    # one after another, so the bleeder is tied up until the last animal dosed has been sampled
    # (owner, 2026-11-26). 0 = the work's own length.
    span_min: float = 0

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["date"] = self.date.isoformat()
        d["start"] = self.start.isoformat(timespec="minutes") if self.start else None
        return d


def study_date(first_dose: date, day: int) -> date:
    return first_dose + timedelta(days=day - 1 if day > 0 else day)


def study_day(first_dose: date, d: date) -> int:
    """The study day of a date (Day 1 = first dose; no Day 0)."""
    delta = (d - first_dose).days
    return delta + 1 if delta >= 0 else delta


def schedule(
    m: StudyModel,
    first_dose: date | dict[int, date],
    settings: Settings | None = None,
    library: Library | None = None,
) -> list[Task]:
    """Dated tasks. ``first_dose``: one date, or per group (staggered starts)."""
    s = settings or Settings()
    lib = library or LIBRARY
    ex = Expander(m, s, lib)
    species = m.species.name

    def fd(group: int | None) -> date:
        if isinstance(first_dose, dict):
            if group is not None and group in first_dose:
                return first_dose[group]
            return min(first_dose.values())
        return first_dose

    def clock(day_date: date, slot: str, offset: float | None) -> datetime | None:
        if slot.startswith("TP"):
            return None
        if slot == "AM":
            return datetime.combine(day_date, s.am)
        if slot == "PM":
            return datetime.combine(day_date, s.pm)
        if offset is not None:
            return datetime.combine(day_date, s.dose_time) + timedelta(hours=offset)
        return None

    buckets: dict[tuple, dict[str, Any]] = {}

    def put(
        kind: str,
        key: str,
        name: str,
        day: int,
        group: int | None,
        start: datetime | None,
        cohort: str | None,
        animals: int,
        skill: str,
        room: str,
        minutes_each: float,
        setup: float,
        detail: str = "",
        source: str = "",
        pid: str = "",
        per: str = "animal",
        sex: str | None = None,
        occupancy: float = 0,
        equipment: dict[str, int] | None = None,
    ):
        dt = start.date() if start else study_date(fd(group), day)
        k = (kind, key, dt, start, detail, "" if kind == "prep" else pid)
        b = buckets.setdefault(
            k,
            {
                "day": day,
                "groups": set(),
                "cohorts": set(),
                "animals": 0,
                "name": name,
                "skill": skill,
                "room": room,
                "each": minutes_each,
                "setup": setup,
                "source": source,
                "per": per,
                "occupancy": 0.0,
                "equipment": {},
            },
        )
        b["occupancy"] = max(b["occupancy"], occupancy)
        for k, v in (equipment or {}).items():
            b["equipment"][k] = b["equipment"].get(k, 0) + v
        if group is not None:
            b["groups"].add(group)
            b.setdefault("by_group", {})[group] = (
                b.setdefault("by_group", {}).get(group, 0) + animals
            )
        if cohort:
            b["cohorts"].add(cohort)
        if kind == "prep":  # the same animals fast once, whatever it is for
            seen = b.setdefault("by_cell", {})
            cell = (group, cohort, sex)
            b["animals"] += max(0, animals - seen.get(cell, 0))
            seen[cell] = max(seen.get(cell, 0), animals)
        else:
            b["animals"] += animals
        return b

    # Procedures.
    for p in m.procedures:
        e = lib.by_key.get(p.key)
        if e is None:
            continue
        for o in ex.for_procedure(p):
            d = study_date(fd(o.group), o.day)
            start = clock(d, o.slot, o.offset_h)
            detail = ""
            if o.offset_h is not None and o.offset_h > 0 and not o.slot:
                detail = f"{_h(o.offset_h)} post dose"
            elif o.offset_h is not None and o.offset_h < 0:
                detail = "pre-dose"
            if o.slot.startswith("TP"):
                detail = (
                    f"time point {o.slot[2:].replace('/', ' of ')} (time to confirm)"
                )
            if o.window:
                detail = f"{_h(o.window[0])}-{_h(o.window[1])} post dose"
            if o.label:
                detail = o.label
            name = p.name
            if p.details.get("weigh_in_out"):
                name = f"{p.name}: weigh in"
            b = put(
                "procedure",
                p.key,
                name,
                o.actual_day,
                o.group,
                start,
                o.cohort,
                o.animals,
                e.skill,
                e.room,
                e.minutes_for(species),
                e.setup,
                detail,
                p.source.text[:160],
                p.id,
                e.per,
            )
            if (
                p.key in SAMPLING
                and start is not None
                and o.offset_h is not None
                and o.offset_h > 0
            ):
                # The dose this sample follows, so its span can follow the dosing order (below).
                b["dose_ref"] = start - timedelta(hours=o.offset_h)
                b["sample_each"] = e.minutes_for(species)
            if p.details.get("weigh_in_out"):
                put(
                    "procedure",
                    p.key,
                    f"{p.name}: weigh out",
                    _add_days(o.day, 1),
                    o.group,
                    None,
                    o.cohort,
                    o.animals,
                    e.skill,
                    e.room,
                    e.minutes_for(species),
                    e.setup,
                    "24 h after weigh-in",
                    "",
                    p.id,
                )
            # Overnight fast / urine collection before clinical pathology.
            if p.key == "clinical_pathology":
                prev = study_date(fd(o.group), o.day) - timedelta(days=1)
                if species in (e.prep.get("fast_overnight") or []):
                    put(
                        "prep",
                        "fast",
                        "Overnight fast",
                        _add_days(o.day, -1),
                        o.group,
                        datetime.combine(prev, time(16, 0)),
                        o.cohort,
                        o.animals,
                        "Animal care",
                        "animal room",
                        0.2,
                        10,
                        "",
                        sex=o.sex,
                    )
                if "urinalysis" in (p.details.get("panels") or []):
                    put(
                        "prep",
                        "urine_collection",
                        "Urine collection (overnight)",
                        _add_days(o.day, -1),
                        o.group,
                        datetime.combine(prev, time(16, 0)),
                        o.cohort,
                        o.animals,
                        "Animal care",
                        "animal room",
                        2,
                        10,
                        sex=o.sex,
                    )

    # Dosing.
    dosing = lib.get("dosing")
    for g in m.groups:
        reg = m.regimen_for(g.number)
        if reg is None:
            continue
        if reg.continuous:
            for seg in reg.segments:
                d = seg.first_day
                put(
                    "diet",
                    "diet_change",
                    f"Diet: start {seg.label} diet",
                    d,
                    g.number,
                    datetime.combine(study_date(fd(g.number), d), s.dose_time),
                    None,
                    sum(c.n(g.number) for c in m.cohorts),
                    "Animal care",
                    "animal room",
                    1,
                    5,
                )
            continue
        interval = reg.interval_h or s.dose_interval_h
        inf = reg.infusion
        label = (
            f"Dosing ({METHOD_LABEL.get(g.method, g.method) or g.route or 'route TBD'})"
        )
        if inf is not None and inf.continuous and reg.days:
            # Continuous infusion: connect on the first day, disconnect after the last; pumps run throughout.
            first, last = min(reg.days), max(reg.days)
            n = sum(
                c.n(g.number)
                for c in m.cohorts
                if (m.cohort_last_dose(c, g.number) or 0) >= first
            )
            span = (last - first + 1) * 24 * 60
            put(
                "dose",
                "infusion_start",
                "Start continuous infusion (connect)",
                first,
                g.number,
                datetime.combine(study_date(fd(g.number), first), s.dose_time),
                None,
                n,
                dosing.skill,
                dosing.room,
                5 if species in ("rat", "mouse") else 10,
                30,
                f"{g.dose.text} {inf.rate}".strip(),
                occupancy=span,
                equipment={"infusion pump": n},
            )
            put(
                "dose",
                "infusion_stop",
                "Stop infusion (disconnect)",
                _add_days(last, 1),
                g.number,
                datetime.combine(
                    study_date(fd(g.number), _add_days(last, 1)), s.dose_time
                ),
                None,
                n,
                dosing.skill,
                dosing.room,
                3,
                15,
                "",
            )
            continue
        for d in reg.days:
            n = sum(
                c.n(g.number)
                for c in m.cohorts
                if (m.cohort_last_dose(c, g.number) or 0) >= d
            )
            if not n:
                continue
            dose_txt = m.dose_on(g.number, d)
            for i in range(reg.per_day):
                start = datetime.combine(
                    study_date(fd(g.number), d), s.dose_time
                ) + timedelta(hours=interval * i)
                occ = (inf.duration_h or 0) * 60 if inf else 0
                put(
                    "dose",
                    "dosing",
                    label
                    + (
                        f", {_h(inf.duration_h)} infusion"
                        if inf and inf.duration_h
                        else ""
                    ),
                    d,
                    g.number,
                    start,
                    None,
                    n,
                    dosing.skill,
                    dosing.room,
                    dosing.minutes_for(species),
                    dosing.setup,
                    f"{g.article or ''} {dose_txt or ''}".strip(),
                    occupancy=occ,
                    equipment={"infusion pump": n} if occ else None,
                )
        # Conditional escalation: a tolerability review the afternoon before each later dose level.
        if reg.conditional and len(reg.steps) > 1:
            for prev, st in zip(reg.steps, reg.steps[1:], strict=False):
                day = _add_days(st.first_day, -1)
                put(
                    "decision",
                    "escalation_decision",
                    f"Escalation decision: {prev.dose.text} tolerated? Go to {st.dose.text}",
                    day,
                    g.number,
                    datetime.combine(study_date(fd(g.number), day), time(16, 0)),
                    None,
                    0,
                    "Study director",
                    "",
                    0,
                    30,
                    reg.conditional[:120],
                )

    # Post-dose samples follow the dosing order (owner, 2026-11-26). Groups dosed at the same time
    # are dosed one after another (group 1 first), so each animal's sample is due that much later:
    # the sampling task lasts until the last animal of its last group, dosed at
    # dose time + minutes per animal x (animals dosed before it), has been sampled. The dose time is
    # when the first animal is dosed (the sample task starts at dose time + time point), so the
    # dosing setup isn't added (owner's check, 2026-11-26).
    dosed_at: dict[datetime, dict[int, int]] = {}
    for (kind, key, _dt, start, _detail, _pid), b in buckets.items():
        if kind == "dose" and key == "dosing" and start is not None:
            for g, n in (b.get("by_group") or {}).items():
                dosed_at.setdefault(start, {})[g] = (
                    dosed_at.setdefault(start, {}).get(g, 0) + n
                )
    dose_each = dosing.minutes_for(species)
    for b in buckets.values():
        order = dosed_at.get(b.get("dose_ref"))
        if not order or not b["groups"]:
            continue
        last = max((g for g in b["groups"] if g in order), default=None)
        if last is None:
            continue
        before = sum(
            n for g, n in order.items() if g <= last
        )  # animals dosed up to that group's last
        b["span"] = dose_each * max(0, before - 1) + b["sample_each"]

    # Terminal work per cohort.
    addons = m.stated.get("necropsy_addon_keys") or []
    for c in m.cohorts:
        if c.end_day is None or c.end_kind in ("transfer", "none"):
            continue
        key = "necropsy" if c.end_kind == "necropsy" else "euthanasia"
        e = lib.get(key)
        extra = (
            sum(lib.get(a).minutes_for(species) for a in addons if a in lib.by_key)
            if key == "necropsy"
            else 0
        )
        for g in m.groups:
            n = c.n(g.number)
            if not n:
                continue
            when = datetime.combine(study_date(fd(g.number), c.end_day), s.am)
            busy = [
                k[3]
                for k, b in buckets.items()
                if k[0] == "procedure"
                and k[1] in SAMPLING
                and k[3] is not None
                and k[2] == when.date()
                and c.key in b["cohorts"]
                and g.number in b["groups"]
            ]
            ends = [
                k[3] + timedelta(minutes=b.get("span", 0))
                for k, b in buckets.items()
                if k[0] == "procedure"
                and k[1] in SAMPLING
                and k[3] is not None
                and k[2] == when.date()
                and c.key in b["cohorts"]
                and g.number in b["groups"]
            ]
            if busy and max(busy) >= when:
                when = max(busy) + timedelta(
                    minutes=30
                )  # after the last sample of the day
            if ends and max(ends) > when:
                when = max(
                    ends
                )  # and not before the last animal dosed has been sampled
            put(
                "terminal",
                key,
                f"{e.name} - {c.label}",
                c.end_day,
                g.number,
                when,
                c.key,
                n,
                e.skill,
                e.room,
                e.minutes_for(species) + extra,
                e.setup,
                ", ".join(lib.get(a).name for a in addons if a in lib.by_key)
                if key == "necropsy"
                else "",
            )
            if key == "necropsy" and species in (e.prep.get("fast_overnight") or []):
                prev = study_date(fd(g.number), c.end_day) - timedelta(days=1)
                for sx in SEX:
                    if c.n(g.number, sx):
                        put(
                            "prep",
                            "fast",
                            "Overnight fast",
                            _add_days(c.end_day, -1),
                            g.number,
                            datetime.combine(prev, time(16, 0)),
                            c.key,
                            c.n(g.number, sx),
                            "Animal care",
                            "animal room",
                            0.2,
                            10,
                            "",
                            sex=sx,
                        )

    # Arrival.
    total = m.animals()
    if ex.acclimation:
        put(
            "milestone",
            "arrival",
            "Animals arrive (acclimation starts)",
            ex.arrival,
            None,
            datetime.combine(study_date(fd(None), ex.arrival), time(10, 0)),
            None,
            total,
            "Animal care",
            "animal room",
            0.5,
            30,
        )

    sp = lib.species_entry(species)
    per_cage = 3 if (sp is None or sp.rodent) else 1
    tasks: list[Task] = []
    for (kind, key, dt, start, detail, pid), b in buckets.items():
        units = {
            "animal": b["animals"],
            "group": len(b["groups"]) or 1,
            "study": 1,
            "cage": math.ceil(b["animals"] / per_cage),
        }.get(b["per"], b["animals"])
        minutes = b["setup"] + b["each"] * units
        animals = 0 if b["per"] == "study" else b["animals"]
        tasks.append(
            Task(
                dt,
                b["day"],
                start,
                kind,
                key,
                b["name"],
                sorted(b["groups"]),
                sorted(b["cohorts"]),
                animals,
                round(minutes, 1),
                b["skill"],
                b["room"],
                detail,
                b["source"],
                pid,
                b["occupancy"],
                dict(b["equipment"]),
                span_min=round(b.get("span", 0), 1),
            )
        )

    # Milestones after the in-life.
    end = ex.cohort_end()
    end_date = study_date(fd(None), end)
    dated = {x.key for x in m.milestones if x.after == "day" and x.day is not None}
    for ms in m.milestones:
        if ms.after == "end" and not ms.offset_days and ms.key in dated:
            continue  # the design gives this milestone's days: no guessed end-of-study one as well
        if ms.after == "day" and ms.day is not None:
            dt = study_date(fd(None), ms.day)
        elif ms.after == "end":
            dt = end_date + timedelta(days=ms.offset_days or 0)
        else:
            dt = None
        if dt is not None:
            tasks.append(
                Task(
                    dt,
                    study_day(fd(None), dt),
                    None,
                    "milestone",
                    ms.key,
                    ms.name
                    + (
                        ""
                        if ms.offset_days or ms.after != "end"
                        else " (due date to confirm)"
                    ),
                    [],
                    [],
                    0,
                    0,
                    "",
                    "",
                    ms.event,
                    ms.source.text[:160],
                )
            )
    tasks.sort(
        key=lambda t: (
            t.date,
            t.start or datetime.combine(t.date, time(23, 59)),
            t.kind,
            t.name,
        )
    )
    task_uids(tasks)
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


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def task_uids(tasks: list[Task]) -> None:
    """Give each task an id that survives date and clock changes: kind, procedure, groups, animal
    sets, study day and time point, plus its order among otherwise identical tasks that day (AM
    before PM, first dose before second). Tasks must be sorted by date and time."""
    seen: dict[str, int] = {}
    for t in tasks:
        g = "g" + "-".join(str(x) for x in t.groups) if t.groups else "all"
        c = "-".join(_slug(x) for x in t.cohorts)
        base = ":".join(
            x
            for x in [
                t.kind,
                _slug(t.key),
                _slug(t.procedure_id),
                g,
                c,
                f"d{t.day}",
                _slug(t.detail)[:40],
            ]
            if x
        )
        seen[base] = seen.get(base, 0) + 1
        t.uid = f"{base}:{seen[base]}"


def _moved_text(days: int, minutes: int) -> str:
    parts = []
    if days:
        parts.append(f"{days:+d} day{'s' if abs(days) != 1 else ''}")
    if minutes:
        h, m = divmod(abs(minutes), 60)
        sign = "+" if minutes > 0 else "-"
        parts.append(
            f"{sign}{h} h {m} min"
            if h and m
            else f"{sign}{h} h"
            if h
            else f"{sign}{m} min"
        )
    return ", ".join(parts)


def apply_moves(tasks: list[Task], moves: dict[str, Any]) -> None:
    """Move tasks by hand (days and/or minutes). Study days follow the date (no Day 0)."""
    for t in tasks:
        mv = moves.get(t.uid)
        if not mv:
            continue
        days, minutes = int(mv.get("days") or 0), int(mv.get("minutes") or 0)
        if not days and not minutes:
            continue
        if t.start is not None:
            t.start = t.start + timedelta(days=days, minutes=minutes)
            new_date = t.start.date()
        else:
            new_date = t.date + timedelta(days=days)
        shift = (new_date - t.date).days
        if shift:
            t.day = _add_days(t.day, shift)
        t.date = new_date
        t.moved = _moved_text(days, minutes)


def _tp_label(x, anchor: str) -> str:
    if x in ("pre", "eoi", "mid"):
        return {"pre": "pre-dose", "eoi": "end of infusion", "mid": "mid-infusion"}[x]
    return f"{_h(float(x))} after end of infusion" if anchor == "end" else ""


def _h(x: float) -> str:
    if x < 1:
        return f"{round(x * 60)} min"
    return f"{x:g} h"


__all__ = [
    "Settings",
    "Occ",
    "Expander",
    "occurrences",
    "sample_count",
    "schedule",
    "Task",
    "study_date",
    "math",
]
