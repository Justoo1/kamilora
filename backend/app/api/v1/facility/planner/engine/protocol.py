"""Reading a study PROTOCOL (owner, 2026-11-23).

A protocol says the same things as a design, laid out differently: numbered headings with
sub-headings, label/value tables ("Collection Interval", "Number of Animals"), a
"Days and Timepoints" grid of x / - per group, and pages of administration (approvals,
personnel, test article, shipping, reporting) that are not scheduled work.

``to_design_html`` rewrites the protocol's canonical HTML into the design layout the reader
already understands ("HEADING: text" sections, the group table) and keeps only what can be
scheduled. ``read_protocol`` reads that, so a protocol and a design give comparable study models
(see ``compare.py``). Nothing here is specific to one company's template beyond the headings
listed below, which are data and easy to extend.
"""

from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from .blocks import Document, Para, Table, parse_html, to_canonical_html

# Protocol heading (normalised, full match) -> design heading. None = not scheduled work (dropped).
SECTION_MAP: list[tuple[str, str | None]] = [
    (r"(experimental|study) design", "_GROUPS"),
    (r"(animal|individual) (body )?weights?", "BODY WEIGHTS"),
    (
        r"formulations? preparation( instructions)?|dose prep(aration)?",
        "DOSE FORMULATION PREPARATION",
    ),
    (r"feeding schedule|diet( and drinking water)?", None),
    (r"(blood |plasma |pk |tk |bioanalysis )?sample collection.*", "TOXICOKINETICS"),
    (r"test system|animals?|test animals?|species", "SPECIES/NUMBER"),
    (r"(proposed )?study schedule|schedule|study dates", "_SCHEDULE"),
    (
        r"administration of (the )?(dose )?formulations?|dose administration|dosing|test article administration",
        "DOSE ROUTE/ FREQUENCY",
    ),
    (
        r"(preparation of )?(the )?dos(e|ing) formulations?( preparation)?|formulation preparation",
        "DOSE FORMULATION PREPARATION",
    ),
    (r"(dose )?formulation analysis( sampling)?", "_FORMULATION_ANALYSIS"),
    (
        r"mortality( checks?)?|mortality/moribundity( checks?)?|viability( checks?)?|cage ?side observations?",
        "CAGESIDE OBSERVATIONS",
    ),
    (
        r"detailed (clinical )?(observations?|examinations?)|physical examinations?",
        "DETAILED CLINICAL OBSERVATIONS",
    ),
    (r"clinical observations?|clinical signs", "CLINICAL OBSERVATIONS"),
    (r"(individual )?body ?weights?", "BODY WEIGHTS"),
    (r"(individual )?food (consumption|intake)", "FOOD CONSUMPTION"),
    (r"ophthalm\w*( examinations?)?", "OPHTHALMOLOGY"),
    (r"electrocardiogra\w*|ecgs?", "ECG"),
    (r"body temperature", "BODY TEMPERATURE"),
    (
        r"(bioanalysis|toxicokinetic|pharmacokinetic|tk|pk) (sample )?collection.*|blood collection.*(tk|pk|kinetic).*",
        "TOXICOKINETICS",
    ),
    (r".*biomarker.*", "BIOMARKERS"),
    (r"terminal procedures|unscheduled.*|animals to be euthanized.*", None),
    (r"clinical pathology( evaluations?)?", "CLINICAL PATHOLOGY"),
    (r"urin(alysis|e collection)", "URINALYSIS"),
    (r"scheduled (euthanasia|necropsy)|necropsy", "NECROPSY"),
    (r"synovial fluid.*|.*cartilage collection", "TOXICOKINETICS"),
]
# Sub-headings that stay inside the section above them (lists of analytes, tissues, methods).
INSIDE = re.compile(
    r"hematology|haematology|serum chemistry|coagulation|urinalysis parameters|macroscopic examination|"
    r"tissue collection( and preservation)?|organ weights|bone marrow smears?|histology|microscopic examination|"
    r"toxicokinetic evaluation|disposition|coagulation( parameters)?|urinalysis parameters",
    re.I,
)
# Label/value rows kept (the value says when / who); everything else in such tables is dropped.
KEEP_KV = re.compile(
    r"species|strain(/breed)?|breed|collection interval|days and timepoints|number of animals|necropsy days?|main study animals|"
    r"frequency( and duration)?|method of administration|duration|interval\(s\)|time ?points?",
    re.I,
)
DROP_KV = re.compile(
    r"site of collection|target blood volume|blood volume|anticoagulant|sample (handling|processing|"
    r"storage|shipment|analysis|disposition)|storage conditions|comments|dose site|method of euthanasia",
    re.I,
)

# Protocol wording -> design wording the timing reader already knows.
REWRITES: list[tuple[str, object]] = [
    (
        r"at least once (?:during|prior to) the (?:acclimation|pre-?treatment|pre-?test|dosing)(?:/[\w-]+)? (?:period|phase)",
        "pretest",
    ),
    (r"at least once prior to (?:the )?dosing (?:phase|period)", "pretest"),
    (r"(?:all (?:main study )?animals )?prior to (?:the )?dosing phase", "pretest"),
    (r"study day 1 \(prior to dosing\)", "prior to dosing on Day 1"),
    (
        r"(?:all surviving animals )?(?:on the day of|at the time of|prior to) (?:the )?(?:main study )?scheduled "
        r"(?:main study )?necropsy",
        "day of scheduled necropsy",
    ),
    (r"(\d+)\s*-?\s*hours?\s*post\s*-?\s*dos(?:e|ing)", r"\1 hours post-dose"),
    (r"study days?\s", "Days "),
    (r"unscheduled observations?,? if noted", ""),
    (r"to include spare animals[^.]*", ""),
    (r"exceptions include[^.]*\.", ""),
    (r"on these days, a minimum of one [^.]*\.", ""),
    (r"when twice.daily checks are conducted[^.]*\.", ""),
    (
        r"(?:at minimum,\s*)?all (main study )?(animals )?will (be observed|have [\w ]+ recorded) as follows:?",
        r"All \1animals:",
    ),
    # "all Phase I and Phase II animals", "all main study (primary and recovery) and TK animals (as
    # applicable)", "food consumption will be measured ... for all main study animals as follows:"
    (
        r"(?:at minimum,\s*)?(?:[\w ,]{0,80}? for )?all ((?:phase [ivx\d]+ (?:and phase [ivx\d]+ )?)?(?:main study )?)"
        r"(?:\([^)]*\) )?(?:and tk )?animals(?: \([^)]*\))? will (?:be observed|be evaluated|have [\w ]+ recorded)?"
        r"(?: as follows)?(?: \([^)]*\))?:|(?:at minimum,\s*)?[\w ,]{0,80}? for all (main study )?(?:\([^)]*\) )?animals as follows:",
        lambda m: "All main study animals:"
        if "main study" in (m.group(0) or "").lower()
        and " tk " not in (m.group(0) or "").lower()
        else "All animals:",
    ),
    (r"first and last preparation", "the first and last preparation"),
    (
        r"(?:will be weighed )?(?:on )?the morning of (?:the )?(?:dose administration|dosing)",
        "prior to dosing on each dosing day",
    ),
]

MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "jan",
            "feb",
            "mar",
            "apr",
            "may",
            "jun",
            "jul",
            "aug",
            "sep",
            "oct",
            "nov",
            "dec",
        ],
        1,
    )
}


@dataclass
class ProtocolFacts:
    """What the protocol states outright that isn't part of the study model."""

    dates: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # "dose_start" -> {"M": iso, "F": iso, "all": iso}
    notes: list[str] = field(default_factory=list)


def _norm(h: str) -> str:
    h = re.sub(r"[–—]", "-", h.lower())
    h = re.sub(r"\([^)]*\)", " ", h)  # "(Phase II Only)", "(DFA)", "(ECG)"
    return re.sub(r"\s+", " ", h).strip(" :.-")


# Sub-headings that name a study phase ("Phase I", "Phase II: 10-Day Repeat BID ..."): the text
# under them still belongs to the section above.
PHASE_HEADING = re.compile(r"phase [ivx\d]+\b.*", re.I)


def _map(heading: str) -> str | None | bool:
    """Design heading, None (drop), or True (stays inside the current section)."""
    h = _norm(heading)
    if INSIDE.fullmatch(h):
        return True
    for rx, target in SECTION_MAP:
        if re.fullmatch(rx, h):
            return target
    return None


def _rewrite(text: str) -> str:
    t = text
    for rx, rep in REWRITES:
        t = re.sub(rx, rep, t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" ;,")


def _date(text: str) -> str | None:
    m = re.search(r"(\d{1,2})\s*([A-Za-z]{3})[a-z]*\s*(\d{4})", text)
    if not m or m.group(2).lower()[:3] not in MONTHS:
        return None
    try:
        return date(
            int(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1))
        ).isoformat()
    except ValueError:
        return None


def _schedule(text: str, facts: ProtocolFacts) -> None:
    for key, rx in (
        ("arrival", r"animal arrival\)?|experimental starting date"),
        ("dose_start", r"dose initiation|first dose|dosing start"),
        ("necropsy", r"euthanasia|necropsy|termination"),
    ):
        m = re.search(
            rf"(?:{rx})\s*:?(.*?)(?=(?:experimental|dose initiation|euthanasia|necropsy|draft report|$))",
            text,
            re.I | re.S,
        )
        if not m:
            continue
        part = m.group(1)
        by_sex = {}
        for sex, w in (("M", r"males?"), ("F", r"females?")):
            mm = re.search(
                rf"\b{w}\s*:?\s*(\d{{1,2}}\s*[A-Za-z]{{3,9}}\s*\d{{4}})", part, re.I
            )
            if mm and _date(mm.group(1)):
                by_sex[sex] = _date(mm.group(1))
        if not by_sex and _date(part):
            by_sex["all"] = _date(part)
        if by_sex:
            facts.dates[key] = by_sex


def _grid_sentences(t: Table) -> list[str]:
    """A "Days and Timepoints" grid (rows = groups, x = collected) as design sentences."""
    header_rows = [
        r
        for r in range(t.nrows)
        if not re.match(r"^\s*(\d+(\s*[-–,&]\s*\d+)*|all)\s*$", t.text(r, 0), re.I)
    ]
    data_rows = [r for r in range(t.nrows) if r not in header_rows]
    if not data_rows:
        return []
    labels, kinds = [], []
    for c in range(t.ncols):
        parts = [t.text(r, c) for r in header_rows]
        labels.append(parts[-1] if parts else "")
        upper = " ".join(parts[:-1]).lower()
        kinds.append("time" if "time" in upper else "day" if "day" in upper else "")
    out = []
    for r in data_rows:
        groups = t.text(r, 0).strip()
        days, times = [], []
        for c in range(1, t.ncols):
            if t.text(r, c).strip().lower() != "x":
                continue
            lab = re.sub(
                r"([a-z])[¹²³\d]$", r"\1", labels[c].strip()
            )  # "144h1" (footnote 1) -> "144h"
            lab = re.sub(r"(\d)(?=[a-zA-Z])", r"\1 ", lab)
            mm = re.match(
                r"^(-?\d+)\(M\)/(-?\d+)\(F\)", labels[c].replace(" ", ""), re.I
            )
            if (
                mm
            ):  # "-4(M)/-5(F)": the same calendar day when females start a day later
                days.append(mm.group(1))
            elif kinds[c] != "time" and re.match(r"^-?\d+$", lab.strip()):
                days.append(lab.strip())
            elif kinds[c] == "time" or re.search(r"\b(min|h|hr|hours?)\b", lab, re.I):
                times.append(lab.strip())
        who = f"Group {groups}" if re.fullmatch(r"\d+", groups) else f"Groups {groups}"
        if days:
            out.append(
                f"{who}: Days {', '.join(days[:-1]) + ' and ' + days[-1] if len(days) > 1 else days[0]}"
            )
        if times:
            out.append(
                f"{who}: {', '.join(times[:-1]) + ' and ' + times[-1] if len(times) > 1 else times[0]} post-dose"
            )
    return out


TIMES_HEADER = re.compile(
    r"collection times?|sampling times?|time ?points?|times? \(post-?dose\)", re.I
)


def _times_sentences(t: Table, groups: list[str]) -> list[str]:
    """A sample table with a "Collection Times (postdose)" column, one row per group or cohort:
    "Group 1: 5 min, 15 min and 24 h post-dose". Rows are numbered by their first cell when it is a
    group or cohort number, else in order (when there is one row per group)."""
    heads = [t.text(0, c) for c in range(t.ncols)]
    col = next(
        (
            c
            for c, h in enumerate(heads)
            if re.search(r"collection|sampling", h, re.I) and TIMES_HEADER.search(h)
        ),
        next(
            (
                c
                for c, h in enumerate(heads)
                if TIMES_HEADER.search(h) and not re.search(r"volume", h, re.I)
            ),
            None,
        ),
    )
    if col is None:
        return []
    rows = [r for r in range(1, t.nrows) if t.text(r, col).strip()]
    out = []
    for i, r in enumerate(rows):
        m = re.match(
            r"^\s*(?:cohort|group)?\s*(\d+(?:\s*[-–,&]\s*\d+)*)\s*$", t.text(r, 0), re.I
        )
        label = m.group(1) if m else (groups[i] if len(rows) == len(groups) else None)
        times = re.sub(r"\(terminal\)|\(.*?\)", "", t.text(r, col))
        times = re.sub(
            r"(\d)\s*(min|h|hr|hours?)\b", r"\1 \2", times, flags=re.I
        ).strip(" ,;")
        if not times:
            continue
        who = (
            (
                f"Group {label}"
                if label and re.fullmatch(r"\d+", label)
                else f"Groups {label}"
            )
            if label
            else "All animals"
        )
        out.append(f"{who}: {times} post-dose")
    return out


def _header_class(text: str) -> str | None:
    t = text.lower()
    for cls, rx in (
        ("total", r"total"),
        ("volume", r"volume"),
        ("conc", r"conc"),
        ("dose", r"dose|level"),
        ("route", r"route"),
        ("treatment", r"treatment|test article|article"),
        ("females", r"female"),
        ("males", r"\bmale|number of|animals|\bn\b"),
        ("group", r"group"),
    ):
        if re.search(rx, t):
            return cls
    return None


def _flat_group_rows(t: Table) -> tuple[dict[str, str], list[dict[str, str]]]:
    """(class -> header text, rows as class -> value) for one group table."""
    first = next(
        (r for r in range(t.nrows) if re.match(r"^\s*\d+\s*$", t.text(r, 0))), t.nrows
    )
    heads: dict[str, str] = {}
    cols: dict[int, str] = {}
    for c in range(t.ncols):
        leaf = t.text(first - 1, c) if first > 0 else ""
        upper = " ".join(t.text(r, c) for r in range(max(0, first - 1)))
        cls = _header_class(leaf) or _header_class(upper)
        if re.search(r"female", leaf, re.I):
            cls = "females"
        elif re.search(r"\bmales?\b", leaf, re.I):
            cls = "males"
        if c == 0:
            cls = "group"
        if cls and cls not in heads:
            whole = " ".join(
                dict.fromkeys(x for r in range(first) if (x := t.text(r, c).strip()))
            )
            heads[cls] = (
                "Group"
                if cls == "group"
                else "Males"
                if cls == "males"
                else "Females"
                if cls == "females"
                else _plain_header(whole if cls == "dose" else (leaf or whole))
            )
            cols[c] = cls
    rows = [
        {cls: t.text(r, c) for c, cls in cols.items()}
        for r in range(first, t.nrows)
        if re.match(r"^\s*\d+\s*$", t.text(r, 0))
    ]
    return heads, rows


def _merged_group_table(tables: list[Table]) -> str:
    """Group tables of several study phases as one plain table (the reader reads one)."""
    order = [
        "group",
        "treatment",
        "route",
        "dose",
        "conc",
        "volume",
        "males",
        "females",
    ]
    heads: dict[str, str] = {}
    rows: list[dict[str, str]] = []
    for t in tables:
        h, r = _flat_group_rows(t)
        for k, v in h.items():
            heads.setdefault(k, v)
        rows += r
    cols = [k for k in order if k in heads]
    out = [
        "<tr>" + "".join(f"<td>{_html.escape(heads[k])}</td>" for k in cols) + "</tr>"
    ]
    for row in rows:
        out.append(
            "<tr>"
            + "".join(f"<td>{_html.escape(row.get(k, ''))}</td>" for k in cols)
            + "</tr>"
        )
    return "<table>" + "".join(out) + "</table>"


COHORT_ROW = re.compile(r"^\s*(?:cohort|group)\s*(\d+)\b", re.I)


def _sex_counts(text: str) -> tuple[str, str]:
    m = re.search(r"(?:n\s*=\s*)?(\d+)\s*(?:males?\b|m\b)", text, re.I)
    f = re.search(r"(?:n\s*=\s*)?(\d+)\s*(?:females?\b|f\b)", text, re.I)
    return (m.group(1) if m else "0", f.group(1) if f else "0")


def _cohort_table_html(t: Table) -> str | None:
    """A design table laid out by cohort ("Cohort / N / Sex" | "Cohort 1: N=2 male, N=2 female")
    as a plain group table: Group | ... | Males | Females."""
    if not re.search(r"cohort", t.text(0, 0), re.I):
        return None
    rows = [r for r in range(1, t.nrows) if COHORT_ROW.match(t.text(r, 0))]
    if not rows:
        return None
    keep = [
        c
        for c in range(1, t.ncols)
        if not re.match(r"\s*vehicle\b", t.text(0, c), re.I)
    ]
    head = ["Group"] + [t.text(0, c) for c in keep] + ["Males", "Females"]
    out = [
        "<tr>"
        + "".join(f"<td>{_html.escape(_plain_header(h))}</td>" for h in head)
        + "</tr>"
    ]
    for r in rows:
        n = COHORT_ROW.match(t.text(r, 0)).group(1)
        males, females = _sex_counts(t.text(r, 0))
        vals = [n] + [t.text(r, c) for c in keep] + [males, females]
        out.append(
            "<tr>" + "".join(f"<td>{_html.escape(v)}</td>" for v in vals) + "</tr>"
        )
    return "<table>" + "".join(out) + "</table>"


def _plain_header(text: str) -> str:
    """Only the dose LEVEL column says "dose": volume and concentration columns lose the word."""
    if re.search(r"volume", text, re.I):
        return re.sub(r"\bdose\s*", "", text, flags=re.I).strip() or text
    if re.search(r"concentrat", text, re.I):
        return re.sub(
            r"\bdose\s*",
            "",
            re.sub(r"concentrat\s*ion|concentration", "Conc.", text, flags=re.I),
            flags=re.I,
        )
    if re.fullmatch(r"\s*dose\s*(mg/kg|ml/kg)\s*", text, re.I) and "ml" in text.lower():
        return "Volume (mL/kg)"
    return text


def _is_kv_table(t: Table) -> bool:
    if t.ncols != 2 or t.nrows < 1:
        return False
    labels = [t.text(r, 0).strip() for r in range(t.nrows)]
    if len(set(x.lower() for x in labels if x)) < len([x for x in labels if x]):
        return False  # a label used twice ("Plasma", "Plasma"): rows of a table, not labels
    return sum(
        1 for x in labels if x and len(x.split()) <= 6 and not re.match(r"^\d", x)
    ) >= max(1, t.nrows - 1)


def _kv_tables_as_paras(blocks: list) -> list:
    """Two-column label/value tables ("Collection Interval | Days 1 and 7") as "Label: value"
    paragraphs, as a PDF's are read; lines a cell sets apart are joined with "; "."""
    out: list = []
    for b in blocks:
        if isinstance(b, Table) and _is_kv_table(b):
            for r in range(b.nrows):
                cell = b.at(r, 1)
                if cell is None or cell.row != r:
                    continue
                label = b.text(r, 0).strip().rstrip(":")
                value = "; ".join(x.strip() for x in cell.lines if x.strip())
                if value:
                    out.append(Para(text=f"{label}: {value}" if label else value))
            continue
        out.append(b)
    return out


def to_design_html(canonical: str) -> tuple[str, ProtocolFacts]:
    doc: Document = parse_html(canonical)
    facts = ProtocolFacts()
    out: list[str] = []
    title_done = False
    current: str | None = None  # design heading of the section being filled
    body: list[str] = []
    group_table_done = False
    skipping = False  # inside a sub-list (analytes, tissues): its text isn't scheduling
    lead: str | None = None  # "All main study animals:" waiting for its bullet items
    phases: set[str] = (
        set()
    )  # study phases named in sub-headings or "all Phase I animals"
    group_numbers: list[
        str
    ] = []  # from the group table, to number per-group sample rows
    group_tables: list[Table] = []  # one per study phase
    group_table_at = -1

    def flush() -> None:
        nonlocal body
        if current == "_SCHEDULE" and body:
            _schedule(
                " ".join(body), facts
            )  # a date's label and value can sit on separate lines
        if current and current not in ("_GROUPS", "_SCHEDULE") and body:
            text = (
                _rewrite(
                    ". ".join(x.rstrip(". ") for x in body if x.strip()) + "."
                ).rstrip(".")
                + "."
            )
            out.append(
                f"<p><strong>{_html.escape(current)}:</strong> {_html.escape(text)}</p>"
            )
        body = []

    for b in _kv_tables_as_paras(doc.blocks):
        if isinstance(b, Para):
            text = b.text.strip()
            lb = b.lead_bold.strip()
            if not title_done:
                out.append(f"<p>{_html.escape(text)}</p>")
                title_done = True
                continue
            if lb and lb.endswith(":") and text.rstrip(":") == lb.rstrip(":"):
                if PHASE_HEADING.fullmatch(_norm(lb)) and current:
                    phases.add(re.match(r"phase ([ivx]+|\d+)", _norm(lb)).group(1))
                    continue  # "Phase I" / "Phase II": the section above goes on
                target = _map(lb.rstrip(":"))
                if current == "DOSE FORMULATION ANALYSIS" and re.search(
                    r"analysis$", _norm(lb)
                ):
                    target = True if not re.search(r"biomarker", lb, re.I) else target
                if target is True:
                    skipping = True  # a sub-list inside the current section: its text is dropped
                    continue
                skipping = False
                if lead:
                    body.append(lead)
                    lead = None
                flush()
                current = target if target is not None else None
                if current == "_FORMULATION_ANALYSIS":
                    current = "DOSE FORMULATION ANALYSIS"
                continue
            if current is None or skipping:
                continue
            if current == "_SCHEDULE":
                body.append(text)
                continue
            kv = re.match(r"^([A-Z][\w /()'-]{1,40}?):\s+(.*)$", text)
            if kv and DROP_KV.search(kv.group(1)):
                continue
            if kv and KEEP_KV.search(kv.group(1)):
                label, value = kv.group(1), kv.group(2)
                if re.search(r"see the table below", value, re.I):
                    continue
                if current == "TOXICOKINETICS" and re.search(
                    r"number of animals", label, re.I
                ):
                    continue  # the grid already says which groups
                body.append(
                    f"{label}: {value}"
                    if re.search(r"number of animals", label, re.I)
                    else value
                )
                continue
            if re.search(r"^x\s*=\s*sample|not applicable", text, re.I):
                continue
            # "... observed as follows:" then short bullet lines: one sentence.
            if lead is not None and len(text) < 90 and not text.endswith("."):
                lead += (", " if not lead.endswith(":") else " ") + text
                continue
            if lead is not None:
                body.append(lead)
                lead = None
            if text.endswith(":") or re.search(r"as follows:?$", text, re.I):
                lead = text
                continue
            body.append(text)
            continue
        # Tables
        if lead is not None:
            body.append(lead)
            lead = None
        t = b
        head = " ".join(t.row_texts(0)).lower()
        looks_like_groups = (
            "group" in head or re.match(r"cohort", head)
        ) and re.search(
            r"male|female|number of|animals|\bn\b",
            " ".join(" ".join(t.row_texts(r)) for r in range(min(3, t.nrows))).lower(),
        )
        if group_table_done and looks_like_groups and current == "_GROUPS":
            group_tables.append(
                t
            )  # the next phase's groups ("Phase II" after "Phase I")
            out[group_table_at] = _merged_group_table(group_tables)
            group_numbers = [
                m.group(1)
                for g in group_tables
                for r in range(g.nrows)
                if (m := re.match(r"^\s*(\d+)\b", g.text(r, 0)))
            ]
            continue
        if not group_table_done and looks_like_groups:
            flush()
            group_table_at, group_tables = len(out), [t]
            out.append(_cohort_table_html(t) or _table_html(t))
            group_numbers = [
                m.group(1)
                for r in range(t.nrows)
                if (
                    m := re.match(
                        r"^\s*(?:cohort|group)?\s*(\d+)\b", t.text(r, 0), re.I
                    )
                )
            ]
            group_table_done = True
            continue
        if current == "TOXICOKINETICS" and any(
            TIMES_HEADER.search(t.text(0, c)) for c in range(t.ncols)
        ):
            body.extend(_times_sentences(t, group_numbers))
            continue
        if current == "TOXICOKINETICS" or (
            current and "group" in head and re.search(r"\b(min|h)\b", head)
        ):
            body.extend(_grid_sentences(t))
            continue
        if current == "DOSE FORMULATION ANALYSIS":
            vals = {
                t.text(r, c)
                for r in range(t.nrows)
                for c in range(t.ncols)
                if re.search(
                    r"prep\w*|dos(e|ing) day|each (day|week)", t.text(r, c), re.I
                )
                and len(t.text(r, c)) < 80
            }
            body.extend(
                f"Samples will be collected at {v[0].lower() + v[1:]}"
                for v in sorted(vals)
            )
            continue
        if current == "DOSE FORMULATION PREPARATION":
            cols = [
                c for c in range(t.ncols) if re.search(r"frequency", t.text(0, c), re.I)
            ]
            vals = {
                t.text(r, c) for c in cols for r in range(1, t.nrows) if t.text(r, c)
            }
            if vals:
                body.append(
                    "Dosing formulations will be prepared "
                    + "; ".join(sorted(vals)).lower()
                )
            continue
    if lead:
        body.append(lead)
    flush()
    phases |= {
        m.lower() for m in re.findall(r"\bphase ([ivx]+|\d+)\b", canonical, re.I)
    }
    roman = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}
    phases = {roman.get(p, p) for p in phases}
    if len(phases) > 1:
        facts.notes.append(
            f"This protocol has {len(phases)} study phases. Their groups and timings were read "
            "together: check each phase in the Study model."
        )
    if (
        facts.dates.get("dose_start")
        and len(set(facts.dates["dose_start"].values())) > 1
    ):
        facts.notes.append("Dosing starts on different days for males and females.")
    return "\n".join(out), facts


def _table_html(t: Table) -> str:
    """The group table, with headers made plain: only the dose LEVEL column says "dose"."""
    first_data = next(
        (r for r in range(t.nrows) if re.match(r"^\s*\d+\s*$", t.text(r, 0))), t.nrows
    )
    rows = []
    for r in range(t.nrows):
        cells = []
        for c in range(t.ncols):
            cell = t.at(r, c)
            if cell is None or cell.row != r or cell.col != c:
                continue
            attrs = (f' rowspan="{cell.rowspan}"' if cell.rowspan > 1 else "") + (
                f' colspan="{cell.colspan}"' if cell.colspan > 1 else ""
            )
            text = cell.text
            if r < first_data:
                text = _plain_header(text)
            cells.append(f"<td{attrs}>{_html.escape(text)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return "<table>" + "".join(rows) + "</table>"


def read_protocol(content: bytes | str, filename: str = "", library=None):
    """(canonical HTML of the protocol, design-style HTML, study model, facts)."""
    from .library import LIBRARY
    from .reader import Reader

    if isinstance(content, bytes) and (
        filename.lower().endswith(".docx") or content[:2] == b"PK"
    ):
        from .blocks import docx_to_html

        canonical = docx_to_html(content, headings=True)
    else:
        canonical = to_canonical_html(content, filename)
    design_html, facts = to_design_html(canonical)
    model = Reader(parse_html(design_html), library or LIBRARY).read()
    # "toxicokinetic animals" in a study without a separate TK set means every animal.
    # Procedures the reader adds by default when a design doesn't mention them are not what the
    # protocol says: leave them out, so they never show as differences.
    model.procedures = [
        p for p in model.procedures if p.source.section != "library default"
    ]
    kinds = {c.kind for c in model.cohorts}
    for p in model.procedures:
        if p.who.cohorts and not any(
            k in kinds or k in {c.key for c in model.cohorts} for k in p.who.cohorts
        ):
            facts.notes.append(
                f"{p.name}: the protocol names {', '.join(p.who.cohorts)} animals, which this study "
                "doesn't have as a separate set; read as all animals."
            )
            p.who.cohorts = None
    facts.notes = list(dict.fromkeys(facts.notes))  # each note once
    return canonical, design_html, model, facts


def looks_like_protocol(canonical: str) -> bool:
    t = re.sub(r"<[^>]+>", " ", canonical[:20000]).lower()
    return bool(re.search(r"\bprotocol\b", t)) and bool(
        re.search(r"study director|test facility|sponsor", t)
    )


_ = datetime  # (kept for callers that format dates)
