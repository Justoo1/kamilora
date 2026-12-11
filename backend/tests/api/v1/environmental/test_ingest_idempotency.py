"""The headline regression.

The live microservice polled a 5-minute window every 2 minutes. That overlap is
guaranteed, it collided with the unique constraint, and because the save was a
loop of ``session.add()`` inside one ``commit()`` with ``except: rollback()``,
every collision discarded **the entire batch — new rows included**. So after
its first overlapping tick it was not duplicating data, it was silently losing
it, and printing "Error saving data" to a console nobody read.

These tests exist so that cannot come back.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from api.v1.environmental.domain.enums import Metric, ReadingSource
from api.v1.environmental.models import Reading
from api.v1.environmental.services import ingest


def _count(db, device) -> int:
    return (
        db.query(Reading)
        .filter(Reading.company_id == device.company_id, Reading.device_id == device.id)
        .count()
    )


def test_reingesting_the_same_window_inserts_nothing_and_loses_nothing(
    db, seeded_company, make_device, make_vendor_readings
):
    """Re-polling an identical window is a no-op, not a data loss."""
    device = make_device(seeded_company.id)
    readings = make_vendor_readings(device.serial_number, count=6)
    by_serial = {device.serial_number: device.id}

    first = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial=by_serial,
        readings=readings,
    )
    db.commit()

    assert first.inserted == 6
    assert first.skipped == 0
    assert _count(db, device) == 6

    second = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial=by_serial,
        readings=readings,
    )
    db.commit()

    assert second.inserted == 0
    # Reported, not swallowed: this is how an operator tells "we already had
    # this" from "nothing happened".
    assert second.skipped == 6
    assert _count(db, device) == 6


def test_overlapping_window_keeps_the_new_rows(
    db, seeded_company, make_device, make_vendor_readings
):
    """The exact shape that broke the legacy: a window that partly overlaps.

    Four of these six already exist. The legacy would have rolled back all six
    and kept none of the two new ones.
    """
    device = make_device(seeded_company.id)
    by_serial = {device.serial_number: device.id}
    base = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial=by_serial,
        readings=make_vendor_readings(device.serial_number, count=4, start=base),
    )
    db.commit()
    assert _count(db, device) == 4

    # Re-reads from the 3rd sample and carries two genuinely new ones.
    overlapping = make_vendor_readings(
        device.serial_number, count=4, start=base + timedelta(minutes=10)
    )
    result = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial=by_serial,
        readings=overlapping,
    )
    db.commit()

    assert result.inserted == 2, "the new samples must survive the overlap"
    assert result.skipped == 2
    assert _count(db, device) == 6


def test_duplicates_within_one_payload_do_not_abort_the_insert(
    db, seeded_company, make_device, make_vendor_readings
):
    """A vendor repeating a sample inside one response must not break the batch.

    ``ON CONFLICT`` resolves clashes against committed rows, but Postgres
    rejects a single INSERT naming the same key twice — so the batch has to be
    deduped before it reaches the database.
    """
    device = make_device(seeded_company.id)
    readings = make_vendor_readings(device.serial_number, count=3)
    payload = readings + readings  # the vendor sent each sample twice

    deduped = ingest.dedupe_in_batch(payload)
    assert len(deduped) == 3

    result = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=deduped,
    )
    db.commit()

    assert result.inserted == 3
    assert _count(db, device) == 3


def test_same_instant_different_metrics_are_distinct_rows(
    db, seeded_company, make_device, make_vendor_readings
):
    """Temperature and humidity at one timestamp are two readings, not a clash."""
    device = make_device(seeded_company.id)
    at = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    readings = [
        *make_vendor_readings(
            device.serial_number, count=1, start=at, metric=Metric.temperature
        ),
        *make_vendor_readings(
            device.serial_number, count=1, start=at, metric=Metric.relative_humidity
        ),
        *make_vendor_readings(
            device.serial_number, count=1, start=at, metric=Metric.light_intensity
        ),
    ]

    result = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=ingest.dedupe_in_batch(readings),
    )
    db.commit()

    assert result.inserted == 3
    assert _count(db, device) == 3


def test_two_probes_of_one_metric_are_not_collapsed(
    db, seeded_company, make_device, make_vendor_readings
):
    """``sensor_sn`` is in the natural key for a reason.

    A logger carrying two temperature probes reports both at the same instant.
    The microservice's key was (logger_sn, timestamp, measurement_type) and
    would have silently kept only one of them.
    """
    device = make_device(seeded_company.id)
    at = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    readings = [
        *make_vendor_readings(
            device.serial_number, count=1, start=at, sensor_sn="PROBE-A", value=21.0
        ),
        *make_vendor_readings(
            device.serial_number, count=1, start=at, sensor_sn="PROBE-B", value=23.0
        ),
    ]

    result = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=ingest.dedupe_in_batch(readings),
    )
    db.commit()

    assert result.inserted == 2
    assert _count(db, device) == 2


def test_readings_for_an_unknown_serial_are_dropped(
    db, seeded_company, make_device, make_vendor_readings
):
    """A serial we did not ask about is not inserted against a guessed device."""
    device = make_device(seeded_company.id)
    readings = make_vendor_readings("NOT-OUR-LOGGER", count=4)

    result = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=readings,
    )
    db.commit()

    assert result.inserted == 0
    assert _count(db, device) == 0


def test_watermark_tracks_the_newest_reading(
    db, seeded_company, make_device, make_vendor_readings
):
    """The result reports the latest instant per serial, which is what the poll
    task advances ``watermark_at`` to."""
    device = make_device(seeded_company.id)
    base = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    readings = make_vendor_readings(device.serial_number, count=5, start=base)

    result = ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=readings,
    )
    db.commit()

    assert result.latest_by_serial[device.serial_number] == base + timedelta(minutes=20)


def test_backfill_source_is_recorded_distinctly(
    db, seeded_company, make_device, make_vendor_readings
):
    """A chart must be able to tell "we went back for this" from "this arrived
    as it happened"."""
    device = make_device(seeded_company.id)
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=make_vendor_readings(device.serial_number, count=2),
        source=ReadingSource.backfill,
    )
    db.commit()

    rows = db.query(Reading).filter(Reading.device_id == device.id).all()
    assert rows
    assert all(r.source is ReadingSource.backfill for r in rows)
