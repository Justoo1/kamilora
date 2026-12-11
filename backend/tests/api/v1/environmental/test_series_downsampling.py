"""Server-side downsampling.

The legacy chart endpoint returned every row as parallel ``data``/``labels``
arrays. One month at 5-minute sampling is ~8,640 points per sensor — ~1 MB of
JSON painted onto a canvas ~1,100 px wide, where everything past ~2,000 points
lands on top of itself. The microservice inherited that and bolted a hardcoded
``size=3000`` onto the report path, which truncated silently instead.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from api.v1.environmental.domain.buckets import choose_bucket
from api.v1.environmental.domain.enums import Metric
from api.v1.environmental.services import ingest
from api.v1.environmental.services import readings as reading_service
from api.v1.environmental.services.hobolink import VendorReading

BASE = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)


def _seed(db, company_id, device, *, count, step=timedelta(minutes=5), values=None):
    rows = [
        VendorReading(
            logger_sn=device.serial_number,
            sensor_sn="",
            metric=Metric.temperature,
            reading_at=BASE + step * i,
            value=values[i] if values else 21.0,
        )
        for i in range(count)
    ]
    ingest.upsert_readings(
        db,
        company_id=company_id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=rows,
    )
    db.commit()


def test_a_months_data_comes_back_as_hundreds_of_points_not_thousands(
    db, seeded_company, make_device
):
    device = make_device(seeded_company.id)
    # Three days at 5-minute sampling = 864 samples. Already past what a chart
    # can draw, and a 30th of a month.
    _seed(db, seeded_company.id, device, count=864)

    result = reading_service.series(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(days=3),
        max_points=500,
    )

    points = result["series"][0]["points"]
    assert len(points) <= 500
    assert result["bucket_seconds"] > 300, "a 3-day window must not stay at raw cadence"
    assert result["truncated"] is False


def test_min_and_max_preserve_a_spike_that_the_average_would_hide(
    db, seeded_company, make_device
):
    """The reason buckets carry min/max and not just avg.

    A single 40 °C sample inside a six-hour bucket of 21 °C readings moves the
    average by about a tenth of a degree. If the chart only had ``avg``, the
    one reading it exists to show would be invisible.
    """
    device = make_device(seeded_company.id)
    values = [21.0] * 288
    values[100] = 40.0  # one excursion sample
    _seed(db, seeded_company.id, device, count=288, values=values)

    result = reading_service.series(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(days=1),
        max_points=4,  # forces very wide buckets
    )

    points = result["series"][0]["points"]
    assert max(p["max"] for p in points) == pytest.approx(40.0), (
        "the spike must survive downsampling"
    )
    # And the average genuinely would have hidden it.
    assert all(p["avg"] < 22.0 for p in points)


def test_a_narrow_window_keeps_the_raw_cadence(db, seeded_company, make_device):
    """An hour of data is 12 points — no need to bucket anything."""
    device = make_device(seeded_company.id)
    _seed(db, seeded_company.id, device, count=12)

    result = reading_service.series(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        max_points=500,
    )

    assert result["bucket_seconds"] == 60
    assert len(result["series"][0]["points"]) == 12


def test_each_metric_comes_back_as_its_own_series_with_its_own_unit(
    db, seeded_company, make_device
):
    """°C, %RH and lux share no axis, so they are never merged into one series."""
    device = make_device(seeded_company.id)
    rows = []
    for i in range(12):
        at = BASE + timedelta(minutes=5 * i)
        rows.extend(
            [
                VendorReading(device.serial_number, "", Metric.temperature, at, 21.0),
                VendorReading(
                    device.serial_number, "", Metric.relative_humidity, at, 45.0
                ),
                VendorReading(
                    device.serial_number, "", Metric.light_intensity, at, 300.0
                ),
            ]
        )
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=rows,
    )
    db.commit()

    result = reading_service.series(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
    )

    units = {s["metric"]: s["unit"] for s in result["series"]}
    assert units[Metric.temperature] == "°C"
    assert units[Metric.relative_humidity] == "%"
    assert units[Metric.light_intensity] == "lux"


def test_bucket_ladder_only_picks_round_intervals():
    """A 7-minute bucket is arithmetically fine and reads as a bug on an axis."""
    allowed = {60, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400, 604800}
    for days in (0.01, 0.5, 1, 3, 7, 30, 90, 365):
        bucket = choose_bucket(BASE, BASE + timedelta(days=days), 500)
        assert int(bucket.total_seconds()) in allowed


def test_an_oversized_export_is_refused_with_a_count_not_truncated(
    db, seeded_company, make_device, monkeypatch
):
    """An explicit 422 beats a silently short PDF.

    The reader of a truncated GLP report has no way to know it is incomplete —
    which is exactly what the legacy's ``page=1&size=3000`` produced for any
    range over about two days.
    """
    from fastapi import HTTPException

    device = make_device(seeded_company.id)
    _seed(db, seeded_company.id, device, count=100)

    monkeypatch.setattr(reading_service, "MAX_REPORT_ROWS", 10)

    with pytest.raises(HTTPException) as exc:
        reading_service.assert_exportable(
            db,
            company_id=seeded_company.id,
            device_id=device.id,
            date_from=BASE,
            date_to=BASE + timedelta(days=1),
        )

    assert exc.value.status_code == 422
    detail = exc.value.detail
    assert detail["rows"] == 100
    assert detail["limit"] == 10
    # The message must tell the operator what to do next, not just refuse.
    assert "hours" in detail["message"] or "days" in detail["message"]
