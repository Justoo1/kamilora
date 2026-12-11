"""Provantis Program Setup frequencies — the rule the legacy left to a tooltip.

``study.pps_line.frequency`` stored its values as the *name* of a record, typed
``Float``, shared across every line in the database. What a value meant depended
on the line's ``frequency_type``, and that meaning was communicated by a
computed help string:

    daily       -> "# of times per day (only put one number)"
    weekly      -> "Day(s) of the Week (1-7 Only)"
    study_days  -> "Specific Days During Study"

Nothing enforced any of it. A weekly line could carry day 9; a daily line could
carry three separate numbers; and because the frequency records were shared,
editing one to fix a typo silently changed every study that referenced it.

This module is that rule, written down. Pure — no session, no FastAPI — so the
truth table can be tested without a database, and so the same function guards
the API and any future import.
"""

from __future__ import annotations

import enum
from collections.abc import Sequence

from .errors import DomainError


class FrequencyMode(str, enum.Enum):
    """How a line's frequency values should be read.

    One field, not two. The legacy model carried both a ``frequency_type``
    selection and a ``frequency_type_id`` many2one to a lookup table, which
    could disagree with each other and did.
    """

    #: How many times per day. Exactly one value.
    daily = "daily"
    #: Which days of the week, 1 (Monday) to 7 (Sunday).
    weekly = "weekly"
    #: Specific numbered days of the study.
    study_days = "study_days"


#: The most times a day an activity can plausibly be scheduled. Not a physical
#: limit -- a typo guard. Anything above this is a slipped decimal point, and
#: the alternative to rejecting it is a resourcing figure nobody reconciles.
MAX_DAILY_OCCURRENCES = 24

#: Monday to Sunday.
WEEKDAY_RANGE = (1, 7)

#: A study that runs longer than this is not a study, it is a typo.
MAX_STUDY_DAY = 3650

HELP_TEXT: dict[FrequencyMode, str] = {
    FrequencyMode.daily: "How many times per day (a single number).",
    FrequencyMode.weekly: "Which days of the week, 1 (Monday) to 7 (Sunday).",
    FrequencyMode.study_days: "Which numbered days of the study.",
}


def validate_frequencies(mode: FrequencyMode, values: Sequence[int]) -> tuple[int, ...]:
    """Check a line's frequency values against its mode, and normalise them.

    Returns the values sorted and de-duplicated. Raises ``DomainError``;
    services translate it to HTTP.

    Sorting is part of the contract rather than a nicety: "days 3, 1, 2" and
    "days 1, 2, 3" are the same schedule, and a caller comparing two lines
    should not have to know that.
    """
    if not values:
        raise DomainError(
            "pps.frequency_required",
            f"A {mode.value} line needs at least one value. {HELP_TEXT[mode]}",
            status_hint=422,
        )

    if any(not isinstance(v, int) or isinstance(v, bool) for v in values):
        raise DomainError(
            "pps.frequency_not_an_integer",
            (
                "Frequencies are whole numbers. The legacy model stored them as "
                "floats, which is how 'day 2.5 of the week' became expressible."
            ),
            status_hint=422,
        )

    if mode is FrequencyMode.daily:
        if len(set(values)) != 1:
            raise DomainError(
                "pps.daily_takes_one_value",
                (
                    "A daily line is how many times per day, so it takes exactly "
                    f"one number. Got {len(set(values))}."
                ),
                status_hint=422,
                values=sorted(set(values)),
            )
        occurrences = values[0]
        if not 1 <= occurrences <= MAX_DAILY_OCCURRENCES:
            raise DomainError(
                "pps.daily_out_of_range",
                (f"{occurrences} times per day is outside 1..{MAX_DAILY_OCCURRENCES}."),
                status_hint=422,
            )
        return (occurrences,)

    if mode is FrequencyMode.weekly:
        low, high = WEEKDAY_RANGE
        bad = sorted({v for v in values if not low <= v <= high})
        if bad:
            raise DomainError(
                "pps.weekday_out_of_range",
                (f"Days of the week run {low} (Monday) to {high} (Sunday). Got {bad}."),
                status_hint=422,
                values=bad,
            )
        return tuple(sorted(set(values)))

    bad = sorted({v for v in values if v < 1 or v > MAX_STUDY_DAY})
    if bad:
        raise DomainError(
            "pps.study_day_out_of_range",
            f"Study days run 1..{MAX_STUDY_DAY}. Got {bad}.",
            status_hint=422,
            values=bad,
        )
    return tuple(sorted(set(values)))


def occurrences_per_week(mode: FrequencyMode, values: Sequence[int]) -> int:
    """How often a line happens in a week, for the resourcing estimate.

    ``study_days`` returns 0: a line pinned to specific study days does not
    repeat weekly, and pretending otherwise would put a made-up number into a
    staffing figure.
    """
    if mode is FrequencyMode.daily:
        return values[0] * 7 if values else 0
    if mode is FrequencyMode.weekly:
        return len(set(values))
    return 0


def minutes_per_occurrence(minutes_per_animal: float, animal_count: int) -> float:
    """Time one pass over the animals takes.

    Trivial, and here rather than inline because it is the one place the
    resourcing estimate is defined -- the legacy module computed nothing at all
    from ``time_required_per_animal``, so the field existed and meant nothing.
    """
    if minutes_per_animal < 0 or animal_count < 0:
        raise DomainError(
            "pps.negative_workload",
            "Minutes per animal and animal counts cannot be negative.",
            status_hint=422,
        )
    return minutes_per_animal * animal_count
