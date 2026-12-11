"""Vendor parsing and the failure taxonomy.

Two things the legacy got wrong that these pin:

* It decided what had gone wrong by comparing the vendor's error *text* against
  three literal English sentences, so a reworded message read as success. Here
  the HTTP status decides, and the resulting :class:`PollStatus` says whether a
  retry could possibly help.
* It never called ``raise_for_status()``, so an error body went straight into
  ``json.loads`` and whatever that raised was caught by ``except ValueError:
  pass``. A rotated credential produced a module that ran forever, wrote
  nothing, and logged nothing.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx
import pytest

from api.v1.environmental.domain.enums import DeviceVendor, Metric, PollStatus
from api.v1.environmental.services import hobolink
from api.v1.environmental.services.vendor_credentials import VendorCredentials

CREDS = VendorCredentials(
    vendor=DeviceVendor.hobolink,
    base_url="https://api.licor.cloud",
    static_token="test-token",
)


# ── Parsing ───────────────────────────────────────────────────────────────


def test_parses_the_licor_wire_format():
    """``value``/``unit``, not ``siValue``/``siUnit``.

    Onset moved HOBOlink to LiCOR Cloud and the field names changed with it.
    The Odoo addon still reads as though the old names apply; they do not.
    """
    rows = [
        {
            "logger_sn": "21320977",
            "sensor_sn": "21320977-1",
            "timestamp": "2026-06-01 12:00:00",
            "data_type": "Temperature",
            "value": "21.47",
            "unit": "°C",
            "sensor_measurement_type": "Temperature",
        }
    ]
    parsed = hobolink.parse_rows(rows)

    assert len(parsed) == 1
    reading = parsed[0]
    assert reading.logger_sn == "21320977"
    assert reading.sensor_sn == "21320977-1"
    assert reading.metric is Metric.temperature
    assert reading.value == pytest.approx(21.47)
    assert reading.reading_at == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def test_naive_timestamps_are_treated_as_utc_not_stripped():
    """The legacy did ``timestamp.replace('Z', '')`` into a naive column —
    discarding the one marker that said what the instant meant."""
    for raw in ("2026-06-01T12:00:00Z", "2026-06-01 12:00:00", "2026-06-01T12:00:00"):
        parsed = hobolink.parse_rows(
            [
                {
                    "logger_sn": "X",
                    "timestamp": raw,
                    "value": 1.0,
                    "unit": "°C",
                    "sensor_measurement_type": "Temperature",
                }
            ]
        )
        assert parsed[0].reading_at.tzinfo is not None
        assert parsed[0].reading_at == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def test_air_velocity_is_not_silently_dropped():
    """The microservice branched on three measurement types and discarded the
    rest without a word, so Air Velocity was collected and thrown away on every
    request."""
    rows = [
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": 0.35,
            "unit": "m/s",
            "sensor_measurement_type": "Air Velocity",
        }
    ]
    parsed = hobolink.parse_rows(rows)
    assert len(parsed) == 1
    assert parsed[0].metric is Metric.air_velocity


def test_an_unmapped_measurement_type_is_skipped_loudly(caplog):
    rows = [
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": 1.0,
            "unit": "ppm",
            "sensor_measurement_type": "Carbon Dioxide",
        }
    ]
    parsed = hobolink.parse_rows(rows)
    assert parsed == []
    assert "Carbon Dioxide" in caplog.text


def test_a_wrong_unit_is_skipped_rather_than_coerced(caplog):
    """A Fahrenheit value stored as Celsius is worse than a missing reading,
    because nothing downstream can tell."""
    rows = [
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": 71.6,  # 22 °C in Fahrenheit
            "unit": "°F",
            "sensor_measurement_type": "Temperature",
        }
    ]
    parsed = hobolink.parse_rows(rows)
    assert parsed == []
    assert "°F" in caplog.text


def test_a_dropped_row_is_reported_to_the_caller_not_just_the_log(caplog):
    """The silent-data-loss guard.

    An unmapped sensor type is the one failure that looks like success: the
    poll returns ok, the chart draws, and one metric quietly stops existing.
    A log line is not enough — nobody reads container logs on a good day — so
    `parse_rows` reports what it refused, `poll_batch` writes that onto the
    device's `last_poll_error`, and the device page renders it.
    """
    rows = [
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": 1.0,
            "unit": "ppm",
            "sensor_measurement_type": "Carbon Dioxide",
        },
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": 71.6,  # Fahrenheit, which this build will not coerce
            "unit": "°F",
            "sensor_measurement_type": "Temperature",
        },
    ]
    dropped: set[str] = set()
    assert hobolink.parse_rows(rows, dropped=dropped) == []

    reported = " | ".join(sorted(dropped))
    assert "Carbon Dioxide" in reported
    assert "°F" in reported and "temperature" in reported

    # ERROR, not WARNING: the production worker runs at --loglevel=warning, so
    # both levels reach the log — but only one of them reads as "act on this".
    levels = {
        record.levelno
        for record in caplog.records
        if "Carbon Dioxide" in record.getMessage() or "°F" in record.getMessage()
    }
    assert levels == {logging.ERROR}, (
        "dropping a metric for a vocabulary change is not a warning — it is "
        "data loss that nothing else will report"
    )


def test_a_clean_payload_reports_nothing_dropped():
    """The other half: `dropped` must stay empty on a payload we understand,
    or `last_poll_error` cries wolf on every poll and stops being read."""
    rows = [
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": 21.5,
            "unit": "°C",
            "sensor_measurement_type": "Temperature",
        }
    ]
    dropped: set[str] = set()
    assert len(hobolink.parse_rows(rows, dropped=dropped)) == 1
    assert dropped == set()


def test_rows_without_a_logger_serial_or_value_are_skipped():
    rows = [
        {
            "timestamp": "2026-06-01 12:00:00",
            "value": 1.0,
            "unit": "°C",
            "sensor_measurement_type": "Temperature",
        },
        {
            "logger_sn": "X",
            "timestamp": "2026-06-01 12:00:00",
            "value": None,
            "unit": "°C",
            "sensor_measurement_type": "Temperature",
        },
        {
            "logger_sn": "X",
            "timestamp": "nonsense",
            "value": 1.0,
            "unit": "°C",
            "sensor_measurement_type": "Temperature",
        },
    ]
    assert hobolink.parse_rows(rows) == []


# ── Failure taxonomy ──────────────────────────────────────────────────────


def _respond(status: int, json_body=None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=json_body if json_body is not None else {})

    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    ("status_code", "expected", "retryable"),
    [
        (401, PollStatus.auth_failed, False),
        (403, PollStatus.auth_failed, False),
        (500, PollStatus.vendor_error, True),
        (503, PollStatus.vendor_error, True),
    ],
)
def test_http_errors_map_to_the_right_poll_status(
    monkeypatch, status_code, expected, retryable
):
    """401/403 is permanent on purpose: burning five retries on a rotated token
    only delays the moment somebody notices."""

    def fake_get(*args, **kwargs):
        request = httpx.Request("GET", "https://api.licor.cloud/v1/data")
        response = httpx.Response(status_code, request=request)
        raise httpx.HTTPStatusError("boom", request=request, response=response)

    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(hobolink.VendorError) as exc:
        hobolink.fetch_readings(
            CREDS, serial_numbers=["X"], start=datetime(2026, 6, 1, tzinfo=UTC)
        )

    assert exc.value.status is expected
    assert exc.value.is_retryable is retryable


def test_a_transport_error_is_retryable(monkeypatch):
    def fake_get(*args, **kwargs):
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(hobolink.VendorError) as exc:
        hobolink.fetch_readings(
            CREDS, serial_numbers=["X"], start=datetime(2026, 6, 1, tzinfo=UTC)
        )

    assert exc.value.status is PollStatus.transport_error
    assert exc.value.is_retryable is True


def test_an_empty_payload_is_success_not_failure(monkeypatch):
    """200 with no rows means the logger had nothing new — a normal outcome."""

    def fake_get(*args, **kwargs):
        request = httpx.Request("GET", "https://api.licor.cloud/v1/data")
        return httpx.Response(200, json={"data": []}, request=request)

    monkeypatch.setattr(httpx, "get", fake_get)

    result = hobolink.fetch_readings(
        CREDS, serial_numbers=["X"], start=datetime(2026, 6, 1, tzinfo=UTC)
    )
    assert result == []


def test_loggers_are_batched_into_one_comma_separated_request(monkeypatch):
    """The single biggest saving over the Odoo original, which made one request
    AND one OAuth token mint per logger per tick."""
    captured = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        captured["params"] = kwargs.get("params")
        request = httpx.Request("GET", url)
        return httpx.Response(200, json={"data": []}, request=request)

    monkeypatch.setattr(httpx, "get", fake_get)

    hobolink.fetch_readings(
        CREDS,
        serial_numbers=["111", "222", "333"],
        start=datetime(2026, 6, 1, tzinfo=UTC),
    )

    assert captured["url"] == "https://api.licor.cloud/v1/data"
    assert captured["params"]["loggers"] == "111,222,333"


def test_a_static_token_is_used_directly_without_an_oauth_round_trip(monkeypatch):
    """The live path. ``get_api_token`` in the legacy carries the comment
    "not in use for the new hobolink's version one"."""
    captured = {}

    def fake_get(url, **kwargs):
        captured["headers"] = kwargs.get("headers")
        return httpx.Response(200, json={"data": []}, request=httpx.Request("GET", url))

    def fail_post(*args, **kwargs):
        raise AssertionError("a static token must not trigger an OAuth request")

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(httpx, "post", fail_post)

    hobolink.fetch_readings(
        CREDS, serial_numbers=["X"], start=datetime(2026, 6, 1, tzinfo=UTC)
    )

    assert captured["headers"]["Authorization"] == "Bearer test-token"
