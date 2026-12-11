"""The group table: groups, cohorts (Main / Recovery / TK ...) × sex counts,
dose, article, route and any other per-group columns.

Each column gets a header path built from every header row, so
"Number of Test systems / Main (Day 92) / Male Female" spanning two columns
becomes Main-Male and Main-Female with end day 92. Columns are then
classified by what their path and values look like.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .blocks import Table

GROUP_CELL = re.compile(r"^\s*(?:group\s*)?(\d{1,2})\s*([*†‡#a-z]{0,2})\s*$", re.I)
SEX_TOKEN = re.compile(r"^(males?|m|females?|f)$", re.I)
COHORTS = [
    ("tk", r"\btk\b|toxicokinetic|\bsatellite tk\b"),
    ("recovery", r"\brecovery\b|reversal"),
    ("tissue", r"tissue collection|tissue"),
    ("satellite", r"\bsatellite\b"),
    ("pk", r"\bpk\b"),
    ("interim", r"\binterim\b"),
    ("main", r"\bmain\b|toxicity|core|\d+\s*-?\s*(?:weeks?|wks?|months?)\b"),
]
GENERIC = re.compile(
    r"^(?:number of|no\.? of)?\s*(?:animals?|test systems?|subjects|n)?\s*$|^number of$",
    re.I,
)
COUNT_VALUE = re.compile(r"^\s*(\d{1,4}|-|–|—|n/?a|none|0)?\s*$", re.I)


@dataclass
class Column:
    index: int
    path: list[str]
    kind: str = "extra"  # group | count | dose | dose_day | article | route | phase | sampling | extra
    sex: str | None = None
    cohort: str | None = None  # key, e.g. "main", "recovery", "13_week_main"
    cohort_kind: str | None = (
        None  # main | recovery | tk | interim | tissue | satellite | pk
    )
    cohort_label: str | None = None  # as written, e.g. "13-Week Main"
    end_day: int | None = None
    unit: str | None = None
    marker: str = ""  # "*" in the header

    @property
    def label(self) -> str:
        return " / ".join(self.path)


@dataclass
class GroupTable:
    table: Table
    header_rows: int
    columns: list[Column]
    rows: list[int]  # grid row index of each group row
    numbers: list[int]
    labels: list[str]
    shared_counts: bool = False  # count cells merged down over every group (crossover)
    problems: list[str] = field(default_factory=list)

    def value(self, row_i: int, col: Column) -> str:
        return self.table.text(self.rows[row_i], col.index)


def _sex_of(word: str) -> str | None:
    w = word.lower()
    if w in ("m", "male", "males"):
        return "M"
    if w in ("f", "female", "females"):
        return "F"
    return None


def find(tables: list[Table]) -> GroupTable | None:
    best = None
    for t in tables:
        gt = _interpret(t)
        if gt and (best is None or len(gt.numbers) > len(best.numbers)):
            best = gt
            if any(c.kind == "count" for c in gt.columns):
                break
    return best


def _first_data_row(t: Table) -> int | None:
    for r in range(t.nrows):
        first = t.text(r, 0)
        if GROUP_CELL.match(first) and t.at(r, 0) is not None and t.at(r, 0).row == r:
            return r
    return None


def _interpret(t: Table) -> GroupTable | None:
    if t.ncols < 2:
        return None
    first = _first_data_row(t)
    if first is None or first == 0:
        return None
    header_text = " ".join(
        t.text(r, c) for r in range(first) for c in range(t.ncols)
    ).lower()
    if "group" not in header_text:
        return None
    rows, numbers, labels = [], [], []
    for r in range(first, t.nrows):
        cell = t.at(r, 0)
        m = GROUP_CELL.match(t.text(r, 0))
        if not m or cell is None or cell.row != r:
            continue
        rows.append(r)
        numbers.append(int(m.group(1)))
        labels.append(t.text(r, 0).strip())
    columns = _columns(t, first)
    gt = GroupTable(t, first, columns, rows, numbers, labels)
    _classify(gt)
    return gt


def _columns(t: Table, header_rows: int) -> list[Column]:
    width = t.ncols
    paths: list[list[str]] = [[] for _ in range(width)]
    markers = ["" for _ in range(width)]
    for r in range(header_rows):
        c = 0
        while c < width:
            cell = t.at(r, c)
            if cell is None or not cell.lines:
                c += 1
                continue
            lines = list(cell.lines)
            span = cell.colspan if cell.col == c else 1
            # "Male Female" / "M F" as the last line of a cell spanning the sex columns.
            last = lines[-1].split()
            split_sex = (
                span > 1 and len(last) == span and all(SEX_TOKEN.match(x) for x in last)
            )
            for k in range(span):
                cc = c + k
                if cc >= width:
                    break
                own = lines[:-1] + [last[k]] if split_sex else lines
                for ln in own:
                    ln = ln.strip()
                    if ln and ln not in paths[cc]:
                        paths[cc].append(ln)
                stars = re.findall(r"\*+", " ".join(lines))
                if stars:
                    markers[cc] = max(stars, key=len)
            c += max(1, span)
    # Plain-text tables (v1 stored designs): a header row shorter than the data,
    # with "M F" at the end of a cell - expand those cells into one column per sex.
    data_width = max(
        (
            sum(
                1 for c in range(width) if t.at(r, c) is not None and t.text(r, c) != ""
            )
            for r in range(header_rows, t.nrows)
        ),
        default=width,
    )
    header_cells = [paths[c] for c in range(width) if paths[c]]
    if header_rows == 1 and len(header_cells) < data_width:
        expanded: list[list[str]] = []
        for path in header_cells:
            label = " ".join(path)
            words = label.split()
            k = 0
            while k < len(words) and SEX_TOKEN.match(words[-1 - k]):
                k += 1
            if k >= 2:
                base = words[: len(words) - k]
                for w in words[len(words) - k :]:
                    expanded.append(base + [w] if base else [w])
            else:
                expanded.append(path)
        if len(expanded) == data_width:
            paths = [
                [" ".join(p[:-1]), p[-1]]
                if len(p) > 1 and SEX_TOKEN.match(p[-1])
                else p
                for p in expanded
            ]
            paths += [[] for _ in range(width - len(paths))]
            markers = [
                max(re.findall(r"\*+", " ".join(p)) or [""], key=len) for p in paths
            ]
    return [
        Column(i, [x for x in paths[i] if x], marker=markers[i]) for i in range(width)
    ]


def _is_count(values: list[str]) -> bool:
    vals = [v for v in values]
    return (
        bool(vals)
        and all(COUNT_VALUE.match(v or "") for v in vals)
        and any(re.search(r"\d", v or "") for v in vals)
    )


def _classify(gt: GroupTable) -> None:
    t = gt.table
    for col in gt.columns:
        p = " ".join(col.path).lower()
        values = [t.text(r, col.index) for r in gt.rows]
        if col.index == 0:
            col.kind = "group"
            continue
        if not col.path and not any(values):
            col.kind = "empty"
            continue
        words = re.findall(r"[a-z]+", p)
        sex = _sex_of(words[-1]) if words else None
        if sex is None:
            sex = (
                next((_sex_of(w) for w in reversed(words) if _sex_of(w)), None)
                if len(words) <= 6
                else None
            )
        m = re.search(r"\(?\bday\s*(\d+)\)?", p)
        cohort = next((k for k, rx in COHORTS if re.search(rx, p)), None)
        if re.search(r"dos(e|ing) days?|day of dos", p):
            col.kind = "dose_day"
        elif (
            sex or cohort or re.search(r"number|animals|test systems|\bn\b|\bno\.", p)
        ) and _is_count(values):
            col.kind = "count"
            col.sex = sex
            label = _cohort_label(col.path)
            col.cohort_label = label or (cohort or "main").title()
            col.cohort_kind = (
                next((k for k, rx in COHORTS if re.search(rx, label.lower())), None)
                if label
                else None
            )
            col.cohort_kind = col.cohort_kind or cohort or "main"
            col.cohort = _slug(label) if label else col.cohort_kind
            col.end_day = int(m.group(1)) if m else None
        elif re.search(r"\broute\b|administration", p):
            col.kind = "route"
        elif re.search(r"\bdose\b|mg/kg|dose level|concentration", p):
            col.kind = "dose"
            u = re.search(
                r"(mg/kg(?:/day)?|mg/kg/day|µg/kg|ug/kg|mg/m2|mg/animal|ppm|mg)", p
            )
            col.unit = u.group(1) if u else None
        elif (
            values
            and any(values)
            and all(
                re.search(r"\b(?:phase|stage|part)\s*(?:\d+|[ivx]+|[a-d])\b", v.lower())
                for v in values
                if v
            )
        ):
            col.kind = "study_phase"  # "Phase 1 (dose escalation)" / "Phase 2"
        elif (
            values
            and any(values)
            and all(re.search(r"\(?\s*days?\s*\d", v.lower()) for v in values if v)
        ):
            col.kind = "phase"
        elif (
            re.search(r"phase", p)
            and values
            and all(
                re.search(
                    r"control|vehicle|sham|low|mid|high|dose|placebo|test article|untreated",
                    v.lower(),
                )
                for v in values
                if v
            )
        ):
            col.kind = "article"  # "Treatment Phase: Control / Low Dose / ..." names the treatment
        elif re.search(r"phase", p):
            col.kind = "phase"
        elif re.search(
            r"test article|treatment|article|test item|compound|formulation|vehicle|material",
            p,
        ):
            col.kind = "article"
        elif re.search(r"blood|sampl|collection|bleed", p):
            col.kind = "sampling"
        else:
            col.kind = "extra"
    # Counts merged down over every group row: the same animals in every group (crossover).
    counts = [c for c in gt.columns if c.kind == "count"]
    if counts and len(gt.rows) > 1:
        merged = all(
            t.at(gt.rows[0], c.index) is not None
            and all(t.at(r, c.index) is t.at(gt.rows[0], c.index) for r in gt.rows)
            for c in counts
        )
        gt.shared_counts = merged


def _cohort_label(path: list[str]) -> str:
    """ "Number of Test systems / Main 26WK* / Male" -> "Main 26WK"."""
    parts = []
    for el in path:
        words = el.split()
        while words and SEX_TOKEN.match(words[-1].strip("*")):
            words.pop()
        txt = " ".join(words).replace("*", "").replace("^()", "").strip()
        txt = re.sub(r"\^\(\)|\^\(\s*\)", "", txt).strip(" ^")
        txt = re.sub(
            r"^(?:number of|no\.? of)\s*(?:animals?|test systems?|subjects)?\s*",
            "",
            txt,
            flags=re.I,
        ).strip()
        if not txt or GENERIC.match(txt):
            continue
        parts.append(txt)
    label = " ".join(parts)
    return re.sub(r"\s+", " ", label).strip()


def _slug(label: str) -> str:
    s = re.sub(r"\(\s*day\s*\d+\s*\)", "", label.lower())
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "main"


def count_value(s: str) -> int:
    m = re.search(r"\d+", s or "")
    return int(m.group(0)) if m else 0


ROUTES = [
    ("tablet", r"tablets?"),
    ("capsule", r"capsules?"),
    ("diet", r"\bdiet\b|dietary|in feed|feed admix"),
    ("drinking_water", r"drinking water"),
    ("gavage", r"gavage|\bp\.?o\.?\b|oral|\bog\b"),
    ("iv_infusion", r"infusion"),
    ("iv_bolus", r"\bi\.?v\.?\b|intravenous|bolus"),
    ("sc", r"\bs\.?c\.?\b|subcutaneous|subq"),
    ("im", r"\bi\.?m\.?\b|intramuscular"),
    ("ip", r"\bi\.?p\.?\b|intraperitoneal"),
    ("ia", r"\bi\.?a\.?\b|intra-?articular"),
    ("intranasal", r"intranasal"),
    ("inhalation", r"inhal"),
    ("dermal", r"dermal|topical|cutaneous"),
    ("ocular", r"ocular|intravitreal|topical ocular"),
    ("intrathecal", r"intrathecal"),
]


def route_method(text: str) -> str:
    t = (text or "").lower()
    for key, rx in ROUTES:
        if re.search(rx, t):
            return key
    return "other" if t.strip() else ""
