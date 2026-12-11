"""PDF `format_date`: a timestamp prints the calendar day in the company's time
zone, not UTC's (CB-05). US SOP readings done in the evening, Chicago time,
printed as the next day before (2026-10-26)."""

from datetime import UTC, date, datetime

from core.report_engine import _env, _filter_format_date

# 3 May 2020, 10:55 pm in Chicago.
EVENING_IN_CHICAGO = datetime(2020, 5, 4, 3, 55, 40, tzinfo=UTC)


def _render(value, company):
    return _env.from_string("{{ v | format_date(company.date_format) }}").render(
        v=value, company=company
    )


def test_timestamp_prints_the_company_time_zone_day():
    company = {"date_format": "DD-MON-YYYY", "timezone": "America/Chicago"}
    assert _render(EVENING_IN_CHICAGO, company) == "03-MAY-2020"


def test_same_timestamp_is_the_next_day_in_nairobi():
    company = {"date_format": "DD-MON-YYYY", "timezone": "Africa/Nairobi"}
    assert _render(EVENING_IN_CHICAGO, company) == "04-MAY-2020"


def test_company_row_object_works_too():
    class CompanyRow:
        date_format = "MM/DD/YYYY"
        timezone = "America/Chicago"

    assert _render(EVENING_IN_CHICAGO, CompanyRow()) == "05/03/2020"


def test_plain_dates_are_not_shifted():
    company = {"date_format": "MM/DD/YYYY", "timezone": "America/Chicago"}
    assert _render(date(2020, 5, 4), company) == "05/04/2020"
    assert _render("2020-05-04", company) == "05/04/2020"


def test_unknown_time_zone_falls_back_without_error():
    assert _filter_format_date(EVENING_IN_CHICAGO, "MM/DD/YYYY", "Not/AZone") in (
        "05/03/2020",
        "05/04/2020",
    )
