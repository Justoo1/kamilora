"""Comparing two study models (owner, 2026-11-23): the design a study was scheduled from, and
its protocol (or an amendment). Works on serialized models (dicts), so it can compare what is
saved with what was just read.

``compare`` lists every difference that changes scheduled work, each with the design's and the
protocol's version in words. ``apply`` makes a new model from the design model, taking the
protocol's version of each difference the reviewer chose.

Procedures are matched by their library key (all of a key's procedures together), groups by
number, animal sets by kind (main / recovery / TK / satellite) and end day.
"""

from __future__ import annotations

import copy
import re
from typing import Any

KIND_WORDS = {
    "pretest": "pretest",
    "necropsy": "day of necropsy",
    "each_dose": "each dosing day",
    "preparations": "at preparations",
    "weekly": "weekly",
    "once": "once",
    "daily": "daily",
    "arrival": "on arrival",
    "recovery": "during recovery",
    "each_collection": "at each blood collection",
}


def _tp(h: float) -> str:
    if h < 1:
        return f"{round(h * 60)} min"
    return f"{h:g} h"


def _who(p: dict, all_kinds: set[str] | None = None) -> str:
    w = p.get("who") or {}
    bits = []
    cohorts = w.get("cohorts")
    if cohorts and all_kinds is not None and set(all_kinds) <= set(cohorts):
        cohorts = None  # every set the study has: no need to say
    if w.get("groups"):
        g = w["groups"]
        bits.append(
            f"Group {g[0]}"
            if len(g) == 1
            else f"Groups {g[0]}-{g[-1]}"
            if g == list(range(g[0], g[-1] + 1))
            else "Groups " + ", ".join(map(str, g))
        )
    if cohorts:
        bits.append("/".join(cohorts) + " animals")
    if w.get("sexes"):
        bits.append("/".join(w["sexes"]))
    return " ".join(bits)


def occasions(p: dict, model: dict | None = None) -> list[str]:
    """When a procedure happens, one phrase per occasion (with who, if not everyone)."""
    cohorts = (model or {}).get("cohorts") or []
    ends = {c.get("end_day") for c in cohorts if c.get("end_day")}
    necropsy_day = next(iter(ends)) if len(ends) == 1 else None
    who = _who(p, {c.get("kind") for c in cohorts} if model else None)
    out: list[str] = []
    extra: list[
        str
    ] = []  # planned times for counted time points (already say which group)
    for r in p.get("rules", []):
        kind = r.get("kind")
        slots = "/".join(r.get("slots") or [])
        planned = (p.get("details") or {}).get("timepoint_hours") or {}
        if kind in ("days", "each_dose") and not r.get("timepoints") and planned:
            days = r.get("days") or []
            for g, hs in planned.items():
                lead = "" if g == "all" else f"Group {g}: "
                for d in days if kind == "days" else ["each dose"]:
                    day = f"Day {d}" if kind == "days" else "each dosing day"
                    extra.extend(f"{lead}{day} at {_tp(t)} post-dose" for t in hs)
            continue
        if kind == "days" and r.get("days"):
            for d in r["days"]:
                if r.get("timepoints"):
                    out += [f"Day {d} at {_tp(t)} post-dose" for t in r["timepoints"]]
                elif necropsy_day is not None and d == necropsy_day:
                    out.append(f"day of necropsy (Day {d})")
                else:
                    out.append(f"Day {d}")
        elif kind == "every_n" and r.get("every_n"):
            out.append(f"every {r['every_n']} days")
        elif kind == "weeks" or r.get("weeks"):
            out.append("weeks " + ", ".join(map(str, r.get("weeks") or [])))
        elif kind == "necropsy" and necropsy_day is not None:
            out.append(f"day of necropsy (Day {necropsy_day})")
        else:
            out.append(
                KIND_WORDS.get(kind, kind or "") + (f" ({slots})" if slots else "")
            )
    return [f"{who}: {o}" if who else o for o in out if o] + [
        o if o.startswith("Group ") or not who else f"{who}: {o}" for o in extra
    ]


def _natural(s: str) -> list:
    """Sort key: "Day 8" before "Day 14"."""
    return [
        int(x) if re.fullmatch(r"-?\d+", x) else x.lower()
        for x in re.split(r"(-?\d+)", s)
    ]


TP = re.compile(
    r"^(?:(?P<who>.+?): )?Day (?P<day>-?\d+) at (?P<tp>\d+(?:\.\d+)? (?:min|h)) post-dose$"
)


def _condense(phrases: list[str]) -> str:
    """One line per who and day: "Groups 2-4: Day 1 at 1 h, 2 h, 4 h post-dose" (order kept)."""
    out: list[str] = []
    runs: dict[tuple, int] = {}
    for ph in phrases:
        m = TP.match(ph)
        if not m:
            out.append(ph)
            continue
        k = (m["who"], m["day"])
        if k in runs:
            out[runs[k]] = out[runs[k]][: -len(" post-dose")] + f", {m['tp']} post-dose"
        else:
            runs[k] = len(out)
            out.append(
                f"{m['who'] + ': ' if m['who'] else ''}Day {m['day']} at {m['tp']} post-dose"
            )
    return "; ".join(out)


def _tp_key(s: str) -> list:
    """Natural order, with minutes before hours: "5 min" < "45 min" < "2 h"."""
    s = re.sub(r"(\d+(?:\.\d+)?) min\b", lambda m: f"{float(m[1]) / 60:09.4f} h", s)
    s = re.sub(r"(\d+(?:\.\d+)?) h\b", lambda m: f"{float(m[1]):09.4f} h", s)
    return _natural(s)


def _procs(model: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for p in model.get("procedures", []):
        out.setdefault(p["key"], []).append(p)
    return out


def _cohort_key(c: dict) -> tuple:
    return (c.get("kind"), c.get("end_day"))


def _totals(c: dict) -> tuple[int, int]:
    m = sum((v or {}).get("M", 0) or 0 for v in (c.get("counts") or {}).values())
    f = sum((v or {}).get("F", 0) or 0 for v in (c.get("counts") or {}).values())
    return m, f


STRAINS = {
    "sd": "sprague dawley",
    "sprague-dawley": "sprague dawley",
    "nzw": "new zealand white",
    "wistar han": "wistar han",
    "han wistar": "wistar han",
    "gottingen": "gottingen minipig",
    "göttingen minipig": "gottingen minipig",
    "göttingen": "gottingen minipig",
    "c57bl6": "c57bl/6",
    "c57bl/6j": "c57bl/6",
    "cd-1": "cd-1",
    "cd1": "cd-1",
    "beagle dog": "beagle",
}


def _strain(s: str | None) -> str:
    k = re.sub(r"\s+", " ", (s or "").lower().replace("®", "")).strip(" .")
    return STRAINS.get(k, k)


def _dosing_by_group(model: dict, groups: list[int]) -> dict[int, tuple]:
    """Group number -> what its dosing is: days, doses a day, continuous, and escalation steps."""
    out: dict[int, tuple] = {}
    for r in model.get("regimens") or []:
        steps = tuple(
            (
                s.get("first_day"),
                s.get("last_day"),
                ((s.get("dose") or {}).get("text") or "").lower(),
            )
            for s in r.get("steps") or []
        )
        key = (
            tuple(r.get("days") or []),
            r.get("per_day") or 1,
            bool(r.get("continuous")),
            steps,
        )
        for n in r.get("groups") or groups:
            out[n] = key
    return out


def _dosing_text(by_group: dict[int, tuple], groups: list[int]) -> str:
    """One phrase per distinct schedule among ``groups``: "Groups 1-3: Days 1-14, 1× a day"."""

    def span(days: tuple) -> str:
        if not days:
            return "no dose days"
        if len(days) > 2 and list(days) == list(range(days[0], days[-1] + 1)):
            return f"Days {days[0]}-{days[-1]}"
        return (
            "Day " + ", ".join(map(str, days))
            if len(days) == 1
            else "Days " + ", ".join(map(str, days))
        )

    parts: list[str] = []
    seen: dict[tuple, list[int]] = {}
    for n in groups:
        if n in by_group:
            seen.setdefault(by_group[n], []).append(n)
        else:
            parts.append(f"Group {n}: not stated")
    for key, ns in seen.items():
        days, per_day, continuous, steps = key
        who = _who({"who": {"groups": ns}})
        text = (
            "continuous (diet / water)"
            if continuous
            else f"{span(days)}, {per_day}× a day"
        )
        if steps:
            text += "; escalating " + " → ".join(s[2] or "?" for s in steps)
        everyone = len(seen) == 1 and set(ns) == set(by_group)
        parts.append(text if everyone else f"{who}: {text}")
    return "; ".join(parts) or "-"


# Settings a protocol seldom spells out: kept from the design when the protocol's regimen for the
# same groups doesn't state them.
KEEP_FROM_DESIGN = (
    "staggered",
    "cohort_days",
    "recovery_days",
    "interval_h",
    "washout_days",
    "conditional",
    "phase",
    "infusion",
    "method",
    "segments",
)


def _merge_regimens(design_regs: list[dict], protocol_regs: list[dict]) -> list[dict]:
    out = []
    for p in protocol_regs:
        r = copy.deepcopy(p)
        d = next((x for x in design_regs if x.get("groups") == p.get("groups")), None)
        if d is None and len(design_regs) == 1 and len(protocol_regs) == 1:
            d = design_regs[0]
        if d is not None:
            for k in KEEP_FROM_DESIGN:
                if not r.get(k) and d.get(k):
                    r[k] = copy.deepcopy(d[k])
            if d.get("offset") and r.get("offset") in (None, 1):
                r["offset"] = d["offset"]
        out.append(r)
    return out or copy.deepcopy(design_regs)


def compare(
    design: dict, protocol: dict, facts: dict | None = None
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []

    def add(
        key: str,
        area: str,
        kind: str,
        title: str,
        design_text: str,
        protocol_text: str,
        **extra,
    ) -> None:
        diffs.append(
            {
                "id": key,
                "area": area,
                "kind": kind,
                "title": title,
                "design": design_text,
                "protocol": protocol_text,
                "default": "protocol",
                **extra,
            }
        )

    # Species and strain (the same strain written two ways is no difference: "SD" = "Sprague Dawley").
    ds, ps = design.get("species") or {}, protocol.get("species") or {}
    if (ps.get("name") and ds.get("name") != ps.get("name")) or (
        ps.get("strain") and _strain(ds.get("strain")) != _strain(ps.get("strain"))
    ):
        add(
            "species",
            "study",
            "changed",
            "Species",
            " ".join(x for x in [ds.get("label"), ds.get("strain")] if x)
            or "not stated",
            " ".join(x for x in [ps.get("label"), ps.get("strain")] if x),
        )

    # Groups.
    dg = {g["number"]: g for g in design.get("groups", [])}
    pg = {g["number"]: g for g in protocol.get("groups", [])}
    for n in sorted(set(dg) | set(pg)):
        a, b = dg.get(n), pg.get(n)
        if a and not b:
            add(
                f"group:{n}",
                "groups",
                "missing",
                f"Group {n}",
                f"{a['article']} · {a['dose']['text']}",
                "not in the protocol",
                default="design",
            )
            continue
        if b and not a:
            add(
                f"group:{n}",
                "groups",
                "added",
                f"Group {n}",
                "not in the design",
                f"{b['article']} · {b['dose']['text']}",
            )
            continue
        changes = []
        if (a["dose"]["text"] or "").strip().lower() != (
            b["dose"]["text"] or ""
        ).strip().lower():
            changes.append(
                f"dose {a['dose']['text'] or '-'} → {b['dose']['text'] or '-'}"
            )
        if (
            b.get("route")
            and (a.get("route") or "").lower() != (b.get("route") or "").lower()
        ):
            changes.append(f"route {a.get('route') or '-'} → {b['route']}")
        if changes:
            add(
                f"group:{n}",
                "groups",
                "changed",
                f"Group {n}",
                f"{a['article']} · dose {a['dose']['text'] or '-'}"
                + (f" · {a['route']}" if a.get("route") else ""),
                f"{b['article']} · dose {b['dose']['text'] or '-'}"
                + (f" · {b['route']}" if b.get("route") else ""),
                detail="; ".join(changes),
            )

    # Animal sets.
    dc = {_cohort_key(c): c for c in design.get("cohorts", [])}
    pc = {_cohort_key(c): c for c in protocol.get("cohorts", [])}
    dk = {c.get("kind"): c for c in design.get("cohorts", [])}
    for k, b in pc.items():
        a = dc.get(k) or (
            dk.get(b.get("kind"))
            if sum(
                1 for c in protocol.get("cohorts", []) if c.get("kind") == b.get("kind")
            )
            == 1
            else None
        )
        if (
            a is None
            and len(design.get("cohorts", [])) == 1
            and len(protocol.get("cohorts", [])) == 1
        ):
            a = design["cohorts"][
                0
            ]  # one set of animals on each side: the same animals, named differently
        label = b.get("label") or b.get("kind")
        if a is None:
            m, f = _totals(b)
            add(
                f"cohort:{b['key']}",
                "animals",
                "added",
                f"{label} animals",
                "not in the design",
                f"{m} M / {f} F"
                + (f", end Day {b['end_day']}" if b.get("end_day") else ""),
            )
            continue
        am, af = _totals(a)
        bm, bf = _totals(b)
        changes = []
        if (am, af) != (bm, bf) or a.get("counts") != b.get("counts"):
            changes.append(f"animals {am} M / {af} F → {bm} M / {bf} F")
        if b.get("end_day") and a.get("end_day") != b.get("end_day"):
            changes.append(f"ends Day {a.get('end_day')} → Day {b['end_day']}")
        if changes:
            add(
                f"cohort:{a['key']}",
                "animals",
                "changed",
                f"{label} animals",
                f"{am} M / {af} F, end Day {a.get('end_day')}",
                f"{bm} M / {bf} F, end Day {b.get('end_day')}",
                detail="; ".join(changes),
                design_key=a["key"],
                protocol_key=b["key"],
            )
    one_each = (
        len(design.get("cohorts", [])) == 1 and len(protocol.get("cohorts", [])) == 1
    )
    for k, a in dc.items():
        if (
            k not in pc
            and not one_each
            and not any(
                c.get("kind") == a.get("kind") for c in protocol.get("cohorts", [])
            )
        ):
            am, af = _totals(a)
            add(
                f"cohort:{a['key']}",
                "animals",
                "missing",
                f"{a.get('label') or a.get('kind')} animals",
                f"{am} M / {af} F, end Day {a.get('end_day')}",
                "not in the protocol",
                default="design",
            )

    # Dosing: every regimen, compared group by group (escalation steps included).
    if protocol.get("regimens"):
        all_groups = sorted(
            {g["number"] for g in design.get("groups", [])}
            | {g["number"] for g in protocol.get("groups", [])}
        )
        dmap, pmap = (
            _dosing_by_group(design, all_groups),
            _dosing_by_group(protocol, all_groups),
        )
        changed = [n for n in all_groups if n in pmap and dmap.get(n) != pmap.get(n)]
        if changed:
            escalation = any(
                r.get("steps")
                for m in (design, protocol)
                for r in m.get("regimens") or []
            )
            several = (
                max(
                    len(design.get("regimens") or []),
                    len(protocol.get("regimens") or []),
                )
                > 1
            )
            add(
                "dosing",
                "dosing",
                "changed",
                "Dosing",
                _dosing_text(dmap, changed),
                _dosing_text(pmap, changed),
                default="design" if escalation else "protocol",
                detail=(
                    "Dose escalation: taking this replaces every dosing schedule and its steps; check the "
                    "Study model afterwards."
                    if escalation
                    else "Taking this replaces every group's dosing schedule."
                    if several
                    else None
                ),
            )

    # Procedures.
    dp, pp = _procs(design), _procs(protocol)
    for key in sorted(set(dp) | set(pp), key=lambda k: (k not in pp, k)):
        a, b = dp.get(key, []), pp.get(key, [])
        name = (b or a)[0].get("name") or key
        ao = sorted({o for p in a for o in occasions(p, design)}, key=_tp_key)
        bo = sorted({o for p in b for o in occasions(p, protocol)}, key=_tp_key)
        if a and not b:
            if all(
                (p.get("source") or {}).get("section") == "library default" for p in a
            ):
                continue  # the design didn't state it either: added by default, nothing to compare
            add(
                f"proc:{key}",
                "procedures",
                "missing",
                name,
                _condense(ao) or "-",
                "not in the protocol",
                default="design",
            )
        elif b and not a:
            add(
                f"proc:{key}",
                "procedures",
                "added",
                name,
                "not in the design",
                _condense(bo) or "-",
            )
        elif ao != bo:
            new = [o for o in bo if o not in ao]
            gone = [o for o in ao if o not in bo]
            add(
                f"proc:{key}",
                "procedures",
                "changed",
                name,
                _condense(ao) or "-",
                _condense(bo) or "-",
                added=new,
                removed=gone,
            )

    # Dates the protocol states (information for the Dose dates step).
    for key, label in (
        ("arrival", "Animal arrival"),
        ("dose_start", "First dose"),
        ("necropsy", "Necropsy"),
    ):
        d = (facts or {}).get("dates", {}).get(key)
        if d:
            txt = ", ".join(
                f"{'males' if s == 'M' else 'females' if s == 'F' else 'all'} {v}"
                for s, v in d.items()
            )
            diffs.append(
                {
                    "id": f"date:{key}",
                    "area": "dates",
                    "kind": "info",
                    "title": label,
                    "design": "-",
                    "protocol": txt,
                    "default": "protocol",
                    "dates": d,
                }
            )
    return diffs


def apply(
    design: dict, protocol: dict, choices: dict[str, str]
) -> tuple[dict, list[str]]:
    """New model: the design with the protocol's version of each difference chosen ("protocol")."""
    out = copy.deepcopy(design)
    taken: list[str] = []
    # Protocol animal-set keys → the design's, so procedures taken from the protocol point at
    # the study's own sets (matched as compare() matches them: kind and end day, else kind).
    cohort_map: dict[str, str] = {}
    dcs = design.get("cohorts", [])
    for c in protocol.get("cohorts", []):
        same = [d for d in dcs if _cohort_key(d) == _cohort_key(c)] or [
            d for d in dcs if d.get("kind") == c.get("kind")
        ]
        if len(same) == 1:
            cohort_map[c["key"]] = same[0]["key"]
    for did, choice in choices.items():
        if choice != "protocol":
            continue
        area, _, key = did.partition(":")
        if area == "species":
            out["species"] = copy.deepcopy(protocol.get("species"))
        elif area == "group":
            n = int(key)
            pg = next((g for g in protocol.get("groups", []) if g["number"] == n), None)
            out["groups"] = [g for g in out.get("groups", []) if g["number"] != n]
            if pg:
                out["groups"].append(copy.deepcopy(pg))
            out["groups"].sort(key=lambda g: g["number"])
        elif area == "cohort":
            pc = next((c for c in protocol.get("cohorts", []) if c["key"] == key), None)
            dc = next((c for c in out.get("cohorts", []) if c["key"] == key), None)
            if (
                dc is not None and pc is None
            ):  # matched by kind: take the protocol's of that kind
                pc = next(
                    (
                        c
                        for c in protocol.get("cohorts", [])
                        if c.get("kind") == dc.get("kind")
                    ),
                    None,
                )
            if (
                dc is not None
                and pc is None
                and len(out.get("cohorts", [])) == 1
                and len(protocol.get("cohorts", [])) == 1
            ):
                pc = protocol["cohorts"][0]  # one set on each side, named differently
            if dc is not None and pc is not None:
                dc["counts"], dc["end_day"] = (
                    copy.deepcopy(pc.get("counts")),
                    pc.get("end_day"),
                )
            elif pc is not None:
                out.setdefault("cohorts", []).append(copy.deepcopy(pc))
            elif dc is not None:
                out["cohorts"] = [c for c in out["cohorts"] if c["key"] != key]
        elif area == "dosing":
            out["regimens"] = _merge_regimens(
                out.get("regimens") or [], protocol.get("regimens") or []
            )
        elif area == "proc":
            old = [p for p in out.get("procedures", []) if p["key"] == key]
            keep = [p for p in out.get("procedures", []) if p["key"] != key]
            new = [
                copy.deepcopy(p)
                for p in protocol.get("procedures", [])
                if p["key"] == key
            ]
            taken_ids = {p["id"] for p in keep}
            for i, p in enumerate(new):
                # Keep the design's procedure ids: task ids are built from them, so tasks that
                # don't move keep their calendar entries, hand moves and check-ins.
                pid = old[i]["id"] if i < len(old) else f"{key}-protocol-{i + 1}"
                while pid in taken_ids:
                    pid += "x"
                p["id"] = pid
                taken_ids.add(pid)
                who = p.get("who") or {}
                if who.get("cohorts"):
                    who["cohorts"] = [cohort_map.get(c, c) for c in who["cohorts"]]
                p.setdefault("source", {})["section"] = "protocol: " + (
                    p.get("source") or {}
                ).get("section", "")
            out["procedures"] = keep + new
        else:
            continue
        taken.append(did)
    return out, taken
