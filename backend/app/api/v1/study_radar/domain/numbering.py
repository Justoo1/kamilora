"""Study-number composition — pure string formatting, no I/O.

The production format is ``SCYY-NNNS``:

    4125-0214  =  study code 4, site 1, year 25, counter 021, species 4
    1125-0011  =  study code 1, site 1, year 25, counter 001, species 1

Each of study code, site and species contributes a single digit taken from its
reference value's ``number_value``. The counter is drawn elsewhere (see
``services/numbering.py``) from the platform ``sequences`` module — this module
only formats, so it can be tested exhaustively without a database.

Why the counter is NOT reset here: the legacy implementation rolled over past
999 by writing ``number_next_actual = 2`` and returning the literal string
``"001"``, which collides with the number it just handed out. Rollover is a
property of the sequence (a year-scoped ``no_gap`` sequence), not of the
formatter, and the unique constraint on ``study_number`` is the backstop.
"""

from __future__ import annotations

from .errors import DomainError

# Width the counter is padded to. Counters at or above 10**COUNTER_PADDING are
# rendered at their natural width rather than truncated or wrapped — a study
# number that is one character longer is a cosmetic problem; a duplicate study
# number is a GLP problem.
COUNTER_PADDING = 3


def format_study_number(
    *,
    study_code_number: int,
    site_number: int,
    species_number: int,
    year: int,
    counter: int,
) -> str:
    """Compose a study number from its five parts.

    ``year`` may be given as a full year (2025) or a two-digit year (25); both
    render as ``25``.
    """
    for label, value in (
        ("study_code_number", study_code_number),
        ("site_number", site_number),
        ("species_number", species_number),
    ):
        if value is None or value < 0:
            raise DomainError(
                "study_number.invalid_part",
                f"{label} must be a non-negative integer, got {value!r}",
                status_hint=422,
            )
    if counter < 1:
        raise DomainError(
            "study_number.invalid_counter",
            f"counter must be >= 1, got {counter!r}",
            status_hint=422,
        )

    yy = year % 100
    return (
        f"{study_code_number}{site_number}{yy:02d}"
        f"-{counter:0{COUNTER_PADDING}d}{species_number}"
    )
