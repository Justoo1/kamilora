"""The study model: everything the scheduler needs to know about a study,
read from its design and then reviewed and edited by a person.

Study days: Day 1 is the first dose; pretest days are negative; there is no
Day 0. Every item keeps the design text it came from (``source``) so the
review page can show it next to the original.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

SEXES = ("M", "F")


@dataclass
class Source:
    """Where in the design an item came from."""

    section: str = ""  # e.g. "BODY WEIGHTS", "group table"
    text: str = ""  # the quoted text


@dataclass
class Species:
    name: str | None = (
        None  # library species key, e.g. "rat", "mouse", "minipig", "dog"
    )
    label: str | None = None  # as written, e.g. "Sprague Dawley Rats"
    strain: str | None = None
    age: str | None = None  # e.g. "7-8 weeks old"
    naive: bool | None = None
    source: Source = field(default_factory=Source)


@dataclass
class Cohort:
    """Animals with the same purpose and end, e.g. Main (necropsy Day 92),
    Recovery (Day 120), TK. Counts are per group number and sex."""

    key: str  # "main", "recovery", "tk", "tissue", "main_d7" ...
    label: str
    kind: str  # main | recovery | tk | satellite | tissue | spare | other
    counts: dict[int, dict[str, int]] = field(
        default_factory=dict
    )  # group -> {"M": n, "F": n}
    end_day: int | None = (
        None  # terminal day (necropsy/euthanasia); None = decided later
    )
    end_kind: str = "necropsy"  # necropsy | euthanasia | transfer | none
    note: str = ""
    source: Source = field(default_factory=Source)

    def tokens(self) -> set[str]:
        """Words a design may use for this cohort: its kind, key and label words
        ("13-Week Main" -> main, 13wk; "4-Week Interim" -> interim, 4wk; "Phase 2" -> phase2)."""
        return (
            {self.kind, self.key}
            | label_tokens(self.label)
            | label_tokens(self.key.replace("_", " "))
        )

    def matches(self, tokens: list[str] | None) -> bool:
        return bool(tokens) and bool(self.tokens() & set(tokens))

    def n(self, group: int, sex: str | None = None) -> int:
        c = self.counts.get(group) or {}
        return sum(c.values()) if sex is None else c.get(sex, 0)

    def total(self, sex: str | None = None) -> int:
        return sum(self.n(g, sex) for g in self.counts)


def label_tokens(text: str) -> set[str]:
    t = (text or "").lower()
    out = set(re.findall(r"[a-z]+", t)) - {
        "day",
        "week",
        "weeks",
        "month",
        "months",
        "wk",
        "number",
        "of",
        "animals",
        "test",
        "systems",
    }
    out |= {f"{n}wk" for n in re.findall(r"(\d+)\s*-?\s*(?:weeks?|wks?)\b", t)}
    out |= {f"{n}mo" for n in re.findall(r"(\d+)\s*-?\s*months?\b", t)}
    out |= {f"{n}d" for n in re.findall(r"(\d+)\s*-?\s*days?\b(?!\s*\d)", t)}
    out |= {
        f"phase{n}"
        for n in re.findall(r"\b(?:phase|stage|part)\s*([0-9]+|[ivx]+|[a-d])\b", t)
    }
    return out


@dataclass
class Dose:
    value: float | None = None
    unit: str | None = None
    text: str = ""
    tbd: bool = False


@dataclass
class Group:
    number: int
    label: str  # as written, e.g. "2*"
    article: str = ""
    dose: Dose = field(default_factory=Dose)
    route: str = ""  # as written
    method: str = ""  # gavage | tablet | capsule | iv_bolus | iv_infusion | diet | sc | im | ip | ia | topical | inhalation | other
    condition: str = ""  # e.g. "fasted", "fed"
    footnote: str = ""
    extras: dict[str, str] = field(default_factory=dict)  # other table columns
    source: Source = field(default_factory=Source)


@dataclass
class DietSegment:
    first_day: int
    last_day: int
    label: str  # e.g. "TA", "Normal"
    treated: bool = True


@dataclass
class DoseStep:
    """One level of a dose escalation: the dose given from first_day to last_day."""

    first_day: int
    last_day: int
    dose: Dose = field(default_factory=Dose)


@dataclass
class Infusion:
    duration_h: float | None = (
        None  # each infusion ("1-hour infusion"); None with continuous
    )
    continuous: bool = False  # "continuous infusion (24 hours/day)"
    hours_per_day: float | None = None
    rate: str = ""  # e.g. "2 mL/kg/h"


@dataclass
class Regimen:
    """How a group is dosed."""

    groups: list[int] | None = None  # None = every group
    days: list[int] = field(default_factory=list)  # dose days (study days)
    per_day: int = 1
    continuous: bool = False  # diet / drinking water
    segments: list[DietSegment] = field(default_factory=list)
    staggered: bool = False  # "starting on their respective day 1"
    interval_h: float | None = (
        None  # hours between doses on a day ("approximately 6 hours apart")
    )
    cohort_days: dict[str, int] = field(
        default_factory=dict
    )  # cohort key -> number of dose days
    recovery_days: int | None = None  # "followed by a 28-day recovery period"
    steps: list[DoseStep] = field(default_factory=list)  # dose escalation
    washout_days: int | None = None  # "minimum 3-day washout between doses"
    conditional: str = (
        ""  # "only if the previous dose was tolerated": each step needs a go/no-go
    )
    phase: str = ""  # study phase, e.g. "1" (dose escalation), "2" (repeat dose)
    offset: int = 1  # the study day that is Day 1 of this phase
    infusion: Infusion | None = None
    method: str = ""
    source: Source = field(default_factory=Source)


@dataclass
class Rule:
    """When a procedure happens. ``kind``:

    * ``daily`` - every day from ``start`` to ``end`` (anchors below)
    * ``days`` - the study days in ``days``
    * ``each_dose`` - every dose day of the animals' group
    * ``pretest`` - once before the first dose (day from settings)
    * ``weekly`` - every 7 days from ``start``
    * ``near_end_dosing`` - once near the end of dosing (day from settings)
    * ``necropsy`` - on each cohort's terminal day
    * ``end`` - the last in-life day; ``start_of_study`` - Day 1 before dosing
    * ``after_day`` - day ``days[0]`` after the named procedure
    * ``each_collection`` - with every sample collection of the study
    * ``once`` - once, day unknown (needs a decision)

    Anchors for ``start``/``end``: "arrival", "day1", "first_dose", "last_dose",
    "end" (each cohort's end). ``timepoints``: hours after the dose
    ("pre" = before the dose). ``window``: hours after the dose (from, to).
    ``slots``: e.g. ["AM", "PM"].
    """

    kind: str
    days: list[int] = field(default_factory=list)
    anchor: str = ""  # "end": time points count from the end of the infusion
    of_phase: str = ""  # the days count from this study phase's Day 1 (converted when the model is read)
    start: str = "day1"
    end: str = "end"
    slots: list[str] = field(default_factory=list)
    relation: str = ""  # predose | postdose | ""
    timepoints: list[Any] = field(default_factory=list)  # floats (h) or "pre"
    window: list[float] = field(default_factory=list)
    except_collection_days: bool = False
    every_dose: bool = (
        False  # "post each dose": every dose of the day, not once per dose day
    )
    weeks: list[int] = field(default_factory=list)  # kind "weeks": study weeks
    which: list[str] = field(
        default_factory=list
    )  # kind "preparations": first | mid | last
    day_who: dict[int, list[str]] = field(
        default_factory=dict
    )  # per day/week: cohort tokens, "assigned", "remaining"
    every_n: int | None = None  # kind "every": every N days
    phase: str = ""  # "recovery": only during the recovery phase
    assumed: bool = False  # a default the reader filled in
    text: str = ""


@dataclass
class Selector:
    """Which animals a procedure applies to."""

    groups: list[int] | None = None
    cohorts: list[str] | None = None  # cohort kinds or keys
    exclude_cohorts: list[str] = field(default_factory=list)
    sexes: list[str] | None = None
    n_per_group: int | None = None  # animals per group (any sex)
    n_per_sex_group: int | None = None  # animals per sex per group
    text: str = ""

    def describe(self) -> str:
        bits = []
        if self.n_per_sex_group:
            bits.append(f"{self.n_per_sex_group}/sex/group")
        elif self.n_per_group:
            bits.append(f"{self.n_per_group}/group")
        else:
            bits.append("all animals")
        if self.cohorts:
            bits.append("of " + ", ".join(self.cohorts))
        if self.exclude_cohorts:
            bits.append("excluding " + ", ".join(self.exclude_cohorts))
        if self.groups:
            bits.append("in groups " + ", ".join(map(str, self.groups)))
        if self.sexes:
            bits.append("(" + "/".join(self.sexes) + ")")
        return " ".join(bits)


@dataclass
class Procedure:
    id: str
    key: str  # procedure library key
    name: str
    rules: list[Rule] = field(default_factory=list)
    who: Selector = field(default_factory=Selector)
    details: dict[str, Any] = field(
        default_factory=dict
    )  # matrix, volume, panels, stated_samples ...
    source: Source = field(default_factory=Source)


@dataclass
class Milestone:
    key: str  # report | shipment | histopathology | archiving | data
    name: str
    after: str = "end"  # end | day | event
    day: int | None = None
    offset_days: int | None = None
    event: str = ""  # e.g. "bioanalytical data returned"
    source: Source = field(default_factory=Source)


@dataclass
class Question:
    id: str
    severity: str  # error | decision | note
    text: str
    source: Source = field(default_factory=Source)
    options: list[str] = field(default_factory=list)
    default: str | None = None
    # Options that change the study model when chosen: option text -> change (see checks.apply_fix).
    fixes: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class Check:
    id: str
    what: str
    stated: float | None
    computed: float | None
    ok: bool
    detail: str = ""
    readings: list[str] = field(
        default_factory=list
    )  # interpretations that would match
    explain: str = ""  # the arithmetic behind "computed", e.g. "192 animals × 7 samples each = 1344"
    likely: str = (
        ""  # why it differs when it can tell: "typo" (one digit off, digits swapped)
    )
    fixes: list[dict[str, Any]] = field(
        default_factory=list
    )  # readings that can be applied: {label, patch}


@dataclass
class StudyModel:
    title: str = ""
    glp: bool | None = None
    protocol: str = ""
    species: Species = field(default_factory=Species)
    groups: list[Group] = field(default_factory=list)
    cohorts: list[Cohort] = field(default_factory=list)
    shared_animals: bool = False  # crossover: the same animals in every group
    phases: dict[str, list[int]] = field(
        default_factory=dict
    )  # study phase -> groups ("1": [1], "2": [2])
    regimens: list[Regimen] = field(default_factory=list)
    procedures: list[Procedure] = field(default_factory=list)
    milestones: list[Milestone] = field(default_factory=list)
    stated: dict[str, Any] = field(
        default_factory=dict
    )  # stated totals (per sex, spares ...)
    questions: list[Question] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    unread: list[Source] = field(default_factory=list)  # text not understood
    reader_version: int = 1

    # ── helpers ──
    def group(self, n: int) -> Group | None:
        return next((g for g in self.groups if g.number == n), None)

    def cohort(self, key: str) -> Cohort | None:
        return next((c for c in self.cohorts if c.key == key), None)

    def regimen_for(self, group: int) -> Regimen | None:
        for r in self.regimens:
            if r.groups is None or group in r.groups:
                return r
        return None

    def dose_days(self, group: int) -> list[int]:
        r = self.regimen_for(group)
        return list(r.days) if r else []

    def group_start(self, group: int) -> int:
        """The study day a group's own Day 1 falls on (later for a Phase 2)."""
        r = self.regimen_for(group)
        return r.offset if r else 1

    def phase_of(self, group: int) -> str:
        return next((ph for ph, gs in self.phases.items() if group in gs), "")

    def dose_on(self, group: int, day: int) -> str:
        """The dose given on a day: the escalation step's dose, else the group's dose."""
        r = self.regimen_for(group)
        if r:
            for st in r.steps:
                if st.first_day <= day <= st.last_day:
                    return st.dose.text
        g = self.group(group)
        return g.dose.text if g else ""

    def last_treatment_day(self) -> int | None:
        """The last dose day, or the last day of a diet phase (continuous dosing)."""
        days = [self.last_dose_day() or 0] + [
            s.last_day for r in self.regimens for s in r.segments
        ]
        return max(days) or None

    def cohort_last_dose(self, c: Cohort, group: int | None = None) -> int | None:
        """The last dose day for this cohort: its own dosing length, and never on
        or after its last day (necropsy)."""
        days = (
            self.dose_days(group)
            if group is not None
            else [d for g in self.groups for d in self.dose_days(g.number)]
        )
        if not days:
            return None
        last = max(days)
        for r in self.regimens:
            if c.key in r.cohort_days:
                last = min(last, r.cohort_days[c.key])
        if c.end_day is not None and c.kind != "recovery" and not self.shared_animals:
            last = min(last, c.end_day - 1) if last >= c.end_day else last
        return last

    def last_dose_day(self) -> int | None:
        days = [d for g in self.groups for d in self.dose_days(g.number)]
        return max(days) if days else None

    def animals(self, sex: str | None = None) -> int:
        if self.shared_animals:  # crossover: the same animals go through every group
            return sum(
                max((c.n(g, sex) for g in c.counts), default=0) for c in self.cohorts
            )
        return sum(c.total(sex) for c in self.cohorts)

    def ask(
        self, qid: str, severity: str, text: str, source: Source | None = None, **kw
    ) -> Question:
        q = next((x for x in self.questions if x.id == qid), None)
        if q is None:
            q = Question(qid, severity, text, source or Source(), **kw)
            self.questions.append(q)
        return q

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
