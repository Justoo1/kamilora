"""Business-day arithmetic for the milestone cascade."""

from datetime import date

import pytest

from api.v1.study_radar.domain.errors import DomainError
from api.v1.study_radar.domain.scheduling import (
    add_business_days,
    business_days_between,
    derive_window,
    is_business_day,
    next_business_day,
)

# 2026-06-15 is a Monday; 2026-06-20/21 is the following weekend.
MON = date(2026, 6, 15)
FRI = date(2026, 6, 19)
SAT = date(2026, 6, 20)
SUN = date(2026, 6, 21)
NEXT_MON = date(2026, 6, 22)


def test_weekends_are_not_business_days():
    assert is_business_day(MON)
    assert is_business_day(FRI)
    assert not is_business_day(SAT)
    assert not is_business_day(SUN)


def test_a_holiday_is_not_a_business_day():
    assert not is_business_day(MON, frozenset({MON}))


def test_next_business_day_is_a_no_op_on_a_weekday():
    assert next_business_day(MON) == MON


def test_next_business_day_skips_the_weekend():
    assert next_business_day(SAT) == NEXT_MON


def test_next_business_day_skips_a_holiday_run():
    holidays = frozenset({NEXT_MON, date(2026, 6, 23)})
    assert next_business_day(SAT, holidays) == date(2026, 6, 24)


def test_adding_zero_days_does_not_snap_to_a_weekday():
    """Silently moving a date the caller did not ask to move would shift a
    schedule nobody requested."""
    assert add_business_days(SAT, 0) == SAT


def test_adding_business_days_skips_the_weekend():
    assert add_business_days(FRI, 1) == NEXT_MON


def test_adding_a_full_week_lands_a_week_later():
    assert add_business_days(MON, 5) == date(2026, 6, 22)


def test_subtracting_business_days_skips_the_weekend():
    assert add_business_days(NEXT_MON, -1) == FRI


def test_adding_business_days_skips_holidays_too():
    assert add_business_days(FRI, 1, {NEXT_MON}) == date(2026, 6, 23)


def test_business_days_between_excludes_the_end():
    assert business_days_between(MON, FRI) == 4


def test_business_days_between_is_zero_for_the_same_day():
    assert business_days_between(MON, MON) == 0


def test_business_days_between_is_signed():
    assert business_days_between(FRI, MON) == -4


def test_business_days_between_ignores_the_weekend():
    assert business_days_between(FRI, NEXT_MON) == 1


def test_derive_window_places_completion_then_works_back_to_start():
    start, completion = derive_window(
        previous_completion=MON,
        offset_days_from_previous=5,
        duration_days=2,
    )
    assert completion == date(2026, 6, 22)
    assert start == date(2026, 6, 18)


def test_derive_window_with_zero_duration_is_a_same_day_milestone():
    start, completion = derive_window(
        previous_completion=MON, offset_days_from_previous=1, duration_days=0
    )
    assert start == completion


def test_derive_window_never_inverts_the_dates():
    """The DB CHECK on the milestone table would reject an inverted window; the
    cascade must not be able to produce one in the first place."""
    for offset in range(0, 12):
        for duration in range(0, 12):
            start, completion = derive_window(
                previous_completion=MON,
                offset_days_from_previous=offset,
                duration_days=duration,
            )
            assert start <= completion


def test_derive_window_lands_on_business_days():
    start, completion = derive_window(
        previous_completion=FRI, offset_days_from_previous=0, duration_days=1
    )
    assert is_business_day(start)
    assert is_business_day(completion)


@pytest.mark.parametrize(
    ("offset", "duration"),
    [(-1, 1), (1, -1)],
)
def test_negative_template_values_are_rejected(offset, duration):
    with pytest.raises(DomainError):
        derive_window(
            previous_completion=MON,
            offset_days_from_previous=offset,
            duration_days=duration,
        )
