"""Count checks: the totals a design states, recomputed from what was read.

* animals on study per sex (or in total) vs the group table;
* per-cohort statements in SPECIES/NUMBER vs the table ("3/sex TK Group 1");
* samples per sampling procedure vs the stated n - and, when they differ,
  the readings of the design that would make them agree (other dose days,
  all animals instead of a subset...), so the reviewer can pick one.
"""

from __future__ import annotations

import copy
from typing import Any

from .expand import Expander, Settings, sample_count
from .library import Library
from .model import Check, Procedure, Rule, StudyModel  # noqa: F401


def run_checks(m: StudyModel, lib: Library | None = None) -> None:
    m.checks = [
        c for c in m.checks if c.id.startswith("necropsy_n_")
    ]  # read with the necropsy text
    st = m.stated
    # Animals per sex / total.
    comp_m, comp_f = m.animals("M"), m.animals("F")
    if "per_sex" in st:
        for sx, comp in (("M", comp_m), ("F", comp_f)):
            if comp:
                _check(
                    m,
                    f"animals_{sx}",
                    f"{'Males' if sx == 'M' else 'Females'} on study",
                    st["per_sex"],
                    comp,
                    "group table total vs SPECIES/NUMBER",
                )
    for sx, comp in (("M", comp_m), ("F", comp_f)):
        if sx in st:
            _check(
                m,
                f"animals_{sx}",
                f"{'Males' if sx == 'M' else 'Females'} on study",
                st[sx],
                comp,
                "group table total vs the species text",
            )
    if "total" in st:
        _check(
            m,
            "animals_total",
            "Animals on study",
            st["total"],
            comp_m + comp_f,
            "group table total vs n=",
        )
    # Per-cohort statements.
    for i, cs in enumerate(st.get("cohort_statements") or []):
        cohorts = [c for c in m.cohorts if c.kind == cs["cohort"]]
        if not cohorts or not cs.get("groups"):
            continue
        for g in cs["groups"]:
            if m.group(g) is None:
                continue
            for sx in ("M",) if cs["per"] == "male" else ("M", "F"):
                have = sum(c.n(g, sx) for c in cohorts)
                if have != cs["n"]:
                    _check(
                        m,
                        f"cohort_{i}_{g}_{sx}",
                        f"{cohorts[0].label} group {g} ({sx}): '{cs['text']}'",
                        cs["n"],
                        have,
                        "species text vs group table",
                    )
                    break
        if cs.get("problem"):
            m.ask(f"cohort_text_{i}", "error", f"'{cs['text']}': {cs['problem']}")
    # Samples.
    for p in m.procedures:
        if p.key not in ("blood_pk", "blood_ada", "blood_biomarker"):
            continue
        stated = p.details.get("stated_samples")
        if not stated:
            continue
        covers = [
            q
            for q in m.procedures
            if q.id in (p.details.get("stated_covers") or [p.id])
        ]
        comp = sum(sample_count(m, q) for q in covers)
        found = [] if comp == stated else _readings(m, p, stated, covers)
        _check(
            m,
            f"samples_{p.id}",
            f"{p.name} samples ({p.source.section})",
            stated,
            comp,
            "animals × time points × days",
            [t for t, _ in found],
        )
        c = m.checks[-1]
        c.explain = _explain(m, covers)
        c.fixes = [{"label": t, "patch": fx} for t, fx in found if fx]
        if not c.ok and not c.fixes and _typo(stated, comp):
            c.likely = "typo"
        per_animal = p.details.get("stated_per_animal")
        if per_animal:
            n_animals = sum(n for (_, _, _, n) in _animals(m, p))
            if n_animals and comp / n_animals != per_animal:
                m.checks.append(
                    Check(
                        f"per_animal_{p.id}",
                        f"{p.name}: samples per animal",
                        per_animal,
                        round(comp / n_animals, 2),
                        False,
                        f"The design says {per_animal} samples per animal, but the schedule read gives "
                        f"{comp / n_animals:g} ({comp} samples / {n_animals} animals).",
                    )
                )
    for c in m.checks:
        if not c.ok:
            _ask(m, c)


def _ask(m: StudyModel, c: Check) -> None:
    """A count that disagrees is a decision with the arithmetic shown and a sensible default, never a dead
    end: a reading that makes it match (applied to the study model when chosen), or keeping what the
    schedule does and querying the design's own number. Only a reviewer's answer closes it."""
    stated, comp = f"{c.stated:g}", f"{c.computed:g}"
    if c.id.startswith("necropsy_n_footnote_"):
        keep = f"Use the necropsy section and group table ({comp}/sex/group) and query the footnote ({stated})"
        text = (
            f"{c.what}: the footnote says {stated}/sex/group, but the necropsy section and the group table give "
            f"{comp}/sex/group, which is what the schedule uses. The footnote is most likely left over from "
            "another design; check it with the study director."
        )
        m.ask(f"check_{c.id}", "decision", text, options=[keep], default=keep)
        return
    if c.id.startswith(("animals_", "cohort_", "necropsy_n_")):
        keep = f"Use the group table ({comp}) and query the design text ({stated})"
        text = (
            f"{c.what}: the design text states {stated}, the group table has {comp}. The schedule uses the group "
            "table. If the table is wrong, correct it in the Study model tab."
        )
        m.ask(f"check_{c.id}", "decision", text, options=[keep], default=keep)
        return
    keep = f"Keep the schedule as read ({comp}) and query the design's total ({stated})"
    how = f" ({c.explain})" if c.explain else ""
    text = (
        f"{c.what}: the design states {stated}, the schedule as read gives {comp}{how}."
    )
    fixes = {f"Read it as: {f['label']}": f["patch"] for f in getattr(c, "fixes", [])}
    other = [r for r in c.readings if f"Read it as: {r}" not in fixes]
    if c.likely == "typo":
        text += (
            f" No reading of these animals and times gives {stated}; it is one digit away from {comp}, so the "
            "design's total is most likely a typo."
        )
    elif not fixes and not other:
        text += f" No simple reading of the design gives {stated}: check the design's total with the study director."
    if other:
        text += (
            " It would also match if: "
            + "; or ".join(other)
            + " (change that in the Study model tab)."
        )
    options = list(fixes) + [keep]
    default = next(iter(fixes)) if len(fixes) == 1 and c.likely != "typo" else keep
    m.ask(
        f"check_{c.id}", "decision", text, options=options, default=default, fixes=fixes
    )


def _typo(a: float, b: float) -> bool:
    """One digit different, two neighbouring digits swapped, or one digit dropped or added."""
    x, y = f"{a:g}", f"{b:g}"
    if len(x) == len(y):
        diff = [i for i in range(len(x)) if x[i] != y[i]]
        return len(diff) == 1 or (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and x[diff[0]] == y[diff[1]]
            and x[diff[1]] == y[diff[0]]
        )
    if abs(len(x) - len(y)) == 1:
        short, long_ = sorted((x, y), key=len)
        return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))
    return False


def _explain(m: StudyModel, covers: list[Procedure]) -> str:
    parts = []
    for q in covers:
        animals = sum(n for (_, _, _, n) in _animals(m, q))
        samples = sample_count(m, q)
        if animals and samples:
            each = samples / animals
            parts.append(
                f"{animals} animals × {each:g} sample{'s' if each != 1 else ''} each = {samples}"
                if each == int(each)
                else f"{samples} samples from {animals} animals"
            )
    return " + ".join(parts)


def apply_fix(m: StudyModel, patch: dict[str, Any]) -> bool:
    """Apply a reading chosen for a count check: who is sampled and/or on which days."""
    p = next((x for x in m.procedures if x.id == patch.get("procedure")), None)
    if p is None:
        return False
    for k, v in (patch.get("who") or {}).items():
        setattr(p.who, k, v)
    if patch.get("days") is not None:
        p.rules = _with_days(p.rules, patch["days"])
    return True


def _with_days(rules: list[Rule], days: list[int]) -> list[Rule]:
    out = []
    for r in rules:
        if r.kind in ("days", "each_dose") and (
            r.timepoints or r.relation == "postdose"
        ):
            out.append(
                Rule(
                    "days",
                    days=list(days),
                    relation=r.relation,
                    timepoints=list(r.timepoints),
                )
            )
        else:
            out.append(r)
    return out


def _check(
    m: StudyModel,
    cid: str,
    what: str,
    stated: float,
    computed: float,
    detail: str,
    readings: list[str] | None = None,
) -> None:
    m.checks.append(
        Check(cid, what, stated, computed, stated == computed, detail, readings or [])
    )


def _animals(m: StudyModel, p: Procedure):
    from .expand import Expander

    ex = Expander(m)
    return ex._limit(p, list(ex.cells(p, 1)))


def _readings(
    m: StudyModel, p: Procedure, stated: int, covers: list[Procedure] | None = None
) -> list[tuple[str, dict[str, Any] | None]]:
    """Alternative readings that would give the stated sample count, each with the change to the study
    model that makes it (None when it can't be made automatically, e.g. time points nobody gave)."""
    out: list[tuple[str, dict[str, Any] | None]] = []
    covers = covers or [p]
    others = sum(sample_count(m, q) for q in covers if q is not p)
    stated_p = stated - others
    # One procedure short by whole time points: "Group 1 has 13 time points; 14 would match."
    total = others + sample_count(m, p)
    for q in covers:
        animals = sum(n for (_, _, _, n) in _animals(m, q))
        occ_days = len({o.day for o in Expander(m).for_procedure(q)})
        per_tp = animals * max(1, occ_days)
        diff = stated - total
        tps = len(q.details.get("timepoints") or [])
        if not tps and not q.details.get("timepoint_counts") and len(covers) == 1:
            once = sample_count(m, q)  # one sample per animal per collection as read
            if once and stated % once == 0 and 2 <= stated // once <= 24:
                out.append(
                    (
                        f"there are {stated // once} time points on each collection day",
                        None,
                    )
                )
            continue
        if (
            per_tp
            and diff
            and diff % per_tp == 0
            and abs(diff // per_tp) <= 3
            and tps + diff // per_tp > 0
            and tps
        ):
            k = diff // per_tp
            where = (
                f"groups {', '.join(map(str, q.who.groups))}"
                if q.who.groups
                else "this sampling"
            )
            out.append(
                (
                    f"{where} had {tps + k if tps else 'one more' if k == 1 else k} time points"
                    + (f" instead of {tps}" if tps else "")
                    + f" ({'+' if k > 0 else ''}{k * per_tp} samples)",
                    None,
                )
            )
    stated = stated_p
    dose_days = sorted({d for g in m.groups for d in m.dose_days(g.number)})
    first, last = (dose_days[0], dose_days[-1]) if dose_days else (1, 1)
    day_options: list[tuple[str, list[int] | None]] = [("as read", None)]
    if dose_days:
        day_options += [
            (f"Days {first} and {last}", [first, last]),
            (f"Day {last} only", [last]),
            ("every dose day", dose_days),
        ]
    who_options: list[tuple[str, dict[str, Any] | None]] = [("as read", None)]
    if p.who.n_per_group or p.who.n_per_sex_group:
        who_options.append(
            (
                "all animals (not a subset)",
                {"n_per_group": None, "n_per_sex_group": None},
            )
        )
    one_sex = (
        len(
            {
                sx
                for c in m.cohorts
                for g in c.counts
                for sx, n in c.counts[g].items()
                if n
            }
        )
        == 1
    )
    if p.who.n_per_group and not one_sex:
        who_options.append(
            (
                f"{p.who.n_per_group}/sex/group",
                {"n_per_group": None, "n_per_sex_group": p.who.n_per_group},
            )
        )
    if len(m.cohorts) > 1:
        for c in m.cohorts:
            who_options.append((f"{c.label} animals only", {"cohorts": [c.key]}))
    combos: list[tuple[int, str, dict[str, Any]]] = []
    for dl, days in day_options:
        for wl, who in who_options:
            if days is None and who is None:
                continue
            q = copy.deepcopy(p)
            patch: dict[str, Any] = {"procedure": p.id}
            if days is not None:
                q.rules = _with_days(q.rules, days)
                patch["days"] = list(days)
            if who is not None:
                for k, v in who.items():
                    setattr(q.who, k, v)
                patch["who"] = dict(who)
            if sample_count(m, q) == stated:
                bits = [
                    x
                    for x in (
                        dl if days is not None else "",
                        wl if who is not None else "",
                    )
                    if x
                ]
                combos.append((len(bits), " and ".join(bits), patch))
    if combos:  # the simplest readings only: one change beats two
        fewest = min(n for n, _, _ in combos)
        out += [(text, patch) for n, text, patch in combos if n == fewest]
    return out


__all__ = ["run_checks", "Settings"]
