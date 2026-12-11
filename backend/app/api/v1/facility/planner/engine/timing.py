"""Timing phrases → rules.

"Pretest, prior to first dose and weekly thereafter", "Twice daily (AM/PM)",
"pre-dose, 0.25, 0.5, 1, 2, 4 and 24 hours post-dose", "Days 1 and 91",
"near end of dosing", "on day of each scheduled necropsy"... Each pattern
consumes its words; what is left over is reported so nothing is silently
ignored. The rules are interpreted by the expander (``expand.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Rule

NUM_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fourteen": 14,
    "twenty": 20,
}


def normalize(text: str) -> str:
    t = text.lower()
    t = re.sub(r"[–—‐‑]", "-", t)
    t = re.sub(r"(\d)(and|to)\b", r"\1 \2", t)  # "Days 1and 7"
    t = re.sub(
        r"\b(?:at\s+)?(?:the\s+)?end of (?:the |each )?infusions?\b|\beoi\b", "eoi", t
    )
    t = re.sub(r"\b(?:the\s+)?start of (?:the |each )?infusions?\b|\bsoi\b", "soi", t)
    t = re.sub(
        r"\b(?:at\s+)?(?:the\s+)?mid-?(?:point of (?:the )?)?infusion\b", "midinf", t
    )
    t = re.sub(r"\bpost[\s-]*(?:each|every)\s+dos(?:e|ing)\b", "postdose each dose", t)
    t = re.sub(
        r"\bpost[\s-]*(?:dermal |oral |topical )?(?:application|administration|treatment)\b",
        "postdose",
        t,
    )
    t = re.sub(r"\bpost[\s-]*dos(e|ing)\b", "postdose", t)
    t = re.sub(r"\bpre[\s-]*dos(e|ing)\b", "predose", t)
    t = re.sub(r"\bpre[\s-]*(test|study|treatment)\b", "pretest", t)
    t = re.sub(
        r"\bonce during (?:the )?(?:acclimation|acclimatization|quarantine|pretest)(?: phase| period)?",
        "pretest",
        t,
    )
    t = re.sub(
        r"\b(during|in|throughout) (?:the )?(?:acclimation|acclimatization|quarantine|pretest)(?: phase| period)",
        r"\1 the pretest period",
        t,
    )
    t = re.sub(
        r"\bduring (?:the )?(?:acclimation|acclimatization|quarantine|pretest)\b(?! period)",
        "pretest",
        t,
    )
    t = re.sub(
        r"\bday (\d+) (?:through|to|until) (?:day )?(\d+)\b", r"days \1-\2", t
    )  # "Day 1 through Day 28"
    t = re.sub(r"\bweek (\d+) and week (\d+)\b", r"weeks \1 and \2", t)
    t = re.sub(r"\bhrs?\b", "h", t)
    t = re.sub(r"(\d)\s*h\b", r"\1 h", t)  # "24h" -> "24 h"
    t = re.sub(r"\bmins?\b", "minutes", t)
    t = re.sub(
        r"\b(" + "|".join(NUM_WORDS) + r")\b", lambda m: str(NUM_WORDS[m.group(1)]), t
    )
    t = re.sub(r"\b(per|the|and|of|to)\s+\1\b", r"\1", t)  # "per per group"
    t = re.sub(r"\s+", " ", t)
    return t.strip()


@dataclass
class Timing:
    rules: list[Rule] = field(default_factory=list)
    timepoints: list = field(
        default_factory=list
    )  # all post-dose time points found ("pre" or hours)
    timepoint_count: int | None = None  # "6 time points" without a list
    timepoint_counts: list[tuple[int, str]] = field(
        default_factory=list
    )  # (count, words after it)
    day_notes: dict[int, str] = field(
        default_factory=dict
    )  # "Days 1 (all animals), 28 (assigned animals)"
    week_notes: dict[int, str] = field(default_factory=dict)
    up_to_h: float | None = None  # "up to 24 hours post dose"
    partial: bool = False  # words that look like timing were left over
    notes: list[str] = field(default_factory=list)
    leftover: str = ""

    @property
    def found(self) -> bool:
        return bool(self.rules or self.timepoints)


class _Text:
    """Lower-cased text where matched spans are blanked as they are used."""

    def __init__(self, text: str):
        self.t = normalize(text)

    def take(self, pattern: str, flags=0):
        out = []
        for m in list(re.finditer(pattern, self.t, flags)):
            out.append(m)
        for m in reversed(out):
            self.t = (
                self.t[: m.start()] + " " * (m.end() - m.start()) + self.t[m.end() :]
            )
        return out

    def has(self, pattern: str) -> bool:
        return re.search(pattern, self.t) is not None


def day_list(s: str) -> list[int]:
    """ "1 and 91" / "2, 4 and 7" / "1-4" / "-7 to -1" → days."""
    days: list[int] = []
    for part in re.split(r"\s*(?:,|\band\b|&)\s*", s):
        part = part.strip()
        m = re.match(r"^(-?\d+)\s*(?:-|to|through)\s*(-?\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if b >= a and b - a < 400:
                days.extend(d for d in range(a, b + 1) if d != 0)
            continue
        if re.fullmatch(r"-?\d+", part):
            days.append(int(part))
    seen: list[int] = []
    for d in days:
        if d not in seen:
            seen.append(d)
    return seen


_TP_ITEM = (
    r"(?:predose|eoi|midinf|\d+(?:\.\d+)?)(?:\s*-\s*|\s+)?(?:minutes?|hours?|h\b)?"
)
_TP_SEP = r"\s*(?:,|;|&|\band\b)\s*(?:and\s+)?"
_TP_ZONE = (
    rf"(?<![\w.])(?:{_TP_ITEM}(?:\s*postdose)?{_TP_SEP})*{_TP_ITEM}(?:\s*postdose)?"
)


def _timepoints(tx: _Text, hours_default: bool) -> tuple[list, int | None, str]:
    """(time points, where they start, anchor). anchor "end": hours after the end of infusion."""
    found: list = []
    first_at: int | None = None
    anchor = ""
    for m in list(re.finditer(_TP_ZONE, tx.t)):
        zone = m.group(0)
        before = tx.t[max(0, m.start() - 8) : m.start()]
        if re.search(r"days?\s*$", before):
            continue
        has_unit = re.search(r"\b(minutes?|hours?|h)\b", zone)
        if re.fullmatch(r"\s*(?:(?:eoi|midinf)\s*(?:,|and|&)?\s*)+", zone):
            found += re.findall(r"eoi|midinf", zone)
            first_at = m.start() if first_at is None else first_at
            tx.t = tx.t[: m.start()] + " " * (m.end() - m.start()) + tx.t[m.end() :]
            continue
        if not has_unit and not (hours_default and re.search(r"\d", zone)):
            continue
        after = tx.t[m.end() : m.end() + 30]
        am = re.match(r"\s*(?:after|following|post-?)\s*(?:the\s+)?(eoi|soi)\b", after)
        tokens = re.findall(
            r"(predose|eoi|midinf|\d+(?:\.\d+)?)|(minutes?|hours?|\bh\b)", zone
        )
        items: list = []
        pending: list[int] = []
        for num, unit in tokens:
            if num:
                if num in ("eoi", "midinf"):
                    items.append("mid" if num == "midinf" else "eoi")
                elif num == "predose":
                    items.append("pre")
                else:
                    items.append(float(num))
                    pending.append(len(items) - 1)
            elif unit:
                scale = 1 / 60 if unit.startswith("minute") else 1.0
                for i in pending:
                    items[i] = round(items[i] * scale, 4)
                pending = []
        nums = [x for x in items if x not in ("pre", "eoi", "mid")]
        if not nums:
            continue
        if len(items) == 1 and "postdose" not in zone and not hours_default and not am:
            continue  # "24-hours later" is not a time point list
        if any(x > 24 * 14 for x in nums):
            continue
        found.extend(items)
        end = m.end()
        if am:
            end += am.end()
            if am.group(1) == "eoi":
                anchor = "end"
        if first_at is None:
            first_at = m.start()
        tx.t = tx.t[: m.start()] + " " * (end - m.start()) + tx.t[end:]
    out: list = []
    for x in found:
        if x not in out:
            out.append(x)
    return out, first_at, anchor


STOP = {
    "and",
    "the",
    "of",
    "on",
    "at",
    "to",
    "a",
    "an",
    "in",
    "for",
    "by",
    "with",
    "will",
    "be",
    "is",
    "are",
    "collected",
    "conducted",
    "performed",
    "taken",
    "recorded",
    "measured",
    "from",
    "all",
    "animals",
    "test",
    "systems",
    "system",
    "each",
    "per",
    "then",
    "thereafter",
    "following",
    "intervals",
    "times",
    "time",
    "points",
    "point",
    "have",
    "has",
    "their",
    "they",
    "study",
    "as",
    "or",
    "also",
    "once",
    "via",
}


def parse_timing(text: str, hours_default: bool = False) -> Timing:
    tx = _Text(text)
    out = Timing()
    rules = out.rules

    def add(kind: str, **kw) -> Rule:
        r = Rule(kind=kind, text=text.strip()[:300], **kw)
        rules.append(r)
        return r

    tx.take(r"\(?(?:mortality|moribundity)(?:\s*/\s*(?:mortality|moribundity))?\)?")
    if tx.take(
        r"weigh(?:ed)? in .*?weigh(?:ed)? out .*?(?:24|twenty[- ]four)[\s-]*h\w*( later)?"
    ):
        out.notes.append("weigh_in_out")
    tx.take(r"\b24[\s-]*h\w* later\b")
    tx.take(r"\bon \d+ occasions\b")
    for m in tx.take(
        r"\b(?:up to|over|across|within) (?:the )?(?:first )?(\d+(?:\.\d+)?)\s*(?:hours?|h)\b(?:\s*postdose)?"
    ):
        out.up_to_h = float(m.group(1))
    # Per-day / per-week notes in brackets: "Days 1 (all animals), 28 (assigned animals) and 91",
    # "week 13 (13 weeks test systems only) and week 39 (remaining test systems)".
    _bracket_notes(tx, out)
    # "near end of dosing (28-day interim animals and all remaining animals on Day 90)"
    near_note = tx.take(r"(end of (?:the )?dosing(?: phase| period)?)\s*\(([^)]*)\)")
    near_days = []
    for m in near_note:
        near_days += [int(x) for x in re.findall(r"day (\d+)", m.group(2))]
    if near_note:
        tx.t = tx.t + " near end of dosing"

    # Windows and time points relative to the dose.
    window = None
    for m in tx.take(
        r"(\d+(?:\.\d+)?)\s*(?:-|to)\s*(\d+(?:\.\d+)?)\s*(?:hours?|h)\s*postdose"
    ):
        window = [float(m.group(1)), float(m.group(2))]
    tps, tps_at, anchor = _timepoints(tx, hours_default)
    tps = ["mid" if x == "midinf" else x for x in tps]
    if "eoi" in tps:
        anchor = anchor or "end"
    out.timepoints = tps
    for m in tx.take(r"\b(\d+)\s*(?:blood\s+)?time\s*-?\s*points?\b(?:\s*\(tbd\))?"):
        out.timepoint_counts.append(
            (int(m.group(1)), tx.t[m.end() : m.end() + 40].strip())
        )
        if tps_at is None:
            tps_at = m.start()
    if out.timepoint_counts:
        out.timepoint_count = out.timepoint_counts[0][0]
    cmax = bool(tx.take(r"(?:around|at|near)\s+(?:the\s+)?(?:c\s*max|t\s*max)"))
    if cmax:
        out.notes.append("around_cmax")

    # Collection days.
    except_coll = bool(tx.take(r"(?:once daily )?on non[- ]?collection days"))
    each_coll = bool(
        tx.take(
            r"at (?:each|every) (?:sample |blood )?collections?(?: time(?:point)?s?)?"
        )
    )

    # Frequencies.
    twice = tx.take(
        r"twice (?:a day|daily|per day)|2x\s*(?:/\s*)?(?:daily|day)|\bb\.?i\.?d\b\.?"
    )
    slots = ["AM", "PM"] if twice else []
    tx.take(r"\(\s*am\s*(?:/|and|&)\s*pm\s*\)|\bam\s*(?:/|and|&)\s*pm\b")
    daily = (
        bool(
            tx.take(
                r"\b(?:once |1x )?daily\b|once a day|every day|each day|throughout the (?:study|in-?life)"
            )
        )
        or except_coll
    )
    weekly_after = bool(
        tx.take(
            r"(?:once )?weekly thereafter|once a week thereafter|every week thereafter"
        )
    )
    weekly = bool(tx.take(r"\b(?:once )?weekly\b|once a week|every 7 days|every week"))

    # Anchors.
    after_m = tx.take(
        r"(?:following|after) (?:the )?(?:final|last) day (\d+) (?:blood )?collections?"
    )
    after_last = tx.take(
        r"(?:following|after) (?:the )?(?:final|last) (?:blood |sample )?collections?"
        r"|(?:on )?(?:the )?day of (?:their |the )?(?:final|last) (?:blood |sample )?collections?"
    )
    primary = bool(re.search(r"(?:primary|main|first) necropsy", tx.t))
    necropsy = bool(
        tx.take(
            r"(?:prior to|before|at) (?:the )?(?:primary |main |terminal |scheduled |each )?necrops(?:y|ies)"
            r"|assigned to (?:the )?(?:scheduled )?necrops(?:y|ies)"
        )
    ) | bool(
        tx.take(
            r"(?:on |at )?(?:the )?days? of (?:each |their |the )?(?:scheduled |terminal )?(?:necrops(?:y|ies)|sacrifice|euthanasia)"
            r"|at (?:each )?(?:scheduled )?(?:necropsy|termination|sacrifice)"
        )
    )
    near_end = bool(
        tx.take(
            r"(?:from |during |in )?(?:the )?(?:near |at )?(?:the )?end of (?:the )?dosing(?: phase| period)?|(?:from |during |in )?(?:the )?(?:final|last) week(?: of (?:dosing|treatment))?"
        )
    )
    end_study = bool(
        tx.take(
            r"(?:once )?(?:at|by) (?:the )?end of (?:the )?(?:study|in-?life)|(?:at )?study end|at termination|end of study"
        )
    )
    first_dose = bool(
        tx.take(
            r"(?:prior to|before) (?:the )?(?:first|initial) (?:day of )?(?:dose|dosing|treatment|administration)"
        )
    )
    before_start = tx.take(
        r"(?:at least |approximately |about )?(\d+) days? (?:before|prior to) (?:the )?(?:start of dosing|first dose|"
        r"initiation of dosing|dosing|day 1|study start|treatment)"
    )
    on_dose_days = bool(
        tx.take(r"on (?:each |all |the )?dos(?:e|ing) days?|on each day of dosing")
    )
    in_pretest_period = bool(
        tx.take(r"(?:during|in|throughout) (?:the )?pretest(?: phase| period)?")
    )
    if tx.take(r"(?:at )?the same time ?points?"):
        out.notes.append("same_timepoints")
    each_dose_pre = bool(
        tx.take(r"(?:prior to|before) (?:each|every) (?:dose|dosing|administration)")
    )
    each_dose_post = bool(
        tx.take(
            r"(?:once )?(?:after|following|postdose) (?:each|every) (?:dose|dosing|administration)"
        )
    )
    every_dose = each_dose_post or bool(tx.take(r"\beach dose\b"))
    if every_dose and not each_dose_post and (tps or window):
        each_dose_post = False
    pre_dose_generic = tx.take(
        r"(?:prior to|before) (?:the )?(?:dose administration|dosing|dose|administration)"
    )
    day_of_dosing = bool(
        tx.take(r"(?:on )?(?:the )?day of (?:dosing|dose|administration)")
    )
    start_study = bool(
        tx.take(
            r"(?:prior to|before|at) (?:the )?(?:study )?start(?: of (?:the )?study)?"
        )
    )
    pretest = bool(tx.take(r"\bpretest\b|during acclimation|\bbaseline\b"))
    preps = tx.take(
        r"(?:from )?(?:the )?((?:first|initial|mid-?point|middle|mid|last|final)(?:\s*(?:,|and)\s*(?:the )?(?:first|initial|mid-?point|middle|mid|last|final))*)\s+(?:preparations?|formulations?|mix(?:es)?)"
    )
    weeks_ms = tx.take(
        r"\b(?:study )?weeks?\s+(\d+(?:\s*(?:,\s*and|,|\band\b|&|-|to|through)\s*(?:weeks?\s+)?\d+)*)"
    )
    every_m = tx.take(
        r"every (other|\d+(?:st|nd|rd|th)?) (days?|weeks?)|\b(monthly|biweekly|fortnightly|every month|once a month)\b"
    )
    in_recovery = bool(
        tx.take(r"(?:during|in|throughout) (?:the )?recovery(?: phase| period)?")
    )
    in_dosing = bool(
        tx.take(
            r"(?:during|in|throughout) (?:the )?(?:dosing|treatment)(?: phase| period)"
        )
    )
    day_ms = tx.take(
        r"\b(?:study )?days?\s+(-?\d+(?:\s*(?:,\s*and|,|\band\b|&|-|to|through)\s*-?\d+)*)"
    )
    days: list[int] = []
    days_at = day_ms[-1].start() if day_ms else None
    for m in day_ms:
        days += [d for d in day_list(m.group(1)) if d not in days]
    # "prior to dose administration on Days 1 and 7": the relation belongs to those days.
    pre_on_days = bool(
        pre_dose_generic
        and days_at is not None
        and days_at >= pre_dose_generic[0].end()
        and re.fullmatch(r"\s*(?:on\s*)?", tx.t[pre_dose_generic[0].end() : days_at])
        is not None
    )
    # "once during pretest (all), 28 (assigned) and 91": a day list without the word "day".
    if pretest and not days:
        m2 = re.search(
            r"^\W*(\d+(?:\s*(?:,|\band\b)\s*\d+)+)\b",
            tx.t.split("pretest")[-1] if "pretest" in tx.t else "",
        )
        bare = tx.take(r"(?<=,)\s*(\d+(?:\s*(?:,\s*and|,|\band\b)\s*\d+)+)(?=\s|$)")
        for m3 in bare:
            days += [d for d in day_list(m3.group(1)) if d not in days]
        del m2
    once = bool(tx.take(r"\bonce\b|\bsingle\b"))
    # A bare "predose" (no time point list) is a pretest exam: "Predose, near end of dosing".
    if "pre" in tps and len([x for x in tps if x != "pre"]) == 0:
        tps.remove("pre")
        pretest = True
    if tx.has(r"\bpredose\b"):
        tx.take(r"\bpredose\b")
        if not tps:
            pretest = True

    # Time points belong to the days named before them ("on Day 1 and 91 ... at 6
    # time points"); days named after them are separate ("... 24 h post-dose and on Days 4 and 7").
    tps_on_days = bool(
        days
        and (tps or out.timepoint_counts)
        and days_at is not None
        and tps_at is not None
        and days_at < tps_at
    )

    # ── rules ──
    if (pretest or start_study) and not in_pretest_period:
        add("pretest")
    for m in before_start:
        days.append(-int(m.group(1)))
    weeks: list[int] = []
    for m in weeks_ms:
        weeks += [
            w
            for w in day_list(re.sub(r"weeks?", "", m.group(1)))
            if w > 0 and w not in weeks
        ]
    if weeks:
        add("weeks", weeks=sorted(weeks))
    for m in every_m:
        if m.group(3):  # monthly
            add(
                "every",
                every_n=14 if m.group(3) in ("biweekly", "fortnightly") else 28,
                assumed=m.group(3) != "biweekly",
            )
        else:
            n = 2 if m.group(1) == "other" else int(re.sub(r"\D", "", m.group(1)))
            add("every", every_n=n * (7 if m.group(2).startswith("week") else 1))
    if preps:
        which = re.findall(
            r"first|initial|mid-?point|middle|mid|last|final", preps[0].group(1)
        )
        add(
            "preparations",
            which=[
                "first"
                if w in ("first", "initial")
                else "last"
                if w in ("last", "final")
                else "mid"
                for w in which
            ],
        )
    if first_dose:
        add("days", days=[1], relation="predose")
    if after_m:
        add("after_day", days=[int(after_m[0].group(1))], relation="after_collections")
    elif after_last:
        add("after_day", days=[], relation="after_collections")
    if days:
        add(
            "days",
            days=sorted(days, key=lambda d: (d < 0, d)),
            relation="predose"
            if pre_on_days
            else ("postdose" if tps_on_days and tps else ""),
            timepoints=list(tps) if tps_on_days else [],
        )
    if each_dose_pre:
        add("each_dose", relation="predose")
    if window is not None:
        add("each_dose", relation="postdose", window=window)
    if each_dose_post and not tps:
        add("each_dose", relation="postdose", every_dose=True)
    if day_of_dosing or (pre_dose_generic and not pre_on_days and not first_dose):
        add("each_dose", relation="predose")
    if tps and not tps_on_days:
        if daily or every_dose or on_dose_days:
            add(
                "each_dose",
                relation="postdose",
                timepoints=list(tps),
                every_dose=every_dose,
            )
        else:  # no day given: Day 1 unless the design says otherwise (a decision)
            add(
                "days",
                days=[1],
                relation="postdose",
                timepoints=list(tps),
                assumed=True,
            )
    if weekly_after:
        add("weekly", start="after")  # day 8, 15, ... ("weekly thereafter")
    elif weekly:
        add("weekly", start="day1")  # day 1, 8, 15, ...
    if near_end:
        add("near_end_dosing", days=sorted(set(near_days)))
    if necropsy:
        add("necropsy", start="primary" if primary else "day1")
    if end_study:
        add("end")
    if each_coll:
        add("each_collection")
    ranged = len(days) > 2 and days == list(range(days[0], days[-1] + 1))
    if (
        (daily or twice)
        and window is None
        and not (tps and daily)
        and not (ranged and not twice)
    ):
        add("daily", slots=slots, except_collection_days=except_coll)
    elif twice and window is not None:
        add("daily", slots=slots)
    if once and not rules:
        add("once")
    if cmax and not any(r.relation == "postdose" for r in rules):
        add("each_dose", relation="postdose", window=[], assumed=True)

    if on_dose_days and not any(r.kind == "each_dose" for r in rules):
        add("each_dose", relation="postdose" if not each_dose_pre else "predose")
    for r in rules:
        if r.timepoints and anchor:
            r.anchor = anchor
        if in_pretest_period:
            r.phase = "pretest"
            continue
        if in_recovery:
            r.phase = "recovery"
        elif in_dosing:
            r.phase = "dosing"
        if r.kind == "days" and out.day_notes:
            r.day_who = {d: [out.day_notes[d]] for d in r.days if d in out.day_notes}
        if r.kind == "weeks" and out.week_notes:
            r.day_who = {w: [out.week_notes[w]] for w in r.weeks if w in out.week_notes}
        if r.kind == "pretest" and -1 in out.day_notes:
            r.day_who = {-1: [out.day_notes[-1]]}
    seen, uniq = set(), []
    for r in rules:
        k = (
            r.kind,
            tuple(r.days),
            tuple(r.slots),
            r.relation,
            tuple(map(str, r.timepoints)),
            tuple(r.window),
        )
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    out.rules = uniq
    rest = re.sub(
        r"\b(?:phase|stage|part)\s*(?:\d+|[ivx]+|[a-d])\b|\bgroups?\s+\d+(?:\s*(?:-|,|and|&|to)\s*\d+)*|\b\d+\s*/\s*sex(?:\s*/\s*\w+)*|"
        r"\b\d+\s+(?:animals?|test systems?|males?|females?|samples?)\b|\bn\s*=\s*\d+|\(\s*n\s*=[^)]*\)|"
        r"\b\d+(?:\.\d+)?\s*(?:µl|μl|ul|ml|mg|g|kg|%|mm|cm)\b",
        " ",
        tx.t,
    )
    left = [
        w
        for w in re.findall(r"[a-z]+|\d+", rest)
        if w not in STOP and (len(w) > 2 or w.isdigit())
    ]
    out.leftover = " ".join(left)
    out.partial = bool(out.rules) and any(
        w in PARTIAL_HINTS or w.isdigit() for w in left
    )
    return out


PARTIAL_HINTS = {
    "week",
    "weeks",
    "month",
    "months",
    "monthly",
    "every",
    "other",
    "through",
    "until",
    "during",
    "gestation",
    "lactation",
    "postnatal",
    "occasion",
    "occasions",
    "interval",
    "intervals",
    "hourly",
    "alternate",
    "cycle",
    "quarterly",
    "biweekly",
    "fortnightly",
    "day",
    "days",
    "hours",
    "hour",
    "minutes",
    "prior",
    "after",
    "before",
    "following",
    "post",
    "pre",
    "midpoint",
}


def _bracket_notes(tx: _Text, out: Timing) -> None:
    """Remember the words in brackets after each day / week number, then blank them."""
    for m in list(
        re.finditer(
            r"\b(days?|weeks?|pretest)\s*((?:\d+\s*)?\([^)]*\)(?:\s*(?:,\s*and|,|\band\b|&)\s*(?:(?:days?|weeks?)\s+)?"
            r"\d+\s*(?:\([^)]*\))?)*)",
            tx.t,
        )
    ):
        kind = m.group(1)
        body = m.group(2)
        if kind == "pretest":
            pm = re.match(r"\s*\(([^)]*)\)", body)
            if pm:
                out.day_notes[-1] = pm.group(1).strip()
            body = body[pm.end() :] if pm else body
        for item in re.finditer(r"(\d+)\s*\(([^)]*)\)", body):
            (out.week_notes if kind.startswith("week") else out.day_notes)[
                int(item.group(1))
            ] = item.group(2).strip()
    # Blank the bracketed notes so the day lists read cleanly.
    tx.t = re.sub(
        r"(?<=\d)\s*\([^)]*\)|(?<=pretest)\s*\([^)]*\)",
        lambda x: " " * len(x.group(0)),
        tx.t,
    )


# Hours after dosing tried in order when a design gives only how many PK time points there are.
PK_LADDER = [1.5, 2, 3, 4, 6, 8, 10, 12, 16, 20, 24, 30, 36, 48, 72, 96, 120, 144, 168]


def default_timepoints(n: int, span_h: float | None = None) -> list[float]:
    """Owner's rule (2026-11-23) for "N time points over 24 hours" with no times given: 15, 30 and
    60 minutes after dosing, then the rest spread out to the end of the span, closer together early
    and wider later (evenly on a log scale from 2 h), so the half-life can be worked out. Hours,
    rounded to usual sampling times; the last one is the end of the span."""
    span = float(span_h or 24.0)
    early = [x for x in (0.25, 0.5, 1.0) if x < span][:n]
    rest = n - len(early)
    if rest <= 0:
        return early
    if rest == 1:
        return [float(x) for x in early + [span]]
    cands = [x for x in PK_LADDER if 1.0 < x < span]
    k = rest - 1  # points between the early ones and the end
    if k > len(
        cands
    ):  # more than the usual times: evenly on a log scale, to the half hour
        lo = early[-1] if early else 0.25
        pts: list[float] = []
        for i in range(1, k + 1):
            v = round(lo * (span / lo) ** (i / (k + 1)) * 2) / 2
            v = max(v, (pts[-1] + 0.5) if pts else lo + 0.5)
            pts.append(min(v, span - 0.5 * (k - i + 1)))
        return [float(x) for x in early + pts + [span]]
    lo = 2.0 if span > 2.0 else cands[0]
    targets = (
        [lo * (span / lo) ** (i / k) for i in range(k)] if k > 1 else [span**0.5]
    )  # from 2 h, short of the end
    picked: list[float] = []
    for i, x in enumerate(targets):
        avail = [v for v in cands if (not picked or v > picked[-1])]
        avail = (
            avail[: len(avail) - (k - 1 - i)] if k - 1 - i > 0 else avail
        )  # leave room for the rest
        picked.append(min(avail, key=lambda v: (abs(v - x), v)))
    return [float(x) for x in early + picked + [span]]
