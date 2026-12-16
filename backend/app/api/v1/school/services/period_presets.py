"""Ready-made school days for Ghanaian schools, and which one fits a school.

A preset is only a starting point: populating creates ordinary periods the
school then edits like any other. The bell times are the common shape of a
Ghanaian school day, not a GES rule (GES lets each school and its district set
opening and closing times):

* Primary (KG to Basic 6): NaCCA's 2019 standards-based curriculum gives
  primary subjects 30-minute periods (English in Basic 1-3: ten a week, two a
  day), so ten 30-minute periods fill a school week of 50.
* JHS (Basic 7-9): the Common Core Programme gives 50-minute periods, eight a
  day (400 minutes of teaching), with a break and lunch on top.
* SHS: no national period length was found in the 2023 SHS curriculum. Forty
  minutes, ten a day, from 07:00 is the common practice and gives the same 400
  minutes a day as JHS.

Which preset fits comes from the school type typed on the profile ("Primary
and JHS") and the names of the active grade levels ("JHS 1", "Basic 8"). The
periods are one set for the whole school, so a school with more than one level
is offered the highest level's day and can pick another.
"""

import re
from dataclasses import dataclass
from datetime import time
from typing import Final, Literal

Level = Literal["primary", "jhs", "shs"]
PRIMARY: Final = "primary"
JHS: Final = "jhs"
SHS: Final = "shs"
LEVEL_ORDER: tuple[Level, ...] = (PRIMARY, JHS, SHS)


@dataclass(frozen=True)
class PresetPeriod:
    name: str
    start: str  # "HH:MM"
    end: str
    is_break: bool = False


@dataclass(frozen=True)
class Preset:
    key: Level
    label: str
    description: str
    periods: tuple[PresetPeriod, ...]


def _day(start: str, length: int, plan: list) -> tuple[PresetPeriod, ...]:
    """Lay out ``plan`` from ``start``: an int is that many ``length``-minute
    lessons, numbered on from the last; a (name, minutes) pair is a break."""
    h, m = map(int, start.split(":"))
    clock = h * 60 + m
    lesson = 0
    out: list[PresetPeriod] = []

    def hhmm(minutes: int) -> str:
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    for step in plan:
        if isinstance(step, int):
            for _ in range(step):
                lesson += 1
                out.append(
                    PresetPeriod(f"Period {lesson}", hhmm(clock), hhmm(clock + length))
                )
                clock += length
        else:
            name, minutes = step
            out.append(PresetPeriod(name, hhmm(clock), hhmm(clock + minutes), True))
            clock += minutes
    return tuple(out)


PRESETS: dict[Level, Preset] = {
    PRIMARY: Preset(
        key=PRIMARY,
        label="Primary (KG to Basic 6)",
        description=(
            "Ten 30-minute periods, 08:00 to 14:00, with a snack break and lunch. "
            "NaCCA's primary curriculum sets 30-minute periods."
        ),
        periods=_day("08:00", 30, [4, ("Snack Break", 30), 4, ("Lunch", 30), 2]),
    ),
    JHS: Preset(
        key=JHS,
        label="JHS (Basic 7 to 9)",
        description=(
            "Eight 50-minute periods, 07:30 to 15:10, with a break and lunch. "
            "The Common Core Programme sets 50-minute periods, eight a day."
        ),
        periods=_day("07:30", 50, [3, ("Break", 30), 3, ("Lunch", 30), 2]),
    ),
    SHS: Preset(
        key=SHS,
        label="SHS (Senior High)",
        description=(
            "Ten 40-minute periods, 07:00 to 14:50, with a break and lunch: "
            "the usual senior high school day."
        ),
        periods=_day("07:00", 40, [4, ("Break", 30), 3, ("Lunch", 40), 3]),
    ),
}

# Each level is tested on its own; a name can speak of more than one.
_LEVEL_PATTERNS: dict[Level, re.Pattern[str]] = {
    SHS: re.compile(
        r"\b(shs|shts|sss|senior\s+high|senior\s+secondary|form\s*[1-4])\b"
        r"|(?<!junior )\bsecondary\b"
        r"|\b(basic|b|grade|class)\s*-?\s*1[0-2]\b"
    ),
    JHS: re.compile(
        r"\b(jhs|jss|junior\s+high|junior\s+secondary)\b"
        r"|\b(basic|b|grade|class)\s*-?\s*[789]\b"
    ),
    PRIMARY: re.compile(
        r"\b(primary|kindergarten|nursery|creche|crèche|pre-?school|kg\s*\d?)\b"
        r"|\b(basic|b|grade|class|p)\s*-?\s*[1-6]\b"
    ),
}
# "Basic school" with no class number: in Ghana that is KG to JHS.
_BASIC_SCHOOL = re.compile(r"\bbasic\b(?!\s*-?\s*\d)")


def levels_in(text: str | None) -> set[Level]:
    """The school levels a school type or grade level name speaks of."""
    if not text:
        return set()
    low = " ".join(text.lower().split())
    found: set[Level] = {lv for lv, rx in _LEVEL_PATTERNS.items() if rx.search(low)}
    if _BASIC_SCHOOL.search(low):
        found.update((PRIMARY, JHS))
    return found


@dataclass(frozen=True)
class Detection:
    levels: tuple[Level, ...]  # lowest first
    recommended: Level | None
    reason: str | None


def detect(school_type: str | None, grade_levels: list[str]) -> Detection:
    """Which levels the school teaches, and the preset to offer first.

    The school type is read first; the grade levels add what it doesn't say
    (a type of "Private school" says nothing, its "JHS 1" level does)."""
    from_type = levels_in(school_type)
    from_grades: set[Level] = set()
    named: list[str] = []
    for name in grade_levels:
        found = levels_in(name) - from_type
        if found:
            from_grades |= found
            named.append(name)
    levels: tuple[Level, ...] = tuple(
        lv for lv in LEVEL_ORDER if lv in from_type | from_grades
    )
    if not levels:
        return Detection((), None, None)
    parts = []
    if from_type:
        parts.append(f"the school type '{(school_type or '').strip()}'")
    if named:
        shown = ", ".join(named[:3]) + (" …" if len(named) > 3 else "")
        parts.append(f"the grade levels {shown}")
    reason = "From " + " and ".join(parts) + "."
    return Detection(levels, levels[-1], reason)


def shifted(preset: Preset, start: time | None) -> list[tuple[str, time, time, bool]]:
    """The preset's periods moved so the day starts at ``start``. Raises
    ValueError when the day would run past midnight."""
    first = preset.periods[0].start
    h, m = map(int, first.split(":"))
    offset = 0 if start is None else start.hour * 60 + start.minute - (h * 60 + m)
    rows = []
    for p in preset.periods:
        a = _minutes(p.start) + offset
        b = _minutes(p.end) + offset
        if a < 0 or b > 23 * 60 + 59:
            raise ValueError("The day would run past midnight.")
        rows.append((p.name, time(a // 60, a % 60), time(b // 60, b % 60), p.is_break))
    return rows


def _minutes(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m
