"""Frequency validation, without a database (spec 3.2, 4.4).

The legacy rule was a computed help string:

    daily       -> "# of times per day (only put one number)"
    weekly      -> "Day(s) of the Week (1-7 Only)"
    study_days  -> "Specific Days During Study"

Nothing enforced any of it, the values were shared ``Float`` records, and what
one meant depended on a field on a different row. This is the truth table that
rule should always have had.
"""

import pytest

from api.v1.study_radar.domain.errors import DomainError
from api.v1.study_radar.domain.pps import (
    MAX_DAILY_OCCURRENCES,
    FrequencyMode,
    minutes_per_occurrence,
    occurrences_per_week,
    validate_frequencies,
)


def _code(mode, values) -> str:
    with pytest.raises(DomainError) as excinfo:
        validate_frequencies(mode, values)
    return excinfo.value.code


# ── Daily ─────────────────────────────────────────────────────────────────────


def test_a_daily_line_takes_exactly_one_number():
    """ "# of times per day (only put one number)" — enforced, not suggested."""
    assert validate_frequencies(FrequencyMode.daily, [3]) == (3,)
    assert _code(FrequencyMode.daily, [2, 3]) == "pps.daily_takes_one_value"


def test_a_repeated_daily_value_is_one_value():
    # [3, 3] says "three times a day" twice, not six times a day.
    assert validate_frequencies(FrequencyMode.daily, [3, 3]) == (3,)


@pytest.mark.parametrize("occurrences", [0, -1, MAX_DAILY_OCCURRENCES + 1])
def test_an_implausible_daily_count_is_refused(occurrences):
    """Not a physical limit — a typo guard. A slipped decimal point otherwise
    becomes a staffing figure nobody reconciles."""
    assert _code(FrequencyMode.daily, [occurrences]) == "pps.daily_out_of_range"


def test_the_daily_boundaries_are_inclusive():
    assert validate_frequencies(FrequencyMode.daily, [1]) == (1,)
    assert validate_frequencies(FrequencyMode.daily, [MAX_DAILY_OCCURRENCES]) == (
        MAX_DAILY_OCCURRENCES,
    )


# ── Weekly ────────────────────────────────────────────────────────────────────


def test_weekdays_run_one_to_seven():
    assert validate_frequencies(FrequencyMode.weekly, [1, 7]) == (1, 7)
    assert _code(FrequencyMode.weekly, [0]) == "pps.weekday_out_of_range"
    assert _code(FrequencyMode.weekly, [8]) == "pps.weekday_out_of_range"


def test_the_offending_weekdays_are_named():
    """A list of which values were wrong, not just that some were. The caller is
    a person fixing a form."""
    with pytest.raises(DomainError) as excinfo:
        validate_frequencies(FrequencyMode.weekly, [1, 9, 3, 12])
    assert excinfo.value.details["values"] == [9, 12]


def test_weekdays_come_back_sorted_and_deduplicated():
    """ "Days 3, 1, 3, 2" and "days 1, 2, 3" are the same schedule, and a caller
    comparing two lines should not have to know that."""
    assert validate_frequencies(FrequencyMode.weekly, [3, 1, 3, 2]) == (1, 2, 3)


# ── Study days ────────────────────────────────────────────────────────────────


def test_study_days_are_positive_whole_numbers():
    assert validate_frequencies(FrequencyMode.study_days, [1, 14, 28]) == (1, 14, 28)
    assert _code(FrequencyMode.study_days, [0]) == "pps.study_day_out_of_range"
    assert _code(FrequencyMode.study_days, [-5]) == "pps.study_day_out_of_range"


def test_an_absurd_study_day_is_refused():
    assert _code(FrequencyMode.study_days, [99999]) == "pps.study_day_out_of_range"


# ── Shared rules ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", list(FrequencyMode))
def test_every_mode_needs_at_least_one_value(mode):
    assert _code(mode, []) == "pps.frequency_required"


@pytest.mark.parametrize("mode", list(FrequencyMode))
def test_a_fractional_frequency_is_refused(mode):
    """The legacy model typed these ``Float``, which is how "day 2.5 of the
    week" became expressible."""
    assert _code(mode, [2.5]) == "pps.frequency_not_an_integer"


@pytest.mark.parametrize("mode", list(FrequencyMode))
def test_a_boolean_is_not_a_frequency(mode):
    """``True == 1`` in Python, so a bool would sail through a naive range
    check and mean something nobody typed."""
    assert _code(mode, [True]) == "pps.frequency_not_an_integer"


# ── Resourcing ────────────────────────────────────────────────────────────────


def test_daily_work_repeats_seven_times_a_week():
    assert occurrences_per_week(FrequencyMode.daily, [3]) == 21


def test_weekly_work_repeats_once_per_named_day():
    assert occurrences_per_week(FrequencyMode.weekly, [1, 3, 5]) == 3


def test_study_day_work_has_no_weekly_rate():
    """Zero, deliberately. A line pinned to specific study days does not repeat
    weekly, and inventing a rate would put a made-up number into a staffing
    decision."""
    assert occurrences_per_week(FrequencyMode.study_days, [1, 14, 28]) == 0


def test_one_pass_costs_minutes_times_animals():
    assert minutes_per_occurrence(2.5, 40) == 100.0
    assert minutes_per_occurrence(0, 40) == 0


def test_negative_workload_inputs_are_refused():
    with pytest.raises(DomainError) as excinfo:
        minutes_per_occurrence(-1, 10)
    assert excinfo.value.code == "pps.negative_workload"
