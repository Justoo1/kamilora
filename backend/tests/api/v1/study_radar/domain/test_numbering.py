"""Study-number composition (spec 5.2).

The two examples pinned below are the numbers the spec quotes from production;
they are what makes this more than a test of the format string.
"""

import pytest

from api.v1.study_radar.domain.errors import DomainError
from api.v1.study_radar.domain.numbering import format_study_number


def test_matches_production_example_4125_0214():
    assert (
        format_study_number(
            study_code_number=4,
            site_number=1,
            species_number=4,
            year=2025,
            counter=21,
        )
        == "4125-0214"
    )


def test_matches_production_example_1125_0011():
    assert (
        format_study_number(
            study_code_number=1,
            site_number=1,
            species_number=1,
            year=2025,
            counter=1,
        )
        == "1125-0011"
    )


def test_two_digit_year_is_accepted_identically():
    full = format_study_number(
        study_code_number=2, site_number=1, species_number=3, year=2026, counter=7
    )
    short = format_study_number(
        study_code_number=2, site_number=1, species_number=3, year=26, counter=7
    )
    assert full == short == "2126-0073"


def test_year_2000_renders_as_00_not_empty():
    assert (
        format_study_number(
            study_code_number=1, site_number=1, species_number=1, year=2000, counter=1
        )
        == "1100-0011"
    )


def test_rollover_past_999_widens_rather_than_wrapping():
    """The legacy bug: past 999 the sequence reset and returned the literal
    "001", colliding with a number already issued. Widening keeps every number
    distinct, which is the property that actually matters."""
    at_999 = format_study_number(
        study_code_number=4, site_number=1, species_number=4, year=2025, counter=999
    )
    at_1000 = format_study_number(
        study_code_number=4, site_number=1, species_number=4, year=2025, counter=1000
    )
    assert at_999 == "4125-9994"
    assert at_1000 == "4125-10004"
    assert at_999 != at_1000


def test_a_run_across_the_rollover_boundary_is_collision_free():
    numbers = [
        format_study_number(
            study_code_number=4,
            site_number=1,
            species_number=4,
            year=2025,
            counter=n,
        )
        for n in range(990, 1010)
    ]
    assert len(set(numbers)) == len(numbers)


@pytest.mark.parametrize("counter", [0, -1])
def test_counter_must_be_positive(counter):
    with pytest.raises(DomainError) as exc:
        format_study_number(
            study_code_number=1,
            site_number=1,
            species_number=1,
            year=2025,
            counter=counter,
        )
    assert exc.value.code == "study_number.invalid_counter"


def test_negative_reference_number_is_rejected():
    with pytest.raises(DomainError) as exc:
        format_study_number(
            study_code_number=-1,
            site_number=1,
            species_number=1,
            year=2025,
            counter=1,
        )
    assert exc.value.code == "study_number.invalid_part"
