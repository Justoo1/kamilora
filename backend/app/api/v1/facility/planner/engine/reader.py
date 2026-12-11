"""Design → study model.

1. blocks (``blocks.py``) → group table (``grouptable.py``) → groups, cohorts
2. other tables (e.g. "Sample Collection") → procedures
3. sections (``sections.py``) → library entries (``library.py``) → handlers:
   species, regimen, procedures (timing + who), necropsy/ends, milestones
4. defaults the design leaves open → decisions with a default
5. count checks (``checks.py``)

Nothing is guessed silently: every default is a ``Question`` and every
sentence not understood is kept in ``model.unread``.
"""

from __future__ import annotations

import re
from typing import Any

from . import grouptable
from .blocks import Document, Table, read_document
from .library import LIBRARY, Entry, Library
from .model import (
    Check,
    Cohort,
    DietSegment,
    Dose,
    Group,
    Milestone,
    Procedure,
    Regimen,
    Rule,
    Selector,
    Source,
    Species,
    StudyModel,
)
from .sections import Layout, Section, layout, sentences
from .selectors import group_list, parse_selector
from .timing import day_list, default_timepoints, normalize, parse_timing

READER_VERSION = 5  # 5: counted PK time points get planned times; dotted b.i.d./t.i.d.
SAMPLING_KEYS = ("blood_pk", "blood_ada", "blood_biomarker")

COHORT_LABEL = {
    "main": "Main",
    "recovery": "Recovery",
    "tk": "TK",
    "tissue": "Tissue collection",
    "satellite": "Satellite",
    "pk": "PK",
    "interim": "Interim",
}


def read(
    content: bytes | str, filename: str = "", library: Library | None = None
) -> tuple[str, StudyModel]:
    """(canonical HTML, model)."""
    html, doc = read_document(content, filename)
    return html, Reader(doc, library or LIBRARY).read()


class Reader:
    def __init__(self, doc: Document, library: Library):
        self.doc = doc
        self.lib = library
        self.m = StudyModel(reader_version=READER_VERSION)
        self.lay: Layout = layout(doc)
        self._pid = 0
        self.max_group: int | None = None
        self.sampling_tables: list[Procedure] = []
        self.necropsy_read = False
        self.phase_starts: dict[str, tuple] = {}
        self.phase_relative_ends: set[str] = set()
        self._formulation_done: set[int] = set()

    # ── helpers ──
    def pid(self, key: str) -> str:
        self._pid += 1
        return f"{key}-{self._pid}"

    def add_proc(
        self,
        key: str,
        rules: list[Rule],
        who: Selector | None = None,
        source: Source | None = None,
        name: str | None = None,
        **details,
    ) -> Procedure:
        e = self.lib.get(key)
        p = Procedure(
            self.pid(key),
            key,
            name or e.name,
            rules,
            who or Selector(),
            dict(details),
            source or Source(),
        )
        self.m.procedures.append(p)
        return p

    def unread(self, section: str, text: str) -> None:
        if text.strip():
            self.m.unread.append(Source(section, text.strip()))

    # ── main ──
    def read(self) -> StudyModel:
        m = self.m
        m.title = self.lay.title
        self._glp(m.title)
        gt = grouptable.find(self.doc.tables)
        if gt:
            self._groups(gt)
        else:
            m.ask(
                "no_group_table",
                "error",
                "No group table was found. Add the groups and animal numbers.",
            )
        for t in self.doc.tables:
            if gt is None or t is not gt.table:
                self._other_table(t)
        for s in self.lay.sections:
            self._section(s)
        for p in self.lay.loose:
            self.unread("", p.text)
        self._finish()
        self._footnote_counts()
        from .checks import run_checks

        run_checks(m, self.lib)
        return m

    # ── study level ──
    def _glp(self, text: str) -> None:
        t = text.lower()
        if re.search(r"\bnon[- ]?glp\b", t):
            self.m.glp = False
        elif re.search(r"\bglp\b", t) and self.m.glp is None:
            self.m.glp = True

    # ── group table ──
    def _groups(self, gt: grouptable.GroupTable) -> None:
        m = self.m
        self.max_group = max(gt.numbers) if gt.numbers else None
        cols = gt.columns
        notes = self.lay.footnotes.get(gt.table.index, [])
        cohorts: dict[str, Cohort] = {}
        for i, num in enumerate(gt.numbers):
            label = gt.labels[i]
            g = Group(
                number=num,
                label=label,
                source=Source(
                    "group table", " | ".join(gt.table.row_texts(gt.rows[i]))
                ),
            )
            for col in cols:
                v = gt.value(i, col)
                if col.kind == "count":
                    key = col.cohort or "main"
                    c = cohorts.get(key)
                    if c is None:
                        kind = col.cohort_kind or "main"
                        label = col.cohort_label or COHORT_LABEL.get(kind, kind.title())
                        if label.lower() == kind:
                            label = COHORT_LABEL.get(kind, label)
                        c = Cohort(
                            key,
                            label,
                            kind if kind in COHORT_LABEL else "other",
                            end_day=col.end_day,
                            source=Source("group table", col.label),
                        )
                        cohorts[key] = c
                    if col.end_day and not c.end_day:
                        c.end_day = col.end_day
                    n = grouptable.count_value(v)
                    sexes = [col.sex] if col.sex else ["M"]
                    if col.sex is None:
                        m.ask(
                            "sex_unknown",
                            "decision",
                            f"The column '{col.label}' doesn't say the sex; read as males.",
                            Source("group table", col.label),
                            options=["Males", "Females", "Half each"],
                            default="Males",
                        )
                    for sx in sexes:
                        c.counts.setdefault(num, {"M": 0, "F": 0})[sx] += n
                elif col.kind == "dose":
                    g.dose = _dose(v, col.unit)
                elif col.kind == "article":
                    g.article = v
                elif col.kind == "route":
                    g.route = v
                    g.method = grouptable.route_method(v)
                    cond = re.search(r"\b(fasted|fed)\b", v, re.I)
                    if cond:
                        g.condition = cond.group(1).lower()
                elif col.kind == "dose_day":
                    g.extras["dose_day"] = v
                elif col.kind == "study_phase" and v:
                    pm = re.search(
                        r"\b(?:phase|stage|part)\s*(\d+|[ivx]+|[a-d])\b", v, re.I
                    )
                    if pm:
                        m.phases.setdefault(pm.group(1).lower(), []).append(num)
                        g.extras["phase"] = v
                elif col.kind in ("phase", "sampling", "extra") and v:
                    key = (
                        col.label if col.kind == "extra" else f"{col.kind}:{col.label}"
                    )
                    if key in g.extras:
                        key = f"{key} ({col.index})"
                    g.extras[key] = v
            # Footnote marked on the row ("2*").
            mark = re.sub(r"[\d\s]", "", label)
            if mark:
                g.footnote = _footnote_for(
                    mark,
                    notes,
                    single=sum(1 for x in gt.labels if re.sub(r"[\d\s]", "", x)) == 1,
                )
            m.groups.append(g)
        # Cohorts with a "*" / "**" header get their footnote: "* 4Week Interim Necropsy on Day 29 ...".
        marked = _marker_notes(notes)
        self.end_sources: dict[str, tuple[int, str]] = {}
        for col in cols:
            if col.kind == "count" and col.marker and col.cohort in cohorts:
                c = cohorts[col.cohort]
                note = marked.get(col.marker) or _footnote_for(
                    col.marker, notes, single=True, prefer_header=True
                )
                if not note:
                    continue
                c.note = note
                dm = re.search(
                    r"necrops\w*\s+(?:on\s+)?day\s+(\d+)|\bday\s+(\d+)", note, re.I
                )
                if dm and len(re.findall(r"\bdays?\s+\d+", note, re.I)) == 1:
                    day = int(dm.group(1) or dm.group(2))
                    if c.end_day and c.end_day != day:
                        m.ask(
                            f"end_conflict_{c.key}",
                            "error",
                            f"{c.label}: the table says Day {c.end_day}, its footnote says Day {day}.",
                            Source("group table", note),
                        )
                    c.end_day = c.end_day or day
                    self.end_sources[c.key] = (day, "table footnote")
        for c in cohorts.values():
            if c.end_day and c.key not in self.end_sources:
                self.end_sources[c.key] = (c.end_day, "group table")
        m.cohorts = list(cohorts.values())
        if (
            len(m.phases) > 1
        ):  # animals of each study phase are their own set (own start, own end)
            m.cohorts = _split_by_phase(
                m.cohorts,
                m.phases,
                {g.number: g.extras.get("phase", "") for g in m.groups},
            )
        m.shared_animals = gt.shared_counts
        for c in m.cohorts:
            for g in m.groups:
                c.counts.setdefault(g.number, {"M": 0, "F": 0})
        # Dose-day column with lists ("1, 4, 8, 11", "1-7"): per-group dose days, with escalation
        # steps when the dose cell lists as many doses ("10 / 30 / 100 / 300").
        if any("dose_day" in g.extras for g in m.groups) and not all(
            re.fullmatch(r"\s*\d+\s*", g.extras.get("dose_day", "")) for g in m.groups
        ):
            for g in m.groups:
                days = day_list(normalize(g.extras.pop("dose_day", "")))
                doses = _dose_list(g.dose.text)
                steps = _steps(days, doses, g.dose.unit) if len(doses) > 1 else []
                if steps and len(doses) != len(days):
                    m.ask(
                        f"steps_{g.number}",
                        "error",
                        f"Group {g.label}: {len(doses)} doses ({g.dose.text}) but {len(days)} dose days.",
                        g.source,
                    )
                m.regimens.append(
                    Regimen(
                        groups=[g.number],
                        days=days,
                        steps=steps,
                        method=g.method,
                        phase=m.phase_of(g.number),
                        infusion=_infusion(g.route),
                        source=Source(
                            "group table",
                            f"Group {g.label}: dose days {', '.join(map(str, days))}",
                        ),
                    )
                )
        elif any("dose_day" in g.extras for g in m.groups):
            days_ok = True
            if days_ok:
                for g in m.groups:
                    d = int(g.extras.pop("dose_day"))
                    m.regimens.append(
                        Regimen(
                            groups=[g.number],
                            days=[d],
                            method=g.method,
                            source=Source(
                                "group table", f"Group {g.label}: dose day {d}"
                            ),
                        )
                    )
                if gt.shared_counts:
                    m.ask(
                        "crossover",
                        "note",
                        "Crossover: the same animals are dosed in each group on that group's dose day.",
                        Source("group table", "; ".join(notes)),
                    )
        # Diet phases from the table: "TA(day 1-4)", "Normal (day 5-7)".
        self._table_phases()
        for g in m.groups:
            if g.dose.tbd:
                m.ask(
                    f"dose_tbd_{g.number}",
                    "note",
                    f"Group {g.label}: dose level is TBD.",
                    g.source,
                )
        # Footnotes not attached anywhere are kept as unread text.
        used = {g.footnote for g in m.groups} | {c.note for c in m.cohorts}
        if marked and all(v in used for v in marked.values()):
            used |= set(notes)
        for col in (
            cols
        ):  # "*= a 7-day washout between doses" belongs to the "Dose Days*" column
            if col.marker and col.kind != "count":
                note = _footnote_for("*", notes, single=False)
                if note:
                    m.stated.setdefault("table_notes", {})[col.label] = note
                    used.add(note)
        for n in notes:
            bare = re.sub(r"^\s*[*†‡·•\-]+\s*=?\s*", "", n)
            if bare not in used and n not in used:
                self.unread("footnote", n)

    def _table_phases(self) -> None:
        segs_by_group: dict[int, list[DietSegment]] = {}
        for g in self.m.groups:
            for k, v in list(g.extras.items()):
                if not k.startswith("phase:"):
                    continue
                mm = re.search(
                    r"^(.*?)\(?\s*days?\s*(\d+)\s*(?:-|–|to)\s*(\d+)\s*\)?", v, re.I
                )
                if mm:
                    label = mm.group(1).strip(" (") or "Treatment"
                    treated = not re.search(
                        r"normal|control|basal|standard|untreated|vehicle", label, re.I
                    )
                    segs_by_group.setdefault(g.number, []).append(
                        DietSegment(int(mm.group(2)), int(mm.group(3)), label, treated)
                    )
                    del g.extras[k]
        if segs_by_group:
            for gnum, segs in segs_by_group.items():
                segs.sort(key=lambda s: s.first_day)
                treated = [
                    d
                    for s in segs
                    if s.treated
                    for d in range(s.first_day, s.last_day + 1)
                ]
                g = self.m.group(gnum)
                self.m.regimens.append(
                    Regimen(
                        groups=[gnum],
                        days=treated,
                        continuous=True,
                        segments=segs,
                        method=g.method if g else "diet",
                        source=Source(
                            "group table",
                            "; ".join(
                                f"{s.label} days {s.first_day}-{s.last_day}"
                                for s in segs
                            ),
                        ),
                    )
                )

    # ── other tables ──
    def _other_table(self, t: Table) -> None:
        header = [x.lower() for x in t.row_texts(0)]
        joined = " ".join(header)
        if not re.search(r"time|collection|sampl", joined):
            caption = self.lay.labels.get(t.index, "")
            self.unread(caption or "table", " / ".join(t.row_texts(0)))
            return
        col = {
            k: next((i for i, h in enumerate(header) if re.search(rx, h)), None)
            for k, rx in {
                "group": r"group",
                "matrix": r"matrix|sample type",
                "anticoag": r"anticoag",
                "volume": r"volume",
                "days": r"\bdays?\b",
            }.items()
        }
        col["times"] = next(
            (
                i
                for i, h in enumerate(header)
                if re.search(r"times|collection time|time ?points?$", h)
                and "volume" not in h
            ),
            None,
        )
        if col["times"] is None:
            col["times"] = next(
                (i for i, h in enumerate(header) if "time" in h and "volume" not in h),
                None,
            )
        hours = "h" in re.findall(
            r"\(([^)]*)\)", header[col["times"]] if col["times"] is not None else ""
        ) or bool(
            re.search(
                r"\(h\b|hours?|\bh postdose",
                header[col["times"]] if col["times"] is not None else "",
            )
        )
        for r in range(1, t.nrows):
            cells = t.row_texts(r)
            if not any(cells):
                continue
            times = cells[col["times"]] if col["times"] is not None else ""
            tm = parse_timing(times, hours_default=hours)
            groups, problem = (
                group_list(cells[col["group"]], self.max_group)
                if col["group"] is not None
                else ([], None)
            )
            rules = tm.rules
            if col["days"] is not None and cells[col["days"]]:
                days = day_list(normalize(cells[col["days"]]))
                rules = [
                    Rule(
                        "days", days=days, relation="postdose", timepoints=tm.timepoints
                    )
                ]
            p = self.add_proc(
                "blood_pk",
                rules,
                Selector(groups=groups or None),
                Source(self.lay.labels.get(t.index, "sample table"), " | ".join(cells)),
                matrix=cells[col["matrix"]] if col["matrix"] is not None else "",
                anticoagulant=cells[col["anticoag"]]
                if col["anticoag"] is not None
                else "",
                volume=cells[col["volume"]] if col["volume"] is not None else "",
                timepoints=tm.timepoints,
            )
            self.sampling_tables.append(p)
            if problem:
                self.m.ask(f"groups_{p.id}", "error", problem, p.source)

    # ── sections ──
    def _section(self, s: Section) -> None:
        entries = self.lib.match_heading(s.heading)
        src = Source(s.heading, s.text)
        mm = re.search(r"end of (?:the )?study \(day (\d+)\)", normalize(s.text))
        if mm:
            self.m.stated["end_of_study_day"] = int(mm.group(1))
        if not entries:
            self._unknown_section(s)
            return
        for e in entries:
            if e.not_if and re.search(e.not_if, s.text, re.I):
                self.m.ask(
                    f"note_{e.key}_{s.index}",
                    "note",
                    f"'{s.heading}' describes feeding, not {e.name.lower()}: kept as a note.",
                    src,
                )
                continue
            handler = getattr(self, f"_s_{e.key}", None)
            if handler is not None:
                handler(s, e, src)
            elif (
                e.category
                in ("observation", "measurement", "exam", "sampling", "lab", "surgery")
                or e.key == "infusion_checks"
            ):
                self._procedure_section(s, e, src)
            elif e.category == "necropsy_addon":
                self.m.stated.setdefault("necropsy_addons", []).append(
                    {"key": e.key, "text": s.text}
                )
            elif e.category == "milestone":
                self._milestone(s, e, src)
            elif e.key == "option":
                self.m.ask(
                    f"option_{s.index}",
                    "note",
                    f"'{s.heading}' is an optional add-on priced separately; it isn't scheduled unless the sponsor "
                    "orders it.",
                    src,
                )
            else:
                self.m.stated.setdefault("notes", []).append(
                    {"heading": s.heading, "text": s.text}
                )

    def _unknown_section(self, s: Section) -> None:
        # Try the body: "BLOOD COLLECTION ... will be collected" etc.
        for e in self.lib.entries:
            if (
                e.body
                and e.category in ("sampling", "lab", "exam", "measurement")
                and any(re.search(rx, s.text, re.I) for rx in e.body)
            ):
                tm = parse_timing(s.text)
                if tm.found:
                    self._procedure_section(s, e, Source(s.heading, s.text))
                    self.m.ask(
                        f"guessed_{s.index}",
                        "decision",
                        f"'{s.heading}' isn't a known section; read as {e.name}.",
                        Source(s.heading, s.text),
                        options=[
                            f"Yes, {e.name}",
                            "Something else (add it to the procedure library)",
                        ],
                        default=f"Yes, {e.name}",
                    )
                    return
        self.m.ask(
            f"unknown_{s.index}",
            "decision",
            f"Section '{s.heading}' isn't in the procedure library. Is it work to schedule?",
            Source(s.heading, s.text),
            options=[
                "Not scheduled work (keep as a note)",
                "Add it to the procedure library",
            ],
            default="Not scheduled work (keep as a note)",
        )
        self.unread(s.heading, s.text)

    # species / number
    def _s_species(self, s: Section, e: Entry, src: Source) -> None:
        m = self.m
        sp, strain = self.lib.species_for(s.text + " " + m.title)
        age = re.search(
            r"(\d+\s*(?:-|–|to)\s*\d+\s*-?\s*(?:weeks?|wks?|months?|days?)(?:\s+old)?(?:\s+at start)?|\d+\s*(?:weeks?|months?)\s+old)",
            s.text,
            re.I,
        )
        label = None
        mm = re.search(
            r"([A-Z][\w\-]*(?:\s+[A-Za-z\-/]+){0,2}\s+(?:rats?|mice|mouse|dogs?|minipigs?|pigs?|monkeys?|rabbits?))",
            s.text,
        )
        if mm:
            label = mm.group(1)
        m.species = Species(
            name=sp.key if sp else None,
            label=label or (sp.label if sp else None),
            strain=strain,
            age=age.group(1) if age else None,
            naive=True if re.search(r"na[iï]ve", s.text, re.I) else None,
            source=src,
        )
        t = normalize(s.text)
        stated: dict[str, Any] = {}
        for mm in re.finditer(r"(\d+)\s*/\s*sex(?:\s*/\s*group)?\s+on study", t):
            stated["per_sex"] = int(mm.group(1))
            if "/group" in mm.group(0).replace(" ", ""):
                m.ask(
                    "per_sex_group_wording",
                    "note",
                    f"'{mm.group(0)}' is probably the total per sex (not per group).",
                    src,
                )
        for mm in re.finditer(r"(\d+)\s+(males?|females?)(?:\s+on study)?\b", t):
            if re.search(r"\d+\s*/\s*sex", t[max(0, mm.start() - 8) : mm.start()]):
                continue
            prev = t[max(0, mm.start() - 12) : mm.start()]
            if re.search(r"/\s*$|per\s*$", prev):
                continue
            key = "M" if mm.group(2).startswith("m") else "F"
            if not re.search(r"/\s*group|group", t[mm.end() : mm.end() + 8]):
                stated[key] = stated.get(key, 0) + int(mm.group(1))
        mm = re.search(r"\bn\s*=\s*(\d+)", t)
        if mm:
            stated["total"] = int(mm.group(1))
        sp_m = re.search(
            r"(\d+)\s*/\s*sex\s*(?:spares?|extra)|\+?\s*(\d+)\s*spares?|(\d+)\s*/\s*spare",
            t,
        )
        if sp_m:
            n = next(int(x) for x in sp_m.groups() if x)
            stated["spares"] = (
                {"per_sex": n}
                if "/sex" in sp_m.group(0).replace(" ", "")
                else {"total": n}
            )
        mm = re.search(r"(\d+)\s*/\s*sex\s*(?:extra|spares?)", t)
        if mm:
            stated["spares"] = {"per_sex": int(mm.group(1))}
        # Per-cohort statements: "3/sex TK Groups 1 and 2", "6/sex/group TK groups 2-5", "5/sex recovery groups 1 and 5".
        cohort_rx = "|".join(k for k in ("main", "recovery", "tk", "tissue"))
        for mm in re.finditer(
            rf"(\d+)\s*(?:/\s*sex|males?)(?:\s*/\s*groups?)?\s*/?\s*({cohort_rx})?\s*(?:groups?)?\s*"
            rf"(\d+(?![\d/])(?:\s*(?:-|,|\band\b)\s*\d+(?![\d/]|\s*/))*)?",
            t,
        ):
            n, cohort, gl = int(mm.group(1)), mm.group(2), mm.group(3)
            if not cohort and not gl:
                continue
            groups, problem = group_list(gl, self.max_group) if gl else (None, None)
            stated.setdefault("cohort_statements", []).append(
                {
                    "n": n,
                    "per": "male" if "male" in mm.group(0) else "sex",
                    "cohort": cohort or "main",
                    "groups": groups,
                    "text": mm.group(0).strip(),
                    "problem": problem,
                }
            )
        m.stated.update(stated)
        if not sp:
            m.ask(
                "species",
                "error",
                "The species isn't named. Which species is this study in?",
                src,
                options=[x.label for x in self.lib.species],
            )

    def _s_protocol(self, s: Section, e: Entry, src: Source) -> None:
        self.m.protocol = s.text.strip()
        self._glp(s.text)

    # dosing → regimen
    def _s_dosing(self, s: Section, e: Entry, src: Source) -> None:
        m = self.m
        t = normalize(s.text)
        if (
            re.search(r"see dosing table|see (the )?(group|study) (design )?table", t)
            and m.regimens
        ):
            self._dosing_notes(s, t)
            return
        # "Phase 1: ... Phase 2: ..." - each study phase is read on its own, for its own groups.
        for phase, text in _phase_segments(s.text):
            groups = m.phases.get(phase) if phase else None
            self._dosing_segment(text, groups, phase, Source(s.heading, text))
        self._dosing_notes(s, t)

    def _dosing_segment(
        self, text: str, groups: list[int] | None, phase: str, src: Source
    ) -> None:
        m = self.m
        t = normalize(text)
        days: list[int] = []
        per_day = _per_day(t)
        iv = re.search(
            r"(\d+(?:\.\d+)?)\s*(?:hours?|h)\s*apart|every (\d+(?:\.\d+)?)\s*(?:hours?|h)\b",
            t,
        )
        interval = float(iv.group(1) or iv.group(2)) if iv else None
        rec = re.search(
            r"(\d+)[\s-]*days?\s+recovery|recovery (?:period|phase) of (\d+) days", t
        )
        recovery_days = int(rec.group(1) or rec.group(2)) if rec else None
        wo = re.search(
            r"(\d+)[\s-]*days?\s+wash-?out|wash-?out (?:period )?of (?:at least )?(\d+) days",
            t,
        )
        washout = int(wo.group(1) or wo.group(2)) if wo else None
        cond = re.search(
            r"[^.;]*(?:only if|provided (?:that )?|if (?:the )?(?:previous|prior|preceding) (?:dose|level)|"
            r"based on (?:the )?tolerability|pending (?:review|tolerability)|if tolerated)[^.;]*",
            t,
        )
        infusion = _infusion(text)
        off = re.search(
            r"start\w*\s+(?:at least |approximately |about )?(\d+) days? after (?:the )?(?:last|final) "
            r"(?:phase|stage|part)\s*(\w+) dose",
            t,
        )
        off_day = re.search(
            r"(?:phase|stage|part)\s*\w+ (?:will )?(?:start|begin)s? on (?:study )?day (\d+)",
            t,
        )
        # Dosing lengths, maybe per cohort: "for 28 days for the interim animals and 91 days for all other
        # animals", "for 91 consecutive days and 182 consecutive days (26-week group)".
        lengths: list[tuple[int, str]] = []
        for mm in re.finditer(
            r"(?<!every )(?<!least )(\d+)\s+(?:consecutive\s+)?(?:days|doses)(?!\s*(?:recovery|after|before|prior|apart|wash))"
            r"(?:\s*\(([^)]*)\)|\s+for\s+(?:the\s+)?([^,;.]*?)(?=\s+and\s+\d|[,;.]|\s+followed|$))?",
            t,
        ):
            lengths.append(
                (int(mm.group(1)), (mm.group(2) or mm.group(3) or "").strip())
            )
        cohort_days: dict[str, int] = {}
        base = None
        kinds = [c.kind for c in m.cohorts]
        for n, who in lengths:
            sel, _ = (
                parse_selector(who, self.max_group, kinds, loose=True)
                if who
                else (None, None)
            )
            specific = [
                tok
                for tok in ((sel.cohorts if sel else None) or [])
                if tok not in ("remaining",)
            ]
            targets = [c for c in m.cohorts if c.matches(specific)] if specific else []
            if targets and not re.search(r"\ball other|\bremaining", who):
                for c in targets:
                    cohort_days[c.key] = n
            else:
                base = n if base is None else max(base, n)
        if lengths:
            longest = max([n for n, _ in lengths])
            days = list(range(1, longest + 1))
            if (
                base is not None and base < longest
            ):  # the base length applies to the other main/interim cohorts
                for c in m.cohorts:
                    if c.kind in ("main", "interim"):
                        cohort_days.setdefault(c.key, base)
        elif re.search(r"\bsingle\b|\bonce\b(?! daily)|one dose", t):
            days = [1]
        mm2 = re.search(r"(?:study )?days? (\d+)\s*(?:-|to|through)\s*(\d+)", t)
        if not days and mm2 and not re.search(r"escalat", t):
            days = list(range(int(mm2.group(1)), int(mm2.group(2)) + 1))
        diet = bool(re.search(r"\bdiet\b|dietary|in (?:the )?feed|drinking water", t))
        staggered = bool(re.search(r"respective day 1|staggered", t))
        segs: list[DietSegment] = []
        for mm3 in re.finditer(
            r"(treatment|treated|test|ta|normal|control|basal|standard) diet[^.;]*?(?:study )?days? (\d+)\s*(?:-|to)\s*(\d+)",
            t,
        ):
            treated = mm3.group(1) not in ("normal", "control", "basal", "standard")
            segs.append(
                DietSegment(
                    int(mm3.group(2)), int(mm3.group(3)), mm3.group(1).title(), treated
                )
            )
        if diet and segs and not days:
            days = [
                d
                for sg in segs
                if sg.treated
                for d in range(sg.first_day, sg.last_day + 1)
            ]
        # Per-group methods: "by oral tablets (Group 2) and Oral Gavage (Group 1 and Groups 3-5)".
        for mm4 in re.finditer(
            r"(oral tablets?|tablets?|capsules?|oral gavage|gavage|diet|intravenous|subcutaneous)\s*\(\s*(groups?[^)]*)\)",
            t,
        ):
            gl, _ = group_list(re.sub(r"groups?", "", mm4.group(2)), self.max_group)
            for gn in gl:
                g = m.group(gn)
                if g and not g.method:
                    g.method = grouptable.route_method(mm4.group(1))
        method = grouptable.route_method(t)
        if m.regimens and all(r.continuous for r in m.regimens) and diet:
            for r in m.regimens:  # the table gave the diet phases already
                r.staggered = r.staggered or staggered
            return
        # Dose escalation, per sentence (a sentence may name its groups): "escalating doses ... on Days 1, 4,
        # 8 and 11", "escalated every 3 days: 50, 150, 500 and 1000 mg/kg/day (Days 1-3, 4-6, 7-9 and 10-12)".
        per_group: dict[int | None, dict] = {}
        for sent in sentences(text):
            st = normalize(sent)
            sel, _ = parse_selector(sent, self.max_group, kinds)
            target = tuple(sel.groups) if sel.groups else None
            doses = _escalation_doses(st)
            ranges = [
                (int(a), int(b))
                for a, b in re.findall(
                    r"(\d+)\s*-\s*(\d+)",
                    (
                        re.search(r"days?\s+((?:\d+\s*-\s*\d+\s*(?:,|and)?\s*)+)", st)
                        or [None, ""]
                    )[1],
                )
            ]
            if doses:
                every = re.search(r"every (\d+) days", st)
                single = re.search(
                    r"\bon (?:study )?days?\s+(\d+(?:\s*(?:,\s*and|,|\band\b)\s*\d+)+)",
                    st,
                )
                if not ranges and every:
                    n = int(every.group(1))
                    ranges = [(1 + i * n, (i + 1) * n) for i in range(len(doses))]
                if not ranges and single:
                    ranges = [(d, d) for d in day_list(single.group(1))]
                unit = (
                    re.search(r"(mg/kg/day|mg/kg|µg/kg|ug/kg|mg/m2)", st)
                    or [None, None]
                )[1]
                steps = _steps([], doses, unit, ranges)
                if len(doses) != len(ranges):
                    m.ask(
                        f"steps_{src.section}_{len(m.questions)}",
                        "error",
                        f"Dose escalation: {len(doses)} dose levels but {len(ranges)} dosing periods.",
                        Source(src.section, sent),
                    )
                per_group.setdefault(target, {})["steps"] = steps
                per_group[target]["days"] = [
                    d for a, b in ranges for d in range(a, b + 1)
                ]
            elif target and (ranges or re.search(r"\bdays?\s+\d", st)):
                dd = [d for a, b in ranges for d in range(a, b + 1)] or day_list(
                    (re.search(r"days?\s+([\d ,and-]+)", st) or [None, ""])[1]
                )
                if dd:
                    per_group.setdefault(target, {})["days"] = dd
        if (
            not days
            and not per_group
            and not any(
                r
                for r in m.regimens
                if groups is None or (r.groups and set(r.groups) <= set(groups))
            )
        ):
            days = [1]
            m.ask(
                "dose_days",
                "decision",
                "The design doesn't say how many days animals are dosed; scheduled as a single dose on Day 1.",
                src,
                options=["Single dose (Day 1)", "Enter the dose days"],
                default="Single dose (Day 1)",
            )
        # Update the regimens these groups already have (from the table), or make one.
        targets = [
            r
            for r in m.regimens
            if not (r.continuous and r.segments)
            and (
                groups is None
                or (r.groups is not None and set(r.groups) <= set(groups))
            )
        ]
        if not targets:
            m.regimens = [r for r in m.regimens if r.continuous and r.segments]
            if not m.regimens:
                targets = [Regimen(groups=groups, days=days, method=method, source=src)]
                m.regimens.extend(targets)
        for r in targets:
            r.per_day = max(r.per_day, per_day)
            r.interval_h = r.interval_h or interval
            r.recovery_days = r.recovery_days or recovery_days
            r.cohort_days.update(cohort_days)
            r.staggered = r.staggered or staggered
            r.washout_days = r.washout_days or washout
            r.conditional = r.conditional or (cond.group(0).strip() if cond else "")
            r.phase = r.phase or phase
            if infusion and (
                r.infusion is None or (infusion.duration_h or infusion.continuous)
            ):
                r.infusion = infusion
            if days and not r.days:
                r.days = days
            if not r.method:
                r.method = method
            for key, spec in per_group.items():
                if (
                    key is None
                    or (r.groups and set(r.groups) & set(key))
                    or (r.groups is None and len(per_group) == 1)
                ):
                    if spec.get("steps"):
                        r.steps = spec["steps"]
                    if spec.get("days"):
                        r.days = spec["days"]
        # Groups named in a sentence that share an "all groups" regimen get their own.
        for key, spec in per_group.items():
            if key is None:
                continue
            shared = next((r for r in m.regimens if r.groups is None), None)
            if shared is not None:
                own = Regimen(
                    groups=list(key),
                    days=spec.get("days") or list(shared.days),
                    per_day=shared.per_day,
                    interval_h=shared.interval_h,
                    steps=spec.get("steps", []),
                    washout_days=shared.washout_days,
                    conditional=shared.conditional,
                    infusion=shared.infusion,
                    method=shared.method,
                    phase=shared.phase,
                    source=src,
                )
                m.regimens.insert(0, own)
                shared.steps = [] if spec.get("steps") else shared.steps
        own_groups = {g for r in m.regimens if r.groups for g in r.groups}
        if own_groups and all(g.number in own_groups for g in m.groups):
            m.regimens = [
                r
                for r in m.regimens
                if r.groups is not None or (r.continuous and r.segments)
            ]
        if phase and (off or off_day):
            for r in targets:
                r.offset = -1  # resolved in _finish: placeholder marks "stated"
            self.phase_starts[phase] = (
                ("after", off.group(2), int(off.group(1)))
                if off
                else ("day", None, int(off_day.group(1)))
            )
        for g in m.groups:
            if not g.method:
                g.method = method
        if staggered:
            m.ask(
                "stagger",
                "decision",
                "Animals start on 'their respective Day 1' (staggered starts). Set the start date per group/sex on the Dose dates step.",
                src,
            )

    def _dosing_notes(self, s: Section, t: str) -> None:
        if re.search(r"transferred to (?:the )?colony|returned to (?:the )?colony", t):
            for c in self.m.cohorts:
                c.end_kind = "transfer"
        mm = re.search(r"end of study \(day (\d+)\)", normalize(s.text))
        if mm:
            self.m.stated["end_of_study_day"] = int(mm.group(1))

    # formulation
    def _s_formulation_prep(self, s: Section, e: Entry, src: Source) -> None:
        self._formulation(s, src)

    def _s_formulation_sampling(self, s: Section, e: Entry, src: Source) -> None:
        self._formulation(s, src)

    def _formulation(self, s: Section, src: Source) -> None:
        if s.index in self._formulation_done:
            return
        self._formulation_done.add(s.index)
        for sent in sentences(s.text):
            t = normalize(sent)
            if re.search(
                r"not (?:be )?(?:needed|required|conducted|performed|prepared)|\bnot needed\b|\bn/?a\b",
                t,
            ):
                self.m.stated.setdefault("notes", []).append(
                    {"heading": s.heading, "text": sent}
                )
                continue
            if re.search(
                r"provided by the sponsor|shipped by (?:the )?sponsor|certificate of analysis|full protocol|\breport\b|"
                r"will be provided|pre-?manufactured|pre-?formulated|supplied by|from the client|provided (?:at|as|in)|"
                r"retention samples?|not be responsible",
                t,
            ):
                self.m.stated.setdefault("notes", []).append(
                    {"heading": s.heading, "text": sent}
                )
                continue
            tm = parse_timing(sent)
            who, _ = parse_selector(sent, self.max_group)
            if re.search(r"\bsamples?\b", t) and tm.rules:
                n = re.search(r"\(([^)]*(?:top|middle|bottom)[^)]*)\)", sent, re.I)
                self.add_proc(
                    "formulation_sampling",
                    tm.rules,
                    who,
                    Source(s.heading, sent),
                    strata=n.group(1) if n else "",
                )
            elif re.search(r"prepar|formulat|made|mixed|will be once", t) and (
                tm.rules or "once" in t
            ):
                rules, seen = [], set()
                for r in tm.rules or [Rule("once", text=sent)]:
                    if r.kind == "daily":
                        r.kind, r.relation = "each_dose", "predose"
                    k = (r.kind, tuple(r.days), r.relation)
                    if k not in seen:
                        seen.add(k)
                        rules.append(r)
                self.add_proc("formulation_prep", rules, who, Source(s.heading, sent))
            elif re.search(r"analy[sz]", t):
                self.m.stated.setdefault("notes", []).append(
                    {"heading": s.heading, "text": sent}
                )
            else:
                self.unread(s.heading, sent)

    # necropsy
    def _s_necropsy(self, s: Section, e: Entry, src: Source) -> None:
        t = normalize(s.text)
        m = self.m
        self.necropsy_read = True
        for sent in sentences(s.text):
            st = normalize(sent)
            if re.search(
                r"(?:returned|transferred|go back) to (?:the )?(?:stock )?colony|returned to stock",
                st,
            ):
                sel, _ = parse_selector(
                    sent, self.max_group, [c.kind for c in m.cohorts], loose=True
                )
                for c in m.cohorts:
                    if not sel.cohorts or c.matches(sel.cohorts):
                        c.end_kind = "transfer"
            for rel in re.finditer(r"day (\d+) of (?:phase|stage|part)\s*(\w+)", st):
                self.phase_relative_ends.add(rel.group(2))
        s = Section(
            s.heading,
            re.sub(
                r"(day \d+) of (?:phase|stage|part)\s*\w+", r"\1", s.text, flags=re.I
            ),
            s.index,
            s.paras,
        )
        if re.search(
            r"euthani[sz]ed and discarded|euthani[sz]ed without necropsy|no necropsy|discarded",
            t,
        ):
            for c in m.cohorts:
                c.end_kind = "euthanasia"
        self._end_days(s.text, src)

    def _end_days(self, text: str, src: Source) -> None:
        """ "Main study animals Day 92 and recovery animals Day 120",
        "10/sex/main groups on Days 7, 30, and 90, 5/sex/main groups on Day 180",
        "All main (Day 91) and 26-week (Day 183)", "Interim animals on Day 29 (n=8/sex)",
        "All animals on Day 7". Cohorts are matched by kind or by their own label
        words (13-week, interim); a day that disagrees with the group table is flagged."""
        m = self.m
        pairs = []
        for sent in sentences(text):
            t = normalize(sent)
            for mm in re.finditer(
                r"(?P<who>(?:(?!days?\b)[^;])*?)\b(?:will be necropsied\s+)?(?:on\s+)?days?\s+"
                r"(?P<days>\d+(?![\d/])(?:\s*(?:,|\band\b|&)\s*(?:and\s+)?\d+(?![\d/]|\s*/))*)"
                r"(?P<after>\s*\)?\s*\(?\s*n\s*=\s*\d+\s*/\s*sex\s*\)?)?",
                t,
            ):
                who = re.sub(
                    r"^\W*(?:and|,)\s+", "", mm.group("who").strip(" ,(")
                ).strip()
                n = re.search(r"n\s*=\s*(\d+)", mm.group("after") or "")
                pairs.append(
                    (who, day_list(mm.group("days")), int(n.group(1)) if n else None)
                )
        if not pairs:
            return
        kinds = [c.kind for c in m.cohorts]
        sels = [
            (parse_selector(w, self.max_group, kinds, loose=True)[0], days, n, w)
            for w, days, n in pairs
        ]
        # Cohorts named by their own label ("26-week") are not also "main".
        named: set[str] = set()
        for sel, _, _, _ in sels:
            specific = [
                tok
                for tok in (sel.cohorts or [])
                if tok not in ("main", "remaining", "assigned")
            ]
            for c in m.cohorts:
                if c.matches(specific):
                    named.add(c.key)
        splits: dict[str, list[tuple[int, int]]] = {}
        for sel, days, n_stated, who in sels:
            toks = sel.cohorts or []
            specific = [
                tok for tok in toks if tok not in ("main", "remaining", "assigned")
            ]
            if specific:
                targets = [c for c in m.cohorts if c.matches(specific)]
            elif "main" in toks:
                targets = [
                    c for c in m.cohorts if c.kind == "main" and c.key not in named
                ]
            elif re.search(r"\ball\b", who) or "remaining" in toks:
                targets = [c for c in m.cohorts if c.key not in named]
            else:
                targets = [
                    c for c in m.cohorts if c.kind == "main" and c.key not in named
                ] or list(m.cohorts)
            n = sel.n_per_sex_group
            for c in targets:
                if (
                    n
                    and (len(days) > 1 or any(x for x in splits.get(c.key, [])))
                    or n
                    and n
                    < max(
                        (c.n(g, sx) for g in c.counts for sx in ("M", "F")), default=0
                    )
                ):
                    splits.setdefault(c.key, []).extend((d, n) for d in days)
                else:
                    day = days[-1]
                    had = getattr(self, "end_sources", {}).get(c.key)
                    if had and had[0] != day:
                        m.ask(
                            f"end_conflict_{c.key}",
                            "error",
                            f"{c.label}: the {had[1]} says Day {had[0]}, the {src.section or 'necropsy'} section says "
                            f"Day {day}. Using Day {had[0]}.",
                            src,
                            options=[f"Day {had[0]}", f"Day {day}"],
                            default=f"Day {had[0]}",
                        )
                    else:
                        c.end_day = day
                    if len(days) > 1:
                        m.ask(
                            f"end_{c.key}",
                            "decision",
                            f"{c.label}: several days given ({', '.join(map(str, days))}); using Day {days[-1]}.",
                            src,
                        )
                if n_stated is not None and len(targets) == 1:
                    for sx in ("M", "F"):
                        have = c.total(sx)
                        if have:
                            m.checks.append(
                                Check(
                                    f"necropsy_n_{c.key}_{sx}",
                                    f"{c.label} necropsied ({sx})",
                                    n_stated,
                                    have,
                                    have == n_stated,
                                    "necropsy text vs group table",
                                )
                            )
        for key, plan in splits.items():
            self._split_cohort(key, sorted(plan), src)

    def _footnote_counts(self) -> None:
        """A table footnote such as "3/sex/group ... necropsied Days 7, 30, and 90" against the animal
        sets as read (from the NECROPSY section and the group table): a disagreement is checked, so the
        reviewer sees which part of the design is out of step."""
        m = self.m
        seen: set[str] = set()
        for c in m.cohorts:
            note = c.note or ""
            if c.kind != "main" or not note or note in seen:
                continue
            seen.add(note)
            ns = re.findall(r"\b(\d+)\s*/\s*sex\b", note, re.I)
            dm = re.search(r"\bdays?\s+([\d ,]+(?:,?\s*and\s+\d+)?)", note, re.I)
            if len(set(ns)) != 1 or not dm:
                continue
            n, days = int(ns[0]), set(day_list(normalize(dm.group(1))))
            sets = [x for x in m.cohorts if x.note == note and x.end_day in days]
            have = {
                x.n(g, sx)
                for x in sets
                for g in x.counts
                for sx in ("M", "F")
                if x.n(g, sx)
            }
            if len(sets) == len(days) and len(have) == 1 and n not in have:
                got = have.pop()
                m.checks.append(
                    Check(
                        f"necropsy_n_footnote_{c.key.split('_d')[0]}",
                        f"Animals per sex and group at each necropsy (Days {', '.join(map(str, sorted(days)))}): "
                        f"table footnote '{note.strip()[:90]}'",
                        n,
                        got,
                        False,
                        "table footnote vs the necropsy section and group table",
                    )
                )

    def _split_cohort(self, key: str, plan: list[tuple[int, int]], src: Source) -> None:
        """Interim necropsies: Main 35/sex → 10 on Day 7, 10 on Day 30, 10 on Day 90, 5 on Day 180."""
        m = self.m
        c = m.cohort(key)
        if c is None:
            return
        total = sum(n for _, n in plan)
        per = max((c.n(g, sx) for g in c.counts for sx in ("M", "F")), default=0)
        if per and total != per:
            m.ask(
                f"split_{key}",
                "error",
                f"{c.label}: the necropsy days account for {total}/sex/group but the table has {per}/sex/group.",
                src,
            )
        new = []
        for day, n in plan:
            sub = Cohort(
                f"{key}_d{day}",
                f"{c.label} (Day {day})",
                c.kind,
                end_day=day,
                end_kind=c.end_kind,
                note=c.note,
                source=src,
            )
            for g, by_sex in c.counts.items():
                sub.counts[g] = {
                    sx: (min(n, v) if v else 0) for sx, v in by_sex.items()
                }
            new.append(sub)
        i = m.cohorts.index(c)
        m.cohorts[i : i + 1] = new

    # sampling and other procedures
    def _s_blood_pk(self, s: Section, e: Entry, src: Source) -> None:
        # With a sample table, the section adds who, volume and the stated count to it.
        if self.sampling_tables:
            p = self.sampling_tables[0]
            t = normalize(s.text)
            who, problems = parse_selector(
                s.text, self.max_group, [c.kind for c in self.m.cohorts]
            )
            if who.n_per_group or who.n_per_sex_group or who.cohorts:
                p.who.n_per_group, p.who.n_per_sex_group = (
                    who.n_per_group,
                    who.n_per_sex_group,
                )
                p.who.cohorts = who.cohorts
                p.who.text = who.text
            n = _stated_samples(t)
            if n:
                p.details["stated_samples"] = n
            vol = re.search(r"(\d+(?:\.\d+)?\s*(?:ml|µl|ul|μl))", t)
            if vol and not p.details.get("volume"):
                p.details["volume"] = vol.group(1)
            p.source = Source(
                p.source.section + " + " + s.heading, p.source.text + "\n" + s.text
            )
            self._shipments(s.text, src)
            return
        self._procedure_section(s, e, src)

    def _s_clinical_pathology(self, s: Section, e: Entry, src: Source) -> None:
        procs = self._procedure_section(s, e, src)
        t = s.text.lower()
        panels = [
            name
            for name, rx in (
                ("hematology", r"h(a)?ematology|\bcbc\b"),
                ("chemistry", r"chemistry"),
                ("coagulation", r"coagulation"),
                ("urinalysis", r"urinalysis"),
            )
            if re.search(rx, t)
        ]
        for p in procs:
            p.details["panels"] = panels

    def _procedure_section(self, s: Section, e: Entry, src: Source) -> list[Procedure]:
        """A section → procedures. Each sentence is split into clauses; clauses
        without their own "who" join the next clause that has one ("at 15 min,
        1, 4 and 24 h post-dose and on Day 3 from 3/sex/TK groups 3-5"), or
        the one before. Sentences with only who/count details add to the
        procedure before them; storage/shipping sentences become milestones."""
        out: list[Procedure] = []
        kinds = [c.kind for c in self.m.cohorts]
        pending: list[
            Procedure
        ] = []  # blood sampling read since the last stated sample count
        phase = ""

        def stated(n: int | None, shipped: bool = False) -> None:
            blood = [p for p in pending if p.key in SAMPLING_KEYS] or [
                p for p in out if p.key in SAMPLING_KEYS
            ][-1:]
            if (
                n
                and blood
                and shipped
                and not pending
                and blood[0].details.get("stated_samples")
            ):
                blood[0].details["stated_shipped"] = (
                    n  # a second count (e.g. samples shipped/analysed)
                )
                return
            if n and blood:
                blood[0].details["stated_samples"] = n
                if len(blood) > 1:
                    blood[0].details["stated_covers"] = [p.id for p in blood]
                pending.clear()

        for sent in sentences(s.text):
            pm = re.match(
                r"\s*(?:phase|stage|part)\s*(\d+|[ivx]+|[a-d])\b\s*(?:\([^)]*\))?\s*:\s*",
                sent,
                re.I,
            )
            if pm and self.m.phases:
                phase = pm.group(1).lower()
                sent = sent[pm.end() :]
            t = normalize(sent)
            n_samples = _stated_samples(t) if e.category == "sampling" else None
            # Storage / shipping: a milestone (and maybe the stated sample count).
            if re.search(
                r"\bship(?:ped|ment|ments|ping)?\b|stored frozen|\bstore[ds]?\b", t
            ) and not re.search(r"\bcollect\w*|\bbled\b|\bbleed", t):
                self._shipments(sent, Source(s.heading, sent))
                stated(n_samples, shipped=True)
                continue
            # Conditional or optional work ("If there are findings ... by amendment") is a note, not a schedule.
            if re.search(
                r"\bif (?:there are )?(?:any )?findings|\bby amendment|additional cost|extra cost|\boptional\b|"
                r"may be added|at the request of",
                t,
            ) and not re.search(r"\bsamples? of\b", t):
                (
                    out[-1].details.setdefault("notes", [])
                    if out
                    else self.m.stated.setdefault("notes", [])
                ).append(sent if out else {"heading": s.heading, "text": sent})
                continue
            # "ECGs will be collected approximately 2 hours post-dose." refines the procedure before it.
            tm0 = parse_timing(sent)
            if (
                out
                and len(tm0.timepoints) == 1
                and tm0.timepoints[0] != "pre"
                and all(r.assumed or r.kind == "each_dose" for r in tm0.rules)
                and not re.search(
                    r"\bdays?\s+\d|\bweeks?\s+\d|groups?\s+\d|samples? of", t
                )
                and len(t) < 140
                and not parse_selector(
                    sent, self.max_group, [c.kind for c in self.m.cohorts]
                )[0].cohorts
            ):
                out[-1].details["post_dose_h"] = float(tm0.timepoints[0])
                out[-1].details["around_cmax"] = True
                self.m.questions = [
                    q for q in self.m.questions if q.id != f"cmax_{out[-1].id}"
                ]
                continue
            # "Collect around Cmax." refines the procedure before it.
            if out and re.fullmatch(
                r"\W*(?:collect(?:ed)?|record(?:ed)?|performed?)?\s*(?:around|at|near)\s+(?:the\s+)?[ct]\s*max\W*",
                t,
            ):
                out[-1].details["around_cmax"] = True
                self.m.ask(
                    f"cmax_{out[-1].id}",
                    "decision",
                    f"{e.name}: 'around Cmax' - set the hours after dosing.",
                    Source(s.heading, sent),
                    options=["1 h post dose", "2 h post dose", "4 h post dose"],
                    default="2 h post dose",
                )
                continue
            if re.search(r"\banaly[sz]ed\b", t) and not re.search(
                r"\bcollect\w*|\bbled\b|\bsampled\b", t
            ):
                if out:
                    out[-1].details.setdefault("notes", []).append(sent)
                    if n_samples:
                        out[-1].details["stated_analyzed"] = n_samples
                continue
            key = e.key
            if e.key == "blood_pk" and re.search(
                r"samples? of (?!blood|plasma|serum|urine)[a-z]+", t
            ):
                key = "tissue_sampling"
            made = False
            for clause_text in self._clause_groups(sent, kinds):
                tm = parse_timing(clause_text)
                who, problems = parse_selector(
                    _strip_day_notes(clause_text), self.max_group, kinds
                )
                for pb in problems:
                    self.m.ask(
                        f"groups_{s.index}_{len(self.m.questions)}",
                        "error",
                        pb,
                        Source(s.heading, sent),
                    )
                if not (tm.found or tm.timepoint_count):
                    continue
                rules = tm.rules
                if (
                    "same_timepoints" in tm.notes and out
                ):  # "on Days 1 and 7 at the same time points"
                    prev = next(
                        (r for q in reversed(out) for r in q.rules if r.timepoints),
                        None,
                    )
                    if prev is not None:
                        for r in rules:
                            if r.kind in ("days", "each_dose") and not r.timepoints:
                                r.timepoints, r.anchor, r.relation = (
                                    list(prev.timepoints),
                                    prev.anchor,
                                    "postdose",
                                )
                if phase and phase in self.m.phases:
                    if not who.groups:
                        who.groups = list(self.m.phases[phase])
                    for r in rules:
                        if r.kind in ("days", "after_day", "weeks") or (
                            r.kind == "pretest"
                        ):
                            r.of_phase = phase
                if not rules and tm.timepoint_count:
                    rules = [
                        Rule(
                            "days",
                            days=[1],
                            relation="postdose",
                            assumed=True,
                            text=clause_text,
                        )
                    ]
                details: dict[str, Any] = {}
                if tm.timepoints:
                    details["timepoints"] = tm.timepoints
                if tm.timepoint_counts:
                    details["timepoint_counts"] = _tp_counts(
                        tm.timepoint_counts, self.max_group
                    )
                    if not tm.timepoints:  # how many, not when: the owner's spacing (15, 30, 60 min, then spread)
                        details["timepoint_hours"] = {
                            g: default_timepoints(int(k), tm.up_to_h)
                            for g, k in details["timepoint_counts"].items()
                        }
                if "weigh_in_out" in tm.notes:
                    details["weigh_in_out"] = True
                if "around_cmax" in tm.notes:
                    details["around_cmax"] = True
                per_animal = re.search(
                    r"total of (\d+) samples? per (?:animal|test system)", t
                )
                if per_animal:
                    details["stated_per_animal"] = int(per_animal.group(1))
                if re.search(r"microsampl", t):
                    details["method"] = "microsampling"
                vol = re.search(r"(\d+(?:\.\d+)?\s*(?:ml|µl|ul|μl))", t)
                if vol:
                    details["volume"] = vol.group(1)
                if (
                    e.key == "blood_pk"
                    and key == "blood_pk"
                    and not who.cohorts
                    and any(c.kind == "tk" for c in self.m.cohorts)
                    and re.search(r"toxicokinetic|\btk\b", s.heading, re.I)
                ):
                    who.cohorts = [
                        "tk"
                    ]  # TK sampling in a design with TK animals: those animals (a decision)
                    self.m.ask(
                        f"tk_animals_{s.index}_{len(out)}",
                        "decision",
                        f"{e.name}: '{clause_text[:90]}' doesn't say which animals; read as the TK animals.",
                        Source(s.heading, sent),
                        options=["TK animals", "All animals in those groups"],
                        default="TK animals",
                    )
                if tm.partial:
                    self.m.ask(
                        f"partial_{s.index}_{len(self.m.questions)}",
                        "decision",
                        f"{e.name}: only part of this was understood - '{tm.leftover}' was not. "
                        "Check the timing on the review page.",
                        Source(s.heading, sent),
                    )
                p = self.add_proc(key, rules, who, Source(s.heading, sent), **details)
                out.append(p)
                pending.append(p)
                if tm.timepoint_counts and not tm.timepoints:
                    hours = details.get("timepoint_hours") or {}
                    shown = "; ".join(
                        ("" if g == "all" else f"Group {g}: ")
                        + ", ".join(_hours_text(x) for x in hs)
                        for g, hs in hours.items()
                    )
                    self.m.ask(
                        f"tp_times_{p.id}",
                        "decision",
                        f"{e.name}: the design gives {', '.join(str(n) for n, _ in tm.timepoint_counts)} time "
                        f"point(s) but no times. Planned at {shown} after dosing (15, 30 and 60 min, then "
                        "spread out for the half-life). Change them in the Study model if the protocol says "
                        "otherwise.",
                        Source(s.heading, sent),
                        options=[
                            "Use these times",
                            "I'll enter the times in the Study model",
                        ],
                        default="Use these times",
                    )
                made = True
            if made:
                stated(n_samples)
                continue
            who, _ = parse_selector(sent, self.max_group, kinds)
            if out:
                p = out[-1]
                if (
                    who.n_per_group
                    or who.n_per_sex_group
                    or who.cohorts
                    or who.groups
                    or who.exclude_cohorts
                ):
                    _merge_who(p.who, who)
                stated(n_samples)
                per_animal = re.search(r"total of (\d+) samples? per", t)
                if per_animal:
                    p.details["stated_per_animal"] = int(per_animal.group(1))
                if re.search(
                    r"(?:morning|evening|\bam\b|\bpm\b) (?:blood )?collection", t
                ):
                    p.details["am_pm_split"] = sent
                elif not (
                    n_samples or per_animal or who.n_per_group or who.n_per_sex_group
                ):
                    self._note_or_unread(s.heading, sent, p)
            elif e.default_rule:
                tm2 = parse_timing(e.default_rule)
                for r in tm2.rules:
                    r.assumed = True
                p = self.add_proc(e.key, tm2.rules, who, Source(s.heading, sent))
                out.append(p)
                self.m.ask(
                    f"default_{p.id}",
                    "decision",
                    f"{e.name}: no timing understood in '{sent[:120]}'; using the library default '{e.default_rule}'.",
                    Source(s.heading, sent),
                )
            else:
                self._note_or_unread(s.heading, sent, None)
        return out

    def _clause_groups(self, sent: str, kinds: list[str]) -> list[str]:
        masked = re.sub(r"\([^)]*\)", lambda x: "\0" * len(x.group(0)), sent)
        cuts = [
            m.span()
            for m in re.finditer(r",?\s+and\s+(?=(?:at|on|from|all)\s)", masked)
        ]
        parts, last = [], 0
        for a, b in cuts:
            parts.append(sent[last:a])
            last = b
        parts.append(sent[last:])
        if len(parts) == 1:
            return parts
        groups: list[str] = []
        pending: list[str] = []
        for part in parts:
            who, _ = parse_selector(part, self.max_group, kinds)
            pending.append(part)
            if who.cohorts or who.groups or who.n_per_group or who.n_per_sex_group:
                groups.append(" and ".join(pending))
                pending = []
        if pending:
            if groups:
                groups[-1] = groups[-1] + " and " + " and ".join(pending)
            else:
                groups.append(" and ".join(pending))
        return groups

    def _note_or_unread(self, heading: str, sent: str, p: Procedure | None) -> None:
        """Sentences with timing words that weren't understood are 'unread'
        (shown for review); others are notes on the procedure."""
        if re.search(
            r"\b(day|days|daily|week|weekly|hour|hours|pretest|predose|pre-dose|post-dose|once|twice|time ?points?)\b",
            sent,
            re.I,
        ) and not re.search(r"amendment|additional cost|extra cost", sent, re.I):
            self.unread(heading, sent)
        elif p is not None:
            p.details.setdefault("notes", []).append(sent)
        else:
            self.m.stated.setdefault("notes", []).append(
                {"heading": heading, "text": sent}
            )

    def _shipments(self, text: str, src: Source) -> None:
        t = normalize(text)
        days = [int(x) for x in re.findall(r"(?:after|on) day (\d+)", t)]
        days += [int(x) for x in re.findall(r"end of study \(day (\d+)\)", t)]
        if days:
            for d in sorted(set(days)):
                self.m.milestones.append(
                    Milestone(
                        "shipment",
                        f"Sample shipment (Day {d})",
                        after="day",
                        day=d,
                        source=src,
                    )
                )
        elif re.search(r"ship", t) and not any(
            x.key == "shipment" for x in self.m.milestones
        ):
            self.m.milestones.append(
                Milestone(
                    "shipment",
                    "Sample shipment",
                    after="end",
                    offset_days=None,
                    source=src,
                )
            )

    def _milestone(self, s: Section, e: Entry, src: Source) -> None:
        t = normalize(s.text)
        if e.key == "report":
            mm = re.search(r"(\d+)\s*(weeks?|days?|months?)", t)
            offset = None
            if mm:
                n = int(mm.group(1))
                offset = n * (
                    7
                    if mm.group(2).startswith("week")
                    else 30
                    if mm.group(2).startswith("month")
                    else 1
                )
            event = ""
            if re.search(r"bioanalytical data|data (?:is|are) returned|receipt of", t):
                event = "bioanalytical data returned"
            name = "Report"
            kind = re.search(
                r"(summary|audited|unaudited|memo[- ]style|final|draft)\s+report", t
            )
            if kind:
                name = kind.group(0).title()
            self.m.milestones.append(
                Milestone(
                    "report",
                    name,
                    after="event" if event else "end",
                    offset_days=offset,
                    event=event,
                    source=src,
                )
            )
            if offset is None and not event:
                self.m.ask(
                    "report_due",
                    "decision",
                    f"{name}: no due date given. How long after the in-life?",
                    src,
                    options=["2 weeks", "4 weeks", "6 weeks"],
                    default="4 weeks",
                )
        else:
            self.m.milestones.append(Milestone(e.key, e.name, after="end", source=src))

    # ── after all sections ──
    def _finish(self) -> None:
        m = self.m
        if not m.regimens:
            m.regimens.append(Regimen(groups=None, days=[1], source=Source("", "")))
            m.ask(
                "dose_days",
                "decision",
                "No dosing section: scheduled as a single dose on Day 1.",
                options=["Single dose (Day 1)", "Enter the dose days"],
                default="Single dose (Day 1)",
            )
        # Per-group sampling columns: time point lists, or AM/PM.
        for g in m.groups:
            for k, v in list(g.extras.items()):
                if not k.startswith("sampling:"):
                    continue
                tm = parse_timing(v)
                if tm.timepoints:
                    g.extras[k] = v
                    existing = [p for p in m.procedures if p.key == "blood_pk"]
                    if not any(g.number in (p.who.groups or []) for p in existing):
                        pass  # the PK section usually repeats these; checked below
                elif v.strip().upper() in ("AM", "PM"):
                    for p in m.procedures:
                        if p.key == "blood_pk":
                            p.details.setdefault("slot_by_group", {})[str(g.number)] = (
                                v.strip().upper()
                            )
        # Single dose: a time point rule on "Day 1" is not an assumption.
        single = (
            all(len(m.dose_days(g.number)) <= 1 for g in m.groups) if m.groups else True
        )
        for p in m.procedures:
            for r in p.rules:
                if r.assumed and r.kind == "days" and r.days == [1] and r.timepoints:
                    if single:
                        r.assumed = False
                        if (
                            m.shared_animals
                            or len({tuple(m.dose_days(g.number)) for g in m.groups}) > 1
                        ):
                            r.kind, r.days = "each_dose", []
                    else:
                        m.ask(
                            f"tp_days_{p.id}",
                            "decision",
                            f"{p.name}: the design gives time points but not the dose days; scheduled on Day 1.",
                            p.source,
                            options=[
                                "Day 1",
                                "First and last dose day",
                                "Every dose day",
                            ],
                            default="Day 1",
                        )
        # Clinical observations "at each sample collection" need a sampling procedure.
        if not any(p.key == "mortality" for p in m.procedures):
            p = self.add_proc(
                "mortality",
                parse_timing("twice daily (AM/PM)").rules,
                Selector(),
                Source("library default", "Not in the design"),
            )
            for r in p.rules:
                r.assumed = True
            m.ask(
                "mortality_default",
                "decision",
                "The design has no mortality checks; added twice-daily checks (standard practice).",
                options=["Keep", "Remove"],
                default="Keep",
            )
        self._phases()
        self._ends()
        self._dosing_checks()
        self._escalation()
        # Necropsy add-ons.
        addons = [x["key"] for x in m.stated.get("necropsy_addons", [])]
        if addons:
            m.stated["necropsy_addon_keys"] = addons

    def _ends(self) -> None:
        """Each cohort's last day: from the table/necropsy text, else after its
        last sample (TK), else the day after the last dose (decision)."""
        m = self.m
        last_dose = m.last_dose_day() or 1
        last_treat = m.last_treatment_day() or last_dose
        self._terminal_sampling()
        if not self.necropsy_read:
            ends = [c for c in m.cohorts if c.end_kind == "necropsy"]
            for c in ends:
                c.end_kind = "euthanasia"
            if ends:
                m.ask(
                    "no_necropsy",
                    "decision",
                    "The design has no necropsy section: animals are euthanized at the end without necropsy.",
                    options=[
                        "Euthanasia (no necropsy)",
                        "Necropsy",
                        "Return to colony",
                    ],
                    default="Euthanasia (no necropsy)",
                )
        if m.shared_animals and m.stated.get("end_of_study_day"):
            for c in m.cohorts:
                c.end_day = c.end_day or m.stated["end_of_study_day"]
        for c in m.cohorts:
            if c.end_day:
                continue
            groups_in = [g for g, v in c.counts.items() if sum(v.values())]
            last_dose = max(
                (d for g in groups_in for d in m.dose_days(g)),
                default=m.last_dose_day() or 1,
            )
            # Last sampling day for this cohort (e.g. TK animals end after their last bleed).
            last_sample = None
            for p in m.procedures:
                if p.key not in ("blood_pk", "tissue_sampling"):
                    continue
                if p.who.cohorts and not c.matches(p.who.cohorts):
                    continue
                if p.who.groups and not set(p.who.groups) & set(groups_in):
                    continue
                for r in p.rules:
                    days = list(r.days)
                    if r.kind == "each_dose":
                        days = [last_dose]
                    if days:
                        extra = (
                            max(
                                [x for x in r.timepoints if isinstance(x, int | float)]
                                or [0]
                            )
                            // 24
                        )
                        d = max(days) + int(extra)
                        last_sample = max(last_sample or d, d)
            if c.end_kind == "transfer":
                c.end_day = max(last_dose + 1, last_sample or 0)
                m.ask(
                    f"end_{c.key}",
                    "decision",
                    f"{c.label} animals go back to the colony on Day {c.end_day} (after their last dose/sample).",
                    c.source,
                    options=[f"Day {c.end_day}", "Enter the day"],
                    default=f"Day {c.end_day}",
                )
            elif c.kind == "tk" and last_sample:
                c.end_day = last_sample
                c.end_kind = "euthanasia" if c.end_kind == "necropsy" else c.end_kind
                m.ask(
                    f"end_{c.key}",
                    "decision",
                    f"{c.label} animals: no end day in the design; ended after their last sample (Day {last_sample}) without necropsy.",
                    c.source,
                    options=[
                        "Euthanize after the last sample",
                        "Necropsy with the main animals",
                    ],
                    default="Euthanize after the last sample",
                )
            else:
                continuous = any(r.continuous for r in m.regimens)
                base = last_treat if continuous else last_dose + 1
                c.end_day = max(base, (last_sample or 0))
                why = (
                    "the last day of the diet phases"
                    if continuous
                    else "the day after the last dose"
                )
                if last_sample and last_sample > base:
                    why = "the last sample"
                m.ask(
                    f"end_{c.key}",
                    "decision",
                    f"{c.label} animals: no end day in the design; set to Day {c.end_day} ({why}).",
                    c.source,
                    options=[f"Day {c.end_day}", "Enter the day"],
                    default=f"Day {c.end_day}",
                )

    def _phases(self) -> None:
        """Place each later study phase on the study calendar ("starting at least 7 days after the last
        Phase 1 dose") and turn its phase-relative days into study days."""
        m = self.m
        if len(m.phases) < 2:
            return
        order = sorted(m.phases, key=lambda p: (len(p), p))
        offsets = {order[0]: 1}
        for prev, ph in zip(order, order[1:], strict=False):
            spec = self.phase_starts.get(ph)
            prev_last = max(
                (
                    d
                    for r in m.regimens
                    if r.groups and set(r.groups) & set(m.phases[prev])
                    for d in r.days
                ),
                default=1,
            )
            if spec and spec[0] == "after":
                ref = spec[1] if spec[1] in offsets else prev
                ref_last = max(
                    (
                        d
                        for r in m.regimens
                        if r.groups and set(r.groups) & set(m.phases[ref])
                        for d in r.days
                    ),
                    default=prev_last,
                )
                offsets[ph] = ref_last + spec[2]
                m.ask(
                    f"phase_start_{ph}",
                    "decision",
                    f"Phase {ph} Day 1 is set to Study Day {offsets[ph]} ({spec[2]} days after the last Phase {ref} dose on "
                    f"Day {ref_last}); 'at least' allows later.",
                    options=[f"Day {offsets[ph]}", "Enter the day"],
                    default=f"Day {offsets[ph]}",
                )
            elif spec and spec[0] == "day":
                offsets[ph] = spec[2]
            else:
                offsets[ph] = prev_last + 7
                m.ask(
                    f"phase_start_{ph}",
                    "decision",
                    f"The design doesn't say when Phase {ph} starts; set to Study Day {offsets[ph]} (7 days after the last "
                    f"Phase {prev} dose).",
                    options=[f"Day {offsets[ph]}", "Enter the day"],
                    default=f"Day {offsets[ph]}",
                )
        for ph, off in offsets.items():
            if off == 1:
                continue
            groups = set(m.phases[ph])
            for r in m.regimens:
                if r.groups and set(r.groups) <= groups:
                    r.days = [d + off - 1 for d in r.days]
                    for st in r.steps:
                        st.first_day, st.last_day = (
                            st.first_day + off - 1,
                            st.last_day + off - 1,
                        )
                    r.offset = off
            for p in m.procedures:
                for r in p.rules:
                    if r.of_phase == ph:
                        r.days = [d + off - 1 if d > 0 else d + off for d in r.days]
            if ph in self.phase_relative_ends:
                for c in m.cohorts:
                    if c.key.endswith(f"_phase{ph}") and c.end_day:
                        c.end_day = c.end_day + off - 1

    def _escalation(self) -> None:
        """Dose escalation: washout between doses, and a go/no-go before each step when escalation
        depends on tolerability."""
        m = self.m
        for r in m.regimens:
            if not r.steps:
                continue
            firsts = [st.first_day for st in r.steps]
            lasts = [st.last_day for st in r.steps]
            if r.washout_days:
                for a, b in zip(lasts, firsts[1:], strict=False):
                    gap = b - a - 1
                    if gap < r.washout_days:
                        m.ask(
                            f"washout_{a}_{b}",
                            "decision",
                            f"Escalation: Days {a} and {b} leave {gap} day(s) between doses; the design asks for a "
                            f"minimum {r.washout_days}-day washout.",
                            r.source,
                            options=["Keep the dose days", "Move the later doses"],
                            default="Keep the dose days",
                        )
            if r.conditional:
                m.ask(
                    f"escalation_go_{r.groups}",
                    "note",
                    f"Escalation is conditional ('{r.conditional[:90]}'): each later dose level is tentative until the "
                    "previous one is reviewed. A tolerability review is scheduled before each step.",
                    r.source,
                )

    def _dosing_checks(self) -> None:
        """Dosing length vs necropsy day; recovery length; title vs the dosing text."""
        m = self.m
        reg = next(
            (r for r in m.regimens if r.groups is None and not r.continuous), None
        )
        if reg and reg.days and not m.shared_animals:
            longest = max(reg.days)
            last_dose_by_cohort = {}
            for c in m.cohorts:
                if c.end_day is None or c.kind in ("recovery", "tk", "tissue"):
                    continue
                n = reg.cohort_days.get(c.key, longest)
                last_dose_by_cohort[c.key] = min(n, c.end_day - 1)
                if n >= c.end_day:
                    m.ask(
                        f"dose_vs_end_{c.key}",
                        "error",
                        f"{c.label}: dosed for {n} days, but necropsied on Day {c.end_day}. Dosing would stop on "
                        f"Day {c.end_day - 1}; either the dosing length or the necropsy day is wrong.",
                        reg.source,
                        options=[
                            f"Dose to Day {c.end_day - 1}",
                            f"Necropsy on Day {n + 1}",
                        ],
                        default=f"Dose to Day {c.end_day - 1}",
                    )
            rec = [c for c in m.cohorts if c.kind == "recovery" and c.end_day]
            if reg.recovery_days and rec and last_dose_by_cohort:
                last = max(last_dose_by_cohort.values())
                for c in rec:
                    gap = c.end_day - last - 1
                    if gap != reg.recovery_days:
                        m.ask(
                            f"recovery_{c.key}",
                            "note",
                            f"{c.label}: necropsy on Day {c.end_day} gives {gap} recovery days after the last dose "
                            f"(Day {last}); the dosing text says {reg.recovery_days}.",
                            reg.source,
                        )
        # Title vs dosing text and table.
        title = m.title.lower()
        tf = (
            _per_day(title)
            if re.search(
                r"once daily|twice|three times|thrice|four times|\bb\.?i\.?d\b|\bt\.?i\.?d\b|\bq\.?i\.?d\b",
                title,
            )
            else None
        )
        if reg and tf and tf != reg.per_day:
            words = {1: "once", 2: "twice", 3: "three times", 4: "four times"}
            m.ask(
                "title_frequency",
                "error",
                f"The title says {words[tf]} daily, the dosing section says {words.get(reg.per_day, reg.per_day)} daily.",
                reg.source,
            )
        tm = (
            grouptable.route_method(title)
            if re.search(
                r"dermal|topical|gavage|oral|intravenous|\biv\b|subcutaneous|"
                r"inhalation|dietary|capsule|tablet|infusion",
                title,
            )
            else ""
        )
        methods = {g.method for g in m.groups if g.method and g.method != "other"}
        if tm and methods and tm not in methods:
            m.ask(
                "title_route",
                "error",
                f"The title says {tm.replace('_', ' ')}, but the groups are dosed by {', '.join(sorted(methods))}.",
                Source("title", m.title),
            )

    def _terminal_sampling(self) -> None:
        """Tissue sampling of a cohort at a set day (e.g. joints 1 h post-dose)
        ends that cohort that day."""
        m = self.m
        for p in m.procedures:
            if p.key != "tissue_sampling" or not p.who.cohorts:
                continue
            days = [
                d
                for r in p.rules
                for d in (r.days or ([1] if r.kind in ("each_dose",) else []))
            ]
            if not days or any(r.kind == "after_day" for r in p.rules):
                continue
            for c in m.cohorts:
                if c.matches(p.who.cohorts):
                    day = max(days)
                    if c.end_day and c.end_day != day:
                        m.ask(
                            f"end_conflict_{c.key}",
                            "decision",
                            f"{c.label} animals: tissue sampling on Day {day} is terminal, but the necropsy text gives "
                            f"Day {c.end_day}. Using Day {day}.",
                            p.source,
                            options=[f"Day {day}", f"Day {c.end_day}"],
                            default=f"Day {day}",
                        )
                    c.end_day, c.end_kind = day, "euthanasia"


def _dose(v: str, unit: str | None) -> Dose:
    t = (v or "").strip()
    if re.search(r"\btbd\b|to be determined|\?", t, re.I):
        return Dose(None, unit, t, True)
    mm = re.search(r"(\d+(?:\.\d+)?)", t)
    u = re.search(r"(mg/kg(?:/day)?|µg/kg|ug/kg|mg/m2|ppm|mg)", t, re.I)
    return Dose(
        float(mm.group(1)) if mm else None, (u.group(1) if u else unit), t, False
    )


def _footnote_for(
    mark: str, notes: list[str], single: bool, prefer_header: bool = False
) -> str:
    for n in notes:
        if n.startswith(mark) or n.startswith(mark + "="):
            return re.sub(r"^\s*[*†‡]+\s*=?\s*", "", n)
    if single:
        bullets = [n for n in notes if re.match(r"^\s*[·•\-]", n)]
        if len(bullets) == 1:
            return re.sub(r"^\s*[·•\-]+\s*", "", bullets[0])
    return ""


def _strip_day_notes(text: str) -> str:
    """ "Days 1 (all animals), 28 (assigned animals)" -> "Days 1 , 28 ": per-day notes are not "who"."""

    def drop(m: re.Match) -> str:
        # "(4/animals/time point)" says how many animals per sample: that is "who", keep it.
        return (
            m.group(0) if re.search(r"time\s*-?\s*points?", m.group(0), re.I) else " "
        )

    return re.sub(
        r"(?<=\d)\s*\([^)]*\)|(?<=pretest)\s*\([^)]*\)|(?<=predose)\s*\([^)]*\)|"
        r"(?<=end of dosing)\s*\([^)]*\)|(?<=week \d\d)\s*\([^)]*\)",
        drop,
        text,
        flags=re.I,
    )


def _phase_segments(text: str) -> list[tuple[str, str]]:
    """ "Phase 1: ... Phase 2: ..." -> [("1", ...), ("2", ...)]; no markers -> [("", text)]."""
    parts = re.split(
        r"\b(?:phase|stage|part)\s*(\d+|[ivx]+|[a-d])\s*(?:\([^)]*\))?\s*:",
        text,
        flags=re.I,
    )
    if len(parts) < 3:
        return [("", text)]
    out = [("", parts[0])] if parts[0].strip() else []
    for i in range(1, len(parts) - 1, 2):
        out.append((parts[i].lower(), parts[i + 1]))
    return out


def _escalation_doses(t: str) -> list[str]:
    """Dose levels of an escalation in a sentence, or []."""
    if not re.search(
        r"escalat|increas\w* doses|ascending|dose levels? of .*\d.*(?:,|and|→)", t
    ):
        return []
    body = t.split(":", 1)[1] if re.search(r"escalat[^:]*:", t) else t
    body = re.sub(
        r"\b(?:study )?days?\s+\d+(?:\s*(?:,\s*and|,|\band\b|-|to)\s*\d+)*|\b\d+[\s-]*(?:hours?|h|minutes?|days?)\b|"
        r"\bgroups?\s+\d+(?:\s*(?:,|and|-)\s*\d+)*|\bevery \d+",
        " ",
        body,
    )
    m = re.search(
        r"((?:\d+(?:\.\d+)?\s*(?:mg/kg(?:/day)?|µg/kg)?\s*(?:,\s*and|,|\band\b|→|->|>|/(?!\s*(?:kg|day))|then)\s*)+"
        r"\d+(?:\.\d+)?)",
        body,
    )
    if not m:
        return []
    vals = re.findall(
        r"\d+(?:\.\d+)?(?!\s*-)", re.sub(r"mg/kg(?:/day)?|µg/kg", "", m.group(1))
    )
    return vals if len(vals) > 1 else []


def _dose_list(text: str) -> list[str]:
    """ "10 / 30 / 100 / 300", "50 → 150 → 500 → 1000", "10, 30 and 100 mg/kg" -> the doses."""
    t = (text or "").replace("→", ">").replace("->", ">")
    if not re.search(r"\d\s*(?:/(?!\s*(?:kg|day|m2))|>|,|\band\b|then)\s*\d", t):
        return [text] if text else []
    return re.findall(
        r"\d+(?:\.\d+)?", re.sub(r"mg/kg(?:/day)?|µg/kg|ug/kg|mg/m2", "", t)
    )


def _steps(
    days: list[int],
    doses: list[str],
    unit: str | None,
    ranges: list[tuple[int, int]] | None = None,
) -> list:
    from .model import DoseStep

    spans = ranges or [(d, d) for d in days]
    out = []
    for i, (a, b) in enumerate(spans):
        if i >= len(doses):
            break
        txt = doses[i] + (
            f" {unit}" if unit and not re.search(r"[a-z]", doses[i]) else ""
        )
        out.append(
            DoseStep(
                a,
                b,
                Dose(
                    float(doses[i])
                    if re.fullmatch(r"\d+(?:\.\d+)?", doses[i])
                    else None,
                    unit,
                    txt,
                ),
            )
        )
    return out


def _infusion(text: str):
    """ "IV infusion (1 hour)", "1-hour intravenous infusion", "continuous infusion (24 hours/day)"."""
    from .model import Infusion

    t = normalize(text or "")
    if "infusion" not in t and "eoi" not in t:
        return None
    inf = Infusion()
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*-?\s*(hours?|h|minutes?)\s*(?:intravenous |iv |subcutaneous |sc )?infusion"
        r"|infusion\s*(?:over|of|for|lasting)?\s*\(?\s*(\d+(?:\.\d+)?)\s*-?\s*(hours?|h|minutes?)\b",
        t,
    )
    if m:
        n, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        inf.duration_h = float(n) / (60 if unit.startswith("minute") else 1)
    if re.search(
        r"continuous(?:ly)? (?:\w+ )?infus|infused continuously|\b24 (?:hours?|h)\s*/\s*day|24 h(?:ours)? per day",
        t,
    ):
        inf.continuous = True
        inf.duration_h = None
    hpd = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|h)\s*(?:/|per)\s*day", t)
    if hpd:
        inf.hours_per_day = float(hpd.group(1))
        inf.continuous = inf.continuous or inf.hours_per_day >= 24
    rate = re.search(
        r"(\d+(?:\.\d+)?\s*ml/kg/h(?:our)?|\d+(?:\.\d+)?\s*ml/h(?:our)?)", t
    )
    if rate:
        inf.rate = rate.group(1)
    return inf


def _split_by_phase(
    cohorts: list[Cohort], phases: dict[str, list[int]], labels: dict[int, str]
) -> list[Cohort]:
    out = []
    for c in cohorts:
        for ph, groups in phases.items():
            counts = {g: dict(v) for g, v in c.counts.items() if g in groups}
            if not any(sum(v.values()) for v in counts.values()):
                continue
            lab = next((labels[g] for g in groups if labels.get(g)), f"Phase {ph}")
            label = lab if c.kind == "main" else f"{c.label} - {lab}"
            out.append(
                Cohort(
                    f"{c.key}_phase{ph}",
                    label,
                    c.kind,
                    counts,
                    c.end_day,
                    c.end_kind,
                    c.note,
                    c.source,
                )
            )
    return out


def _hours_text(h: float) -> str:
    return f"{round(h * 60)} min" if h < 1 else f"{h:g} h"


def _per_day(t: str) -> int:
    """Doses a day. Owner's rule (2026-11-23): BID is always twice a day, TID three times daily."""
    if re.search(
        r"(?:four|4) times (?:daily|a day|per day)|\bq\.?i\.?d\b|4x\s*daily", t
    ):
        return 4
    if re.search(
        r"(?:three|3) times (?:daily|a day|per day)|thrice daily|\bt\.?i\.?d\b|3x\s*daily",
        t,
    ):
        return 3
    if re.search(
        r"twice (?:daily|a day|per day)|(?:two|2) times (?:daily|a day)|\bb\.?i\.?d\b|2x\s*daily",
        t,
    ):
        return 2
    return 1


def _marker_notes(notes: list[str]) -> dict[str, str]:
    """ "* Interim Necropsy on Day 29, ** Main Necropsy on Day 91" -> {"*": ..., "**": ...}."""
    out: dict[str, str] = {}
    for n in notes:
        parts = re.split(r"(?:(?<=^)|(?<=[\s,;]))(\*+)\s*=?\s*", n.strip())
        for i in range(1, len(parts) - 1, 2):
            text = parts[i + 1].strip(" ,;")
            if text:
                out.setdefault(parts[i], text)
    return out


def _stated_samples(t: str) -> int | None:
    for rx in (
        r"\(?\s*n\s*=\s*(\d+)",
        r"(\d+)\s+samples total",
        r"total of (\d+) samples(?! per)",
        r"(\d+)\s+(?:plasma |blood |serum )?samples\b(?! per)",
    ):
        mm = re.search(rx, t)
        if mm:
            return int(mm.group(1))
    return None


def _tp_counts(counts: list[tuple[int, str]], max_group: int | None) -> dict[str, Any]:
    """[(6, "groups 2-5 (tbd) and"), (1, "group 1 (tbd), 300 ...")] → {"2": 6, ..., "1": 1}."""
    out: dict[str, Any] = {}
    for n, after in counts:
        mm = re.search(r"groups?\s+(\d+(?:\s*(?:-|,|and|&)\s*\d+)*)", after)
        if mm:
            groups, _ = group_list(mm.group(1), max_group)
            for g in groups:
                out[str(g)] = n
        else:
            out.setdefault("all", n)
    return out


def _merge_who(a: Selector, b: Selector) -> None:
    a.n_per_group = a.n_per_group or b.n_per_group
    a.n_per_sex_group = a.n_per_sex_group or b.n_per_sex_group
    a.cohorts = a.cohorts or b.cohorts
    a.groups = a.groups or b.groups
    a.exclude_cohorts = a.exclude_cohorts or b.exclude_cohorts
