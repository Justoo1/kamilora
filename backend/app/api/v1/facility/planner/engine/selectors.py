"""Which animals a sentence is about: "3/sex/groups", "three animals per group",
"TK assigned animals", "main study animals", "excluding TK animals",
"Groups 2-5", "recovery test systems"."""

from __future__ import annotations

import re

from .model import Selector
from .timing import day_list, normalize

COHORT_WORDS = {
    "tk": r"\btk\b|toxicokinetic",
    "recovery": r"\brecovery\b|reversal",
    "main": r"\bmain\b",
    "tissue": r"tissue collection",
    "satellite": r"\bsatellite\b",
    "interim": r"\binterim\b",
}
ANIMAL = (
    r"(?:animals?|test systems?|rats?|mice|dogs?|pigs?|minipigs?|monkeys?|rabbits?)"
)


def group_list(s: str, max_group: int | None = None) -> tuple[list[int], str | None]:
    """(groups, problem). "2-5" / "1 and 5" / "3-5" / "2-45" (typo) ..."""
    out: list[int] = []
    problem = None
    for part in re.split(r"\s*(?:,|\band\b|&)\s*", s):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*(?:-|to|through)\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if max_group and b > max_group:
                problem = f"Groups {a}-{b}: there are only {max_group} groups."
                # "2-45" is most likely "2-4, 5" / "2-5": read it as up to the last group.
                b = max_group
            if b >= a:
                out += list(range(a, b + 1))
        elif re.fullmatch(r"\d+", part):
            g = int(part)
            if max_group and g > max_group:
                problem = f"Group {g}: there are only {max_group} groups."
                continue
            out.append(g)
    return sorted(set(out)), problem


def parse_selector(
    text: str,
    max_group: int | None = None,
    cohort_kinds: list[str] | None = None,
    loose: bool = False,
) -> tuple[Selector, list[str]]:
    """``loose``: a short phrase naming animals ("All main (Day 91)"), where any
    cohort word counts even without "animals"/"test systems" after it."""
    t = normalize(text)
    sel = Selector(text=text.strip()[:200])
    problems: list[str] = []

    # Exclusions first: "excluding TK animals".
    for m in re.finditer(
        r"(?:excluding|except(?: for)?|not including|other than) (?:the )?(\w+)", t
    ):
        for k, rx in COHORT_WORDS.items():
            if re.match(rx, m.group(1)):
                sel.exclude_cohorts.append(k)
    t2 = re.sub(
        r"(?:excluding|except(?: for)?|not including|other than) (?:the )?\w+(?: \w+)?",
        " ",
        t,
    )

    # Animals per sex per group / per group.
    m = re.search(
        r"\b(\d+)\s*(?:(?:animals?|test systems?)\s*)?/\s*sex(?:\s*/\s*(?:tk\s+)?groups?)?\b",
        t2,
    ) or re.search(r"\b(\d+)\s+(?:males? and \d+ females?|per sex)(?: per group)?", t2)
    # Animals per time point (sparse sampling, different animals at each time point):
    # "(4/animals/time point)", "4 animals per time point", "4/timepoint" -> that many per group each time.
    tp = re.search(
        rf"\b(\d+)\s*(?:/\s*)?(?:{ANIMAL}\s*)?(?:/|per|at each|for each)\s*(?:each\s+)?time\s*-?\s*points?\b",
        t2,
    )
    if m and re.search(r"/\s*sex\s*/\s*(?:tk\s+)?groups?|/\s*sex", m.group(0)):
        sel.n_per_sex_group = int(m.group(1))
    elif tp:
        sel.n_per_group = int(tp.group(1))
    else:
        m = re.search(
            rf"\b(\d+)\s+{ANIMAL}\s*(?:/|per|in each|from each|of each)\s*(?:the\s+)?groups?\b",
            t2,
        ) or re.search(r"\b(\d+)\s*(?:/|per)\s*groups?\b", t2)
        if m:
            sel.n_per_group = int(m.group(1))

    # Cohorts: "TK assigned animals", "main study animals", "recovery animals", "TK groups",
    # "13-week test systems", "26-week group", "(13 weeks test systems only)", "interim animals".
    found = []
    for k, rx in COHORT_WORDS.items():
        if (  # noqa: SIM102 - kept as in the hand-over
            (loose and re.search(rx, t2))
            or re.search(
                rf"(?:{rx})(?:\s+(?:study|assigned|phase|groups?))*\s*(?:{ANIMAL}|groups?|study|assigned|phase)",
                t2,
            )
            or re.search(
                rf"(?:{ANIMAL})\s+(?:assigned (?:to|for) )?(?:the )?(?:{rx})", t2
            )
        ):
            if k not in sel.exclude_cohorts:
                found.append(k)
    tail = (
        r""
        if loose
        else rf"(?:(?:main|interim|study|dosing|phase|treatment)\s+)*(?:{ANIMAL}|groups?|phase|only|necropsy|interim)"
    )
    for mm in re.finditer(
        r"\b(\d+)\s*-?\s*(weeks?|wks?|months?|days?)\b\s*(?:\(\s*\d+\s*months?\s*\)\s*)?"
        + tail,
        t2,
    ):
        unit = mm.group(2)
        tok = f"{mm.group(1)}{'wk' if unit.startswith('w') else 'mo' if unit.startswith('mo') else 'd'}"
        if tok.endswith("d") and "interim" not in t2[mm.start() : mm.end() + 12]:
            continue
        found.append("interim" if tok.endswith("d") else tok)
    for mm in re.finditer(
        r"\b(?:phase|stage|part)\s*(\d+|[ivx]+|[a-d])\b(?:\s*\([^)]*\))?"
        + ("" if loose else rf"\s+(?:{ANIMAL}|groups?|dogs|study)"),
        t2,
    ):
        found.append(f"phase{mm.group(1)}")
    if re.search(r"\b(?:all )?(?:the )?remaining\b", t2):
        found.append("remaining")
    if (
        re.search(r"\bassigned (?:animals|test systems)\b|\(assigned\b", t2)
        and not found
    ):
        found.append("assigned")
    if found:
        sel.cohorts = list(dict.fromkeys(found))

    # Groups: "Groups 2-5", "Group 1", "groups 1 and 5".
    gs: list[int] = []
    for m in re.finditer(
        r"\bgroups?\s+(\d+(?:\s*(?:-|to|through)\s*\d+(?![\d/]))?"
        r"(?:\s*(?:,|\band\b|&|-|to)\s*\d+(?:\s*(?:-|to|through)\s*\d+(?![\d/]))?"
        r"(?![\d/]|\s*(?:samples?|animals?|test systems?|/|males?|females?)))*)",
        t2,
    ):
        g, problem = group_list(m.group(1), max_group)
        gs += [x for x in g if x not in gs]
        if problem:
            problems.append(problem)
    if gs:
        sel.groups = sorted(gs)

    # Sexes.
    if re.search(r"\bmales? only\b|\bonly males?\b", t2):
        sel.sexes = ["M"]
    elif re.search(r"\bfemales? only\b|\bonly females?\b", t2):
        sel.sexes = ["F"]
    return sel, problems


__all__ = ["parse_selector", "group_list", "day_list"]
