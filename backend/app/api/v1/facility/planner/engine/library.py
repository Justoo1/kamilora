"""The procedure library: what each kind of study work is, how a design names
it, its default timing, the skill and room it needs and how long it takes.

This is data, not code: Kamilora stores it in a table seeded from ``DEFAULT`` and
admins edit it on the Procedure library page. The reader and the expander
only ever look things up here, so a new procedure type (or a new way a
design names one) needs no code change.

Minutes are per animal (``per: "animal"``), per group or per study, by
species with a ``default``; ``setup`` minutes are added once per task.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Entry:
    key: str
    name: str
    category: str  # observation | measurement | dosing | sampling | exam | lab | terminal | necropsy_addon | formulation | milestone | meta
    headings: list[str] = field(default_factory=list)  # regexes for a section heading
    body: list[str] = field(
        default_factory=list
    )  # regexes inside section text / tables
    default_rule: str = ""  # timing text used when the design gives none
    skill: str = ""
    room: str = ""  # room type
    per: str = "animal"  # animal | group | study | cage
    minutes: dict[str, float] = field(default_factory=lambda: {"default": 1})
    setup: float = 0
    terminal: bool = False
    scope: str = "dosing"  # daily rules run from: dosing (Day 1) | arrival
    prep: dict[str, Any] = field(
        default_factory=dict
    )  # e.g. {"fast_overnight": ["rat", "mouse"]}
    twin: str = ""  # a follow-up task the next day (food weigh-out)
    not_if: str = ""  # regex: a section matching this is a note, not this procedure
    within: str = ""  # "dosing": only between the first and the last dose day
    # Species for which a second person restrains the animal while this is done (owner, 2026-11-26).
    restrain: list[str] = field(default_factory=list)

    def minutes_for(self, species: str | None) -> float:
        return float(self.minutes.get(species or "", self.minutes.get("default", 1)))


def _e(**kw) -> Entry:
    return Entry(**kw)


DEFAULT: list[Entry] = [
    # ── daily care / observations ──
    _e(
        key="mortality",
        name="Mortality / moribundity check",
        category="observation",
        headings=[
            r"mortality",
            r"cage[- ]?side observations?",
            r"viability",
            r"morbidity",
        ],
        body=[r"mortality", r"moribund"],
        default_rule="twice daily (AM/PM)",
        skill="Animal care",
        room="animal room",
        minutes={"default": 0.2},
        setup=5,
        scope="arrival",
    ),
    _e(
        key="clinical_obs",
        name="Clinical observations",
        category="observation",
        headings=[
            r"clinical (observations?|signs)",
            r"cage[- ]?side (clinical )?observations? and signs",
        ],
        body=[r"clinical observations?"],
        default_rule="once daily",
        skill="Clinical observations",
        room="animal room",
        minutes={"default": 1, "dog": 3, "minipig": 3, "nhp": 3},
        setup=5,
    ),
    _e(
        key="detailed_obs",
        name="Detailed clinical observations",
        category="observation",
        headings=[
            r"detailed (clinical )?(observations?|physicals?|examinations?)",
            r"physical exam\w*",
            r"hands?-on observations?",
        ],
        default_rule="weekly",
        skill="Clinical observations",
        room="procedure room",
        minutes={
            "default": 3,
            "mouse": 2,
            "rat": 3,
            "dog": 10,
            "minipig": 10,
            "nhp": 10,
        },
        setup=10,
    ),
    _e(
        key="dermal_scoring",
        name="Dermal scoring (Draize)",
        category="exam",
        headings=[
            r"dermal (scoring|irritation|observations?)",
            r"draize( scoring| observations?)?",
            r"skin (scoring|reactions?)",
        ],
        default_rule="once daily",
        skill="Clinical observations",
        room="animal room",
        minutes={"default": 2, "minipig": 4, "rabbit": 3},
        setup=5,
    ),
    _e(
        key="body_weight",
        name="Body weights",
        category="measurement",
        headings=[r"body ?weights?"],
        body=[r"body ?weights?"],
        default_rule="pretest and weekly thereafter",
        skill="Body weights",
        room="animal room",
        minutes={"default": 0.5, "dog": 2, "minipig": 3, "nhp": 3},
        setup=10,
    ),
    _e(
        key="food_consumption",
        name="Food consumption",
        category="measurement",
        headings=[r"food (consumption|intake)", r"feed consumption"],
        default_rule="weekly",
        not_if=r"fed state|feeding routine|fasted state|ad libitum|will be fed",
        skill="Animal care",
        room="animal room",
        per="cage",
        minutes={"default": 1},
        setup=5,
    ),
    _e(
        key="water_consumption",
        name="Water consumption",
        category="measurement",
        headings=[r"water (consumption|intake)"],
        default_rule="weekly",
        skill="Animal care",
        room="animal room",
        per="cage",
        minutes={"default": 1},
        setup=5,
    ),
    _e(
        key="body_temperature",
        name="Body temperature",
        category="measurement",
        headings=[r"body temperature", r"temperature"],
        body=[r"body temperature"],
        skill="Clinical observations",
        room="animal room",
        minutes={"default": 1, "dog": 2, "minipig": 2},
        setup=5,
    ),
    _e(
        key="fob",
        name="Functional observational battery",
        category="exam",
        headings=[r"fob", r"functional observational battery", r"neurobehaviou?ral"],
        skill="FOB",
        room="procedure room",
        minutes={"default": 10},
        setup=10,
    ),
    # ── exams ──
    _e(
        key="ophthalmology",
        name="Ophthalmology (eye exams)",
        category="exam",
        headings=[r"eye exams?", r"ophthalmo\w*"],
        body=[r"ophthalmo\w*", r"eye exam"],
        default_rule="pretest, near end of dosing",
        skill="Ophthalmology",
        room="procedure room",
        minutes={"default": 3, "dog": 5, "minipig": 5},
        setup=15,
    ),
    _e(
        key="ecg",
        name="ECG",
        category="exam",
        headings=[r"ecgs?", r"electrocardio\w*", r"ekg"],
        default_rule="pretest, near end of dosing",
        skill="ECG",
        room="procedure room",
        minutes={"default": 10, "dog": 15, "minipig": 15},
        setup=15,
    ),
    # ── dosing / formulation ──
    _e(
        key="dosing",
        name="Dosing",
        category="dosing",
        headings=[
            r"dos(e|ing)( route)?( ?/ ?frequency)?",
            r"dose administration",
            r"route",
            r"administration",
            r"treatment",
        ],
        skill="Dosing",
        room="procedure room",
        minutes={
            "default": 1.5,
            "mouse": 1,
            "rat": 1.5,
            "dog": 5,
            "minipig": 5,
            "nhp": 5,
        },
        setup=15,
    ),
    _e(
        key="diet_change",
        name="Diet change",
        category="dosing",
        skill="Animal care",
        room="animal room",
        per="cage",
        minutes={"default": 1},
        setup=5,
    ),
    _e(
        key="catheter_surgery",
        name="Catheter implantation (surgery)",
        category="surgery",
        headings=[
            r"surgery",
            r"surgical (preparation|implantation|procedures?)",
            r"catheteri[sz]ation",
            r"catheter (implantation|placement)",
            r"cannulation",
            r"vascular access( port)?",
        ],
        body=[
            r"surgically implant",
            r"catheters? will be (surgically )?(implanted|placed)",
        ],
        default_rule="Day -7",
        skill="Surgery",
        room="surgery suite",
        minutes={
            "default": 45,
            "mouse": 30,
            "rat": 45,
            "dog": 90,
            "minipig": 90,
            "nhp": 120,
        },
        setup=30,
    ),
    _e(
        key="jacket_acclimation",
        name="Jacket / tether acclimation",
        category="observation",
        headings=[r"jacket(ing)?( acclimat\w*)?", r"tether(ing)?( acclimat\w*)?"],
        skill="Infusion",
        room="animal room",
        minutes={"default": 3},
        setup=10,
    ),
    _e(
        key="catheter_patency",
        name="Catheter patency check",
        category="measurement",
        headings=[
            r"catheter (patency|maintenance|flush\w*|checks?)",
            r"patency( checks?)?",
            r"port (flush\w*|maintenance)",
        ],
        default_rule="every other day",
        skill="Infusion",
        room="animal room",
        minutes={"default": 3, "dog": 5, "minipig": 5, "nhp": 5},
        setup=10,
        scope="arrival",
    ),
    _e(
        key="infusion_checks",
        name="Infusion checks / bag & syringe changes",
        category="dosing",
        headings=[
            r"infusion (checks?|maintenance|monitoring|system checks?)",
            r"pump checks?",
            r"(bag|syringe) changes?",
        ],
        default_rule="twice daily",
        skill="Infusion",
        room="animal room",
        minutes={"default": 1, "dog": 2, "minipig": 2},
        setup=10,
        within="dosing",
    ),
    _e(
        key="escalation_decision",
        name="Escalation decision (tolerability review)",
        category="milestone",
        skill="Study director",
        room="",
        per="study",
        minutes={"default": 30},
    ),
    _e(
        key="formulation_prep",
        name="Dose formulation preparation",
        category="formulation",
        headings=[r"dose formulations?( prep\w*)?", r"formulation( prep\w*)?"],
        skill="Formulation",
        room="formulation lab",
        per="study",
        minutes={"default": 90},
        within="dosing",
    ),
    _e(
        key="formulation_sampling",
        name="Dose formulation sampling (analysis)",
        category="formulation",
        headings=[r"dose formulation analysis", r"formulation analysis"],
        skill="Formulation",
        room="formulation lab",
        per="study",
        minutes={"default": 30},
        within="dosing",
    ),
    # ── sampling ──
    _e(
        key="blood_pk",
        name="Blood sampling (PK/TK)",
        category="sampling",
        headings=[
            r"toxicokinetics?",
            r"pharm\w*kinetics?",
            r"tk",
            r"pk",
            r"blood (sampling|collection)",
            r"sample collection",
            r"blood ?/ ?plasma",
            r"bioanalysis",
        ],
        body=[r"blood (will be )?collect", r"blood sampl", r"microsampl"],
        skill="Blood collection",
        room="procedure room",
        minutes={"default": 2, "mouse": 2, "rat": 2, "dog": 3, "minipig": 4, "nhp": 4},
        setup=10,
    ),
    _e(
        key="blood_ada",
        name="Blood sampling (ADA / immunogenicity)",
        category="sampling",
        headings=[
            r"ada",
            r"anti-?drug antibod\w*",
            r"immunogenicity",
            r"anti-?drug antibody \(ada\)",
        ],
        skill="Blood collection",
        room="procedure room",
        minutes={"default": 2, "mouse": 2, "rat": 2, "dog": 3, "minipig": 4, "nhp": 4},
        setup=10,
    ),
    _e(
        key="blood_biomarker",
        name="Blood sampling (biomarkers / cytokines)",
        category="sampling",
        headings=[r"biomarkers?", r"cytokines?", r"bioanalysis \(biomarkers?\)"],
        skill="Blood collection",
        room="procedure room",
        minutes={"default": 2, "dog": 3, "minipig": 4, "nhp": 4},
        setup=10,
    ),
    _e(
        key="tissue_sampling",
        name="Tissue sampling (in-life)",
        category="sampling",
        skill="Necropsy",
        room="necropsy room",
        minutes={"default": 20},
        setup=15,
        terminal=True,
    ),
    _e(
        key="urine_collection",
        name="Urine collection (overnight)",
        category="sampling",
        skill="Animal care",
        room="animal room",
        minutes={"default": 2},
        setup=10,
    ),
    # ── clinical pathology ──
    _e(
        key="clinical_pathology",
        name="Clinical pathology",
        category="lab",
        headings=[
            r"clinical pathology",
            r"clin\.? ?path\w*",
            r"haematology|hematology",
            r"serum chemistry",
        ],
        body=[r"hematology|haematology|cbc|chemistry|coagulation|urinalysis"],
        default_rule="on the day of each scheduled necropsy",
        skill="Blood collection",
        room="procedure room",
        minutes={"default": 3, "dog": 5, "minipig": 5},
        setup=10,
        prep={"fast_overnight": ["rat", "mouse", "dog", "minipig", "rabbit", "nhp"]},
    ),
    # ── terminal ──
    _e(
        key="necropsy",
        name="Necropsy",
        category="terminal",
        headings=[r"necropsy", r"necropsies", r"terminal"],
        default_rule="on the day of each scheduled necropsy",
        skill="Necropsy",
        room="necropsy room",
        minutes={
            "default": 30,
            "mouse": 20,
            "rat": 30,
            "dog": 90,
            "minipig": 90,
            "nhp": 120,
        },
        setup=30,
        terminal=True,
        prep={"fast_overnight": ["rat", "dog", "minipig", "nhp"]},
    ),
    _e(
        key="euthanasia",
        name="Euthanasia (no necropsy)",
        category="terminal",
        skill="Necropsy",
        room="necropsy room",
        minutes={"default": 3},
        setup=15,
        terminal=True,
    ),
    _e(
        key="organ_weights",
        name="Organ weights",
        category="necropsy_addon",
        headings=[r"organ weights?"],
        skill="Necropsy",
        room="necropsy room",
        minutes={"default": 10, "mouse": 5, "dog": 20, "minipig": 20},
    ),
    _e(
        key="tissue_collection",
        name="Tissue collection (histopathology)",
        category="necropsy_addon",
        headings=[r"tissues?( collection)?( for histo\w*)?", r"tissue preservation"],
        skill="Necropsy",
        room="necropsy room",
        minutes={"default": 10, "mouse": 5, "dog": 30, "minipig": 30},
    ),
    # ── after the in-life ──
    _e(
        key="histopathology",
        name="Slide preparation / histopathology",
        category="milestone",
        headings=[
            r"slide prep\w*( ?/ ?histopat\w*)?",
            r"histopat\w*",
            r"histolog\w*",
            r"microscopic pathology",
        ],
        per="study",
    ),
    _e(
        key="report",
        name="Report",
        category="milestone",
        headings=[r"reports?", r"reporting"],
        per="study",
    ),
    _e(
        key="archiving",
        name="Archiving",
        category="milestone",
        headings=[r"archiv\w*"],
        per="study",
    ),
    _e(key="shipment", name="Sample shipment", category="milestone", per="study"),
    # ── about the study, not work ──
    _e(
        key="species",
        name="Species / number",
        category="meta",
        headings=[
            r"species( ?/ ?number)?",
            r"animals?",
            r"test systems?",
            r"number of animals",
        ],
    ),
    _e(
        key="protocol",
        name="Protocol",
        category="meta",
        headings=[r"protocol", r"study type", r"regulatory"],
    ),
    _e(
        key="study_site",
        name="Study site",
        category="meta",
        headings=[r"study site", r"test (site|facility)", r"location"],
    ),
    _e(
        key="option",
        name="Optional add-on (priced separately)",
        category="meta",
        headings=[r"option\s*\d*\w?", r"optional.*"],
    ),
    _e(
        key="send",
        name="SEND datasets",
        category="meta",
        headings=[r"send( datasets?)?"],
    ),
    _e(key="feeding", name="Feeding", category="meta", headings=[r"feeding", r"diet"]),
    _e(key="housing", name="Housing", category="meta", headings=[r"housing"]),
    _e(
        key="acclimation",
        name="Acclimation",
        category="meta",
        headings=[r"acclimat\w*", r"quarantine"],
    ),
]


#: Owner, 2026-11-26: hands-on work on large animals needs a restrainer as well.
LARGE_ANIMALS = ["dog", "minipig", "nhp"]
RESTRAINED = (
    "dosing",
    "blood_pk",
    "blood_ada",
    "blood_biomarker",
    "clinical_pathology",
    "ecg",
    "ophthalmology",
    "detailed_obs",
)
for _entry in DEFAULT:
    if _entry.key in RESTRAINED:
        _entry.restrain = list(LARGE_ANIMALS)


@dataclass
class SpeciesEntry:
    key: str
    label: str
    words: list[str]  # regexes naming the species
    strains: list[str] = field(default_factory=list)  # regexes naming a strain of it
    acclimation_days: int = 7
    rodent: bool = True


SPECIES: list[SpeciesEntry] = [
    SpeciesEntry(
        "mouse",
        "Mouse",
        [r"mice", r"mouse", r"murine"],
        [
            r"c57\s*bl\s*/?\s*6\w*",
            r"balb\s*/?\s*c",
            r"cd-?1",
            r"icr",
            r"nude",
            r"scid",
            r"nsg",
            r"swiss",
            r"kunming",
            r"db\s*/\s*db",
            r"ob\s*/\s*ob",
            r"fvb\w*",
        ],
        7,
    ),
    SpeciesEntry(
        "rat",
        "Rat",
        [r"rats?\b"],
        [
            r"sprague[- ]?dawley",
            r"\bsd\b",
            r"wistar( han)?",
            r"long[- ]?evans",
            r"fischer|f344",
            r"zucker",
        ],
        7,
    ),
    SpeciesEntry(
        "rabbit", "Rabbit", [r"rabbits?"], [r"new zealand( white)?", r"\bnzw\b"], 7
    ),
    SpeciesEntry("guinea_pig", "Guinea pig", [r"guinea pigs?"], [r"hartley"], 7),
    SpeciesEntry("hamster", "Hamster", [r"hamsters?"], [r"syrian"], 7),
    SpeciesEntry(
        "dog", "Dog", [r"dogs?\b", r"canine"], [r"beagles?"], 14, rodent=False
    ),
    SpeciesEntry(
        "minipig",
        "Minipig",
        [r"mini-?pigs?", r"swine", r"pigs?\b"],
        [r"g(ö|oe|o)ttingen", r"yucatan", r"hanford", r"sinclair"],
        14,
        rodent=False,
    ),
    SpeciesEntry(
        "nhp",
        "Non-human primate",
        [r"monkeys?", r"primates?", r"\bnhp\b"],
        [r"cynomolgus|cyno", r"rhesus", r"marmosets?"],
        28,
        rodent=False,
    ),
]


class Library:
    def __init__(
        self,
        entries: list[Entry] | None = None,
        species: list[SpeciesEntry] | None = None,
    ):
        self.entries = list(entries or DEFAULT)
        self.by_key = {e.key: e for e in self.entries}
        self.species = list(species or SPECIES)
        self._heads = [
            (e, re.compile(r"^(?:" + "|".join(e.headings) + r")$", re.I))
            for e in self.entries
            if e.headings
        ]

    def get(self, key: str) -> Entry:
        return self.by_key[key]

    def match_heading(self, heading: str) -> list[Entry]:
        """Entries whose heading matches. A combined heading ("DOSE FORMULATION
        PREP/ANALYSIS", "SLIDE PREPARATION/ HISTOPATHOLOGY") is tried whole
        first, then each part."""
        h = normalize_heading(heading)
        whole = [e for e, rx in self._heads if rx.match(h)]
        if whole:
            return whole[:1]
        out: list[Entry] = []
        parts = [p.strip() for p in re.split(r"\s*(?:/|&|\band\b)\s*", h) if p.strip()]
        for i, part in enumerate(parts):
            cands = [part]
            if (
                i > 0 and parts[0]
            ):  # "dose formulation prep/analysis" -> "dose formulation analysis"
                base = " ".join(parts[0].split()[:-1])
                if base:
                    cands.append(f"{base} {part}")
            for cand in cands:
                hit = next((e for e, rx in self._heads if rx.match(cand)), None)
                if hit and hit not in out:
                    out.append(hit)
                    break
        return out

    def species_for(self, text: str) -> tuple[SpeciesEntry | None, str | None]:
        """(species, strain as written) named in the text."""
        t = text.lower()
        for sp in self.species:
            for rx in sp.strains:
                m = re.search(rx, t)
                if m:
                    return sp, text[m.start() : m.end()]
        for sp in self.species:
            if any(re.search(r"\b" + rx, t) for rx in sp.words):
                return sp, None
        return None, None

    def species_entry(self, key: str | None) -> SpeciesEntry | None:
        return next((s for s in self.species if s.key == key), None)


def normalize_heading(h: str) -> str:
    h = re.sub(r"[–—]", "-", h.lower())
    h = re.sub(r"\s+", " ", h).strip(" :.-")
    return h


LIBRARY = Library()
