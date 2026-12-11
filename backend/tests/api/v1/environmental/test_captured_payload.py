"""The parser, held to a response the vendor actually sent.

Every other test in this directory feeds the parser rows **we wrote**. That
proves the mapping is self-consistent; it cannot prove the mapping is right,
because the wire format in `services/hobolink.py` is an informed reconstruction
from the legacy microservice rather than a captured one.

This closes that. It is the only test here whose input nobody on this team
chose, and it is deliberately the strictest: an unmapped `sensor_measurement_type`
or an unrecognised unit fails the build rather than logging a warning. That
inversion is the point. At runtime those rows are *dropped*, which is the one
failure mode that looks like success — the poll returns ok, the chart draws,
and one metric quietly stops existing. A vendor renaming "Air Velocity" should
break CI, not a chart nobody was watching.

**These tests skip until at least one fixture exists.** Create one with:

    make env-capture serial=<a logger that is reporting> hours=1

which saves the raw JSON here and tells you immediately whether anything in it
is unreadable. Commit the file: it is the record of what the vendor sent on the
day the module went live, and the thing a future vendor change is measured
against.

Every `fixtures/licor_*.json` is run as a separate case. One logger reports one
sensor set, so capturing a second logger with different sensors is how the rest
of the vendor vocabulary gets covered:

    make env-capture serial=<logger with air velocity> hours=1 \
        out=tests/api/v1/environmental/fixtures/licor_v1_data_airvel.json

Capture fresh if the vendor ever changes its API version — a fixture that has
drifted from reality is worse than none, because it reports confidence.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.v1.environmental.domain.enums import CANONICAL_UNITS
from api.v1.environmental.services.hobolink import parse_rows

FIXTURE_DIR = Path(__file__).parent / "fixtures"

#: Every captured payload, not just the first. One logger carries one sensor
#: set — the first capture covered temperature, humidity and light only, so
#: "Air Velocity", "Dew Point" and their units stayed unverified until a logger
#: carrying those was captured too. Each file is a separate test case, so
#: adding coverage is dropping in a file.
FIXTURES = sorted(FIXTURE_DIR.glob("licor_*.json"))

SKIP_REASON = (
    "No captured vendor payload in tests/api/v1/environmental/fixtures/. "
    "Run `make env-capture serial=<sn> hours=1` once a LiCOR Cloud credential "
    "exists. Until then the wire format is unverified — see Task 1 of "
    "docs/ENVIRONMENTAL_REMAINING_WORK.md."
)

pytestmark = pytest.mark.skipif(not FIXTURES, reason=SKIP_REASON)


@pytest.fixture(params=[f.name for f in FIXTURES], scope="module")
def payload(request) -> dict:
    return json.loads((FIXTURE_DIR / request.param).read_text())


@pytest.fixture(scope="module")
def rows(payload) -> list[dict]:
    assert "data" in payload, (
        "The captured response has no 'data' key, but fetch_readings reads rows "
        f"from payload['data']. Top-level keys: {sorted(payload)}. That single "
        "string is the difference between ingest working and ingest silently "
        "returning nothing forever."
    )
    assert isinstance(payload["data"], list)
    return payload["data"]


def test_the_capture_is_worth_having(rows):
    """An empty capture proves nothing and must not read as a pass."""
    assert rows, (
        "The captured payload has no rows. It cannot verify a wire format. "
        "Re-capture with a wider --hours, or a logger that is reporting."
    )


def test_every_row_is_understood(rows):
    """No row is dropped for unknown vocabulary.

    This is the assertion the whole file exists for. `dropped` carries exactly
    what the live poll would have discarded, so a failure here is a preview of
    data loss rather than a style complaint.
    """
    dropped: set[str] = set()
    parse_rows(rows, dropped=dropped)
    assert not dropped, (
        "The vendor sent values this build cannot read, and they would NOT be "
        "stored:\n  - "
        + "\n  - ".join(sorted(dropped))
        + "\n\nAdd them to HOBOLINK_MEASUREMENT_MAP / UNIT_ALIASES in "
        "api/v1/environmental/domain/enums.py."
    )


def test_the_whole_payload_survives_the_parser(rows):
    """Rows in, readings out — allowing only for rows with no value.

    A vendor row with a null `value` is legitimate (a sensor that was not
    reporting at that instant). Anything else lost between the two counts is a
    parser bug, and counting is the only way to see it: `parse_rows` returns a
    list, so silent attrition looks exactly like a quiet hour.
    """
    parsed = parse_rows(rows)
    with_values = [row for row in rows if row.get("value") is not None]
    assert len(parsed) == len(with_values), (
        f"{len(with_values)} rows carried a value but only {len(parsed)} parsed. "
        "Something is being discarded for a reason other than a missing value."
    )


def test_parsed_readings_are_storable(rows):
    """What comes out is what `upsert_readings` requires of it.

    The natural key is (company, device, sensor, metric, reading_at); a NULL in
    any part of it does not dedup in Postgres, which is how the legacy ended up
    re-inserting the same sample forever.
    """
    parsed = parse_rows(rows)
    for reading in parsed:
        assert reading.logger_sn, "a reading with no logger serial cannot be stored"
        assert reading.sensor_sn is not None, "sensor_sn must be '' not None"
        assert reading.reading_at.tzinfo is not None, (
            "readings must be timezone-aware — the legacy stored naive local "
            f"timestamps and lost what they meant ({reading.reading_at!r})"
        )
        assert isinstance(reading.value, float)
        assert reading.metric in CANONICAL_UNITS


def test_timestamps_are_utc(rows):
    """The vendor documents UTC; this is where we find out if that is true.

    A non-UTC offset is not automatically wrong, but it is not something to
    discover from a chart that is seven hours out — which is exactly the legacy
    InTemp bug (`reformat_date_str` localised to US/Arizona and then formatted
    the un-localised object).
    """
    parsed = parse_rows(rows)
    offsets = {reading.reading_at.utcoffset() for reading in parsed}
    assert offsets, "no readings parsed"
    from datetime import timedelta

    assert offsets == {timedelta(0)}, (
        f"captured timestamps carry offsets {offsets}, not UTC. _parse_timestamp "
        "assumes UTC when the vendor sends no offset — check which case this is "
        "before trusting any stored reading_at."
    )
