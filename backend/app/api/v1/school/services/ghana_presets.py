"""Ready-made grade levels, programmes and closures for Ghanaian schools.

Data only (and the holiday arithmetic); ``setup_presets`` writes them. Each is
a starting point the school edits, never a rule:

* Grade levels: Creche and Nursery (private schools), KG 1-2, Primary 1-6
  (Basic 1-6), JHS 1-3 (Basic 7-9) and SHS 1-3.
* Programmes: for basic schools, NaCCA's learning areas grouped the way the
  curriculum is: Kindergarten (KG 1-2), Lower Primary (B1-B3), Upper Primary
  (B4-B6, which adds French and Computing) and the JHS Common Core Programme
  (B7-B9). For SHS, the seven programmes schools are placed into, each with
  the four core subjects and its usual WASSCE electives. The new SHS
  curriculum (2023) is still being rolled out and its subject names vary
  between reports, so the long-standing names are used.
* Closures: Ghana's statutory public holidays under the Public Holidays and
  Commemorative Days Act, 2001 (Act 601) as amended in 2025: Republic Day
  (1 July) is a holiday again and Founders' Day (4 August) a commemorative
  day only. A holiday on a weekend is observed on the next free weekday. The
  two Eids follow the moon and are declared by the Minister for the Interior
  each year, so their dates are estimates to check. GES mid-term breaks are
  listed only for the years GES has published them.

A subject in a programme is "core" in this app's sense (the whole class takes
it): a General Science class all take Physics, though Ghana calls it an
elective. The school can make any subject an elective afterwards.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

# ── Grade levels ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GradeGroup:
    key: str
    label: str
    description: str
    level: str | None  # the school level that suggests it (period_presets)
    names: tuple[str, ...]


def _numbered(prefix: str, count: int) -> tuple[str, ...]:
    return tuple(f"{prefix} {n}" for n in range(1, count + 1))


GRADE_GROUPS: tuple[GradeGroup, ...] = (
    GradeGroup(
        "nursery",
        "Creche and Nursery",
        "Before kindergarten, in private schools.",
        None,
        ("Creche", "Nursery 1", "Nursery 2"),
    ),
    GradeGroup("kg", "Kindergarten", "KG 1 and KG 2.", "primary", _numbered("KG", 2)),
    GradeGroup(
        "primary",
        "Primary",
        "Basic 1 to Basic 6.",
        "primary",
        _numbered("Primary", 6),
    ),
    GradeGroup("jhs", "JHS", "Basic 7 to Basic 9.", "jhs", _numbered("JHS", 3)),
    GradeGroup("shs", "SHS", "Senior high, three years.", "shs", _numbered("SHS", 3)),
)

#: Sequence of each preset grade level: tens, in school order, so a level the
#: school adds later fits between two.
GRADE_SEQUENCE: dict[str, int] = {
    name: (i + 1) * 10
    for i, name in enumerate(n for g in GRADE_GROUPS for n in g.names)
}

_NURSERY = re.compile(r"\b(nursery|creche|crèche|pre-?school|daycare|day\s+care)\b")


def mentions_nursery(text: str | None) -> bool:
    return bool(text and _NURSERY.search(text.lower()))


# ── Programmes and their subjects ─────────────────────────────────────────────


@dataclass(frozen=True)
class Subject:
    code: str
    name: str


S = {
    s.code: s
    for s in (
        # Kindergarten learning areas
        Subject("LANG-LIT", "Language and Literacy"),
        Subject("NUM", "Numeracy"),
        # Basic school
        Subject("ENG", "English Language"),
        Subject("GHL", "Ghanaian Language"),
        Subject("FRE", "French"),
        Subject("MATH", "Mathematics"),
        Subject("SCI", "Science"),
        Subject("OWOP", "Our World Our People"),
        Subject("HIST", "History"),
        Subject("CA", "Creative Arts"),
        Subject("RME", "Religious and Moral Education"),
        Subject("PE", "Physical Education"),
        Subject("COMP", "Computing"),
        Subject("CAD", "Creative Arts and Design"),
        Subject("CT", "Career Technology"),
        Subject("SOC", "Social Studies"),
        Subject("PHE", "Physical and Health Education"),
        # SHS core
        Subject("GSCI", "General Science"),
        # SHS electives
        Subject("BIO", "Biology"),
        Subject("CHEM", "Chemistry"),
        Subject("PHY", "Physics"),
        Subject("EMATH", "Elective Mathematics"),
        Subject("ECON", "Economics"),
        Subject("GEOG", "Geography"),
        Subject("GOVT", "Government"),
        Subject("LIT-ENG", "Literature-in-English"),
        Subject("CRS", "Christian Religious Studies"),
        Subject("BMGT", "Business Management"),
        Subject("FACC", "Financial Accounting"),
        Subject("CACC", "Cost Accounting"),
        Subject("GAGR", "General Agriculture"),
        Subject("ANH", "Animal Husbandry"),
        Subject("CHH", "Crop Husbandry and Horticulture"),
        Subject("FN", "Food and Nutrition"),
        Subject("MIL", "Management in Living"),
        Subject("CTX", "Clothing and Textiles"),
        Subject("GKA", "General Knowledge in Art"),
        Subject("GD", "Graphic Design"),
        Subject("PM", "Picture Making"),
        Subject("TEX", "Textiles"),
        Subject("TD", "Technical Drawing"),
        Subject("BC", "Building Construction"),
        Subject("WW", "Woodwork"),
        Subject("AE", "Applied Electricity"),
    )
}


@dataclass(frozen=True)
class Programme:
    code: str
    name: str
    department: str
    level: str  # "primary", "jhs" or "shs": who it is suggested to
    description: str
    subjects: tuple[str, ...] = field(default=())  # subject codes


_LOWER_PRIMARY = ("ENG", "GHL", "MATH", "SCI", "OWOP", "HIST", "CA", "RME", "PE")
_SHS_CORE = ("ENG", "MATH", "GSCI", "SOC")

PROGRAMMES: tuple[Programme, ...] = (
    Programme(
        "KG",
        "Kindergarten",
        "Kindergarten",
        "primary",
        "KG 1 and KG 2: the four learning areas of the 2019 curriculum.",
        ("LANG-LIT", "NUM", "CA", "OWOP"),
    ),
    Programme(
        "LP",
        "Lower Primary",
        "Primary",
        "primary",
        "Basic 1 to Basic 3.",
        _LOWER_PRIMARY,
    ),
    Programme(
        "UP",
        "Upper Primary",
        "Primary",
        "primary",
        "Basic 4 to Basic 6: lower primary's subjects plus French and Computing.",
        (*_LOWER_PRIMARY, "FRE", "COMP"),
    ),
    Programme(
        "CCP",
        "JHS Common Core Programme",
        "JHS",
        "jhs",
        "Basic 7 to Basic 9.",
        (
            "ENG",
            "GHL",
            "FRE",
            "MATH",
            "SCI",
            "SOC",
            "COMP",
            "CAD",
            "CT",
            "RME",
            "PHE",
        ),
    ),
    Programme(
        "GSC",
        "General Science",
        "Science",
        "shs",
        "Core subjects with Biology, Chemistry, Physics and Elective Mathematics.",
        (*_SHS_CORE, "BIO", "CHEM", "PHY", "EMATH"),
    ),
    Programme(
        "GAR",
        "General Arts",
        "Arts",
        "shs",
        "Core subjects with the usual arts electives; students take three or four.",
        (*_SHS_CORE, "ECON", "GEOG", "GOVT", "HIST", "LIT-ENG", "CRS", "FRE"),
    ),
    Programme(
        "BUS",
        "Business",
        "Business",
        "shs",
        "Core subjects with Business Management, Accounting and Economics.",
        (*_SHS_CORE, "BMGT", "FACC", "CACC", "ECON", "EMATH"),
    ),
    Programme(
        "AGR",
        "Agricultural Science",
        "Agriculture",
        "shs",
        "Core subjects with General Agriculture, Animal Husbandry and Chemistry.",
        (*_SHS_CORE, "GAGR", "ANH", "CHH", "CHEM", "EMATH"),
    ),
    Programme(
        "HEC",
        "Home Economics",
        "Home Economics",
        "shs",
        "Core subjects with Food and Nutrition, Management in Living and more.",
        (*_SHS_CORE, "FN", "MIL", "CTX", "GKA"),
    ),
    Programme(
        "VAR",
        "Visual Arts",
        "Visual Arts",
        "shs",
        "Core subjects with General Knowledge in Art, Graphic Design and more.",
        (*_SHS_CORE, "GKA", "GD", "PM", "TEX"),
    ),
    Programme(
        "TEC",
        "Technical",
        "Technical",
        "shs",
        "Core subjects with Technical Drawing, the trades, Physics and Elective "
        "Mathematics.",
        (*_SHS_CORE, "TD", "BC", "WW", "AE", "PHY", "EMATH"),
    ),
)

# ── Closures ──────────────────────────────────────────────────────────────────

EID_NOTE = (
    "Follows the moon: the Minister for the Interior declares the date each "
    "year. Check it."
)


@dataclass(frozen=True)
class Holiday:
    name: str
    day: date  # the holiday itself
    observed: date  # the weekday the school is shut (same day unless a weekend)
    note: str | None = None


def easter_sunday(year: int) -> date:
    """Western Easter (the anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month, day = divmod(h + l_ - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _first_friday_of_december(year: int) -> date:
    d = date(year, 12, 1)
    return d + timedelta(days=(4 - d.weekday()) % 7)


#: Expected dates of the two Eids in Ghana. Lunar, so estimates: the
#: government confirms each one shortly before.
EIDS: dict[int, tuple[date, date]] = {
    2025: (date(2025, 3, 31), date(2025, 6, 6)),
    2026: (date(2026, 3, 20), date(2026, 5, 27)),
    2027: (date(2027, 3, 10), date(2027, 5, 17)),
    2028: (date(2028, 2, 27), date(2028, 5, 5)),
    2029: (date(2029, 2, 15), date(2029, 4, 24)),
    2030: (date(2030, 2, 5), date(2030, 4, 14)),
}


def _holidays_of(year: int) -> list[tuple[str, date, str | None]]:
    easter = easter_sunday(year)
    days: list[tuple[str, date, str | None]] = [
        ("New Year's Day", date(year, 1, 1), None),
        ("Constitution Day", date(year, 1, 7), None),
        ("Independence Day", date(year, 3, 6), None),
        ("Good Friday", easter - timedelta(days=2), None),
        ("Easter Monday", easter + timedelta(days=1), None),
        ("May Day", date(year, 5, 1), None),
        ("Republic Day", date(year, 7, 1), None),
        ("Kwame Nkrumah Memorial Day", date(year, 9, 21), None),
        ("Farmers' Day", _first_friday_of_december(year), None),
        ("Christmas Day", date(year, 12, 25), None),
        ("Boxing Day", date(year, 12, 26), None),
    ]
    if year in EIDS:
        fitr, adha = EIDS[year]
        days += [("Eid al-Fitr", fitr, EID_NOTE), ("Eid al-Adha", adha, EID_NOTE)]
    return sorted(days, key=lambda d: d[1])


def public_holidays(start: date, end: date) -> list[Holiday]:
    """The statutory holidays from ``start`` to ``end`` (both included). One
    on a Saturday or Sunday is observed on the next weekday not already a
    holiday (Christmas on a Saturday: Monday; Boxing Day: Tuesday)."""
    out: list[Holiday] = []
    taken: set[date] = set()
    for year in range(start.year, end.year + 1):
        listed = _holidays_of(year)
        taken |= {d for _, d, _ in listed if d.weekday() < 5}
        for name, day, note in listed:
            observed = day
            while observed.weekday() >= 5 or (observed != day and observed in taken):
                observed += timedelta(days=1)
            taken.add(observed)
            if start <= observed <= end:
                out.append(Holiday(name, day, observed, note))
    return out


@dataclass(frozen=True)
class Break:
    name: str
    start: date
    end: date
    level: str  # "basic" or "shs"
    note: str


#: Mid-term breaks GES has published. Vacations are not listed: they fall
#: between terms, which the academic year's term dates already leave out.
GES_BREAKS: tuple[Break, ...] = (
    Break(
        "Mid-term break (Term 1)",
        date(2026, 11, 5),
        date(2026, 11, 6),
        "basic",
        "GES 2026/27 calendar for basic schools.",
    ),
)
