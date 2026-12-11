"""Debounce, hysteresis and the re-notify throttle.

The legacy posted one notification per breaching reading, with no debounce, no
hysteresis and no acknowledgement state. A six-hour excursion at 5-minute
sampling produced 72 messages — each one pointing at a record id that did not
exist, because it set ``res_id`` to ``self.id`` on model ``event.data`` while
running on ``hobolink.device``.

These tests pin the replacement: one excursion is one row, and the number of
times we tell somebody is bounded by the threshold's own configuration.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from api.v1.environmental.domain.enums import (
    AlarmKind,
    AlarmState,
    Metric,
    ThresholdScope,
)
from api.v1.environmental.models import AlarmEvent, Reading, Threshold
from api.v1.environmental.services import alarms as alarm_service
from api.v1.environmental.services import ingest

BASE = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def device(db, seeded_company, make_device):
    return make_device(seeded_company.id)


@pytest.fixture
def temp_threshold(db, seeded_company, device):
    """20–26 °C, 15-minute debounce, 0.5° hysteresis, re-notify after 4 hours.

    Scoped to ``device`` at creation, not patched on afterwards: the
    ``ck_env_threshold_scope_target`` constraint rejects a device-scoped row
    with no ``device_id``, which is the whole point of having it.
    """
    threshold = Threshold(
        company_id=seeded_company.id,
        name="Test temperature band",
        metric=Metric.temperature,
        scope=ThresholdScope.device,
        device_id=device.id,
        min_value=20.0,
        max_value=26.0,
        hysteresis=0.5,
        min_duration_minutes=15,
        renotify_after_minutes=240,
    )
    db.add(threshold)
    db.commit()
    db.refresh(threshold)
    yield threshold
    db.delete(threshold)
    db.commit()


def _feed(db, company_id, device, values, *, start=BASE, step=timedelta(minutes=5)):
    """Store a run of readings and hand them to the evaluator, as a poll would."""
    from api.v1.environmental.services.hobolink import VendorReading

    readings = [
        VendorReading(
            logger_sn=device.serial_number,
            sensor_sn="",
            metric=Metric.temperature,
            reading_at=start + step * i,
            value=v,
        )
        for i, v in enumerate(values)
    ]
    ingest.upsert_readings(
        db,
        company_id=company_id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=readings,
    )
    db.flush()

    stored = (
        db.query(Reading)
        .filter(Reading.device_id == device.id, Reading.reading_at >= start)
        .order_by(Reading.reading_at)
        .all()
    )
    last_at = stored[-1].reading_at if stored else start
    outcome = alarm_service.evaluate(db, device=device, readings=stored, now=last_at)
    db.commit()
    return outcome


def _alarms(db, device):
    return (
        db.query(AlarmEvent)
        .filter(AlarmEvent.device_id == device.id)
        .order_by(AlarmEvent.opened_at)
        .all()
    )


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_a_single_spike_does_not_open_an_alarm(
    dispatch, db, seeded_company, device, temp_threshold
):
    """One bad sample is somebody holding a door open, not an excursion."""
    # 27.5 for one sample, then straight back into the band.
    _feed(db, seeded_company.id, device, [21.0, 21.2, 27.5, 21.3, 21.1])

    assert _alarms(db, device) == []
    assert dispatch.call_count == 0


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_a_sustained_excursion_opens_exactly_one_alarm(
    dispatch, db, seeded_company, device, temp_threshold
):
    """Twenty minutes above the limit clears the 15-minute debounce — once."""
    # 21.0, then six samples (30 min) above 26.
    _feed(db, seeded_company.id, device, [21.0, 27.0, 27.2, 27.4, 27.1, 27.3, 27.0])

    alarms = _alarms(db, device)
    assert len(alarms) == 1, "one excursion is one row, not one row per reading"
    alarm = alarms[0]
    assert alarm.kind is AlarmKind.above_max
    assert alarm.state is AlarmState.open
    assert alarm.peak_value == pytest.approx(27.4)
    # The limits in force are snapshotted, so editing the threshold later
    # cannot retroactively change what this alarm meant.
    assert alarm.threshold_max == 26.0
    assert alarm.threshold_min == 20.0
    # One notification for the whole excursion so far.
    assert dispatch.call_count == 1


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_hysteresis_keeps_an_alarm_open_on_the_boundary(
    dispatch, db, seeded_company, device, temp_threshold
):
    """26.2 is back under the limit but not back inside the band.

    Without hysteresis a value oscillating on the limit opens and closes
    forever — the classic way an alarm system teaches people to ignore it.
    """
    _feed(db, seeded_company.id, device, [21.0, 27.0, 27.2, 27.4, 27.1])
    assert len(_alarms(db, device)) == 1

    # 25.8 is below the 26.0 limit but inside the 0.5° hysteresis margin
    # (needs <= 25.5 to clear).
    _feed(
        db,
        seeded_company.id,
        device,
        [25.8, 25.7],
        start=BASE + timedelta(minutes=25),
    )

    alarms = _alarms(db, device)
    assert len(alarms) == 1
    assert alarms[0].state is AlarmState.open, "25.8 has not cleared the margin"
    assert alarms[0].resolved_at is None


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_returning_well_inside_the_band_resolves_the_alarm(
    dispatch, db, seeded_company, device, temp_threshold
):
    _feed(db, seeded_company.id, device, [21.0, 27.0, 27.2, 27.4, 27.1])
    assert _alarms(db, device)[0].state is AlarmState.open

    _feed(
        db,
        seeded_company.id,
        device,
        [22.0],
        start=BASE + timedelta(minutes=25),
    )

    alarms = _alarms(db, device)
    assert len(alarms) == 1
    assert alarms[0].state is AlarmState.resolved
    assert alarms[0].resolved_at is not None
    # Open + resolve = two notifications for the whole event.
    assert dispatch.call_count == 2


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_six_hours_of_excursion_sends_three_notifications_not_seventy_two(
    dispatch, db, seeded_company, device, temp_threshold
):
    """The headline comparison against the legacy.

    72 breaching readings at 5-minute sampling. The legacy sent one message
    each. Here: open, one re-notify at the 4-hour mark, resolve.
    """
    # Six hours above the limit, fed in 30-minute slices the way successive
    # polls would deliver them.
    cursor = BASE
    _feed(db, seeded_company.id, device, [21.0], start=cursor)
    cursor += timedelta(minutes=5)

    for _ in range(12):  # 12 x 30 min = 6 hours
        _feed(db, seeded_company.id, device, [27.0] * 6, start=cursor)
        cursor += timedelta(minutes=30)

    # Then back inside the band.
    _feed(db, seeded_company.id, device, [22.0], start=cursor)

    alarms = _alarms(db, device)
    assert len(alarms) == 1, "six hours is one excursion"
    assert alarms[0].state is AlarmState.resolved
    assert alarms[0].reading_count > 60

    # open + re-notify(s) + resolve. Bounded by renotify_after_minutes=240,
    # so at most two re-notifies in six hours.
    assert 2 <= dispatch.call_count <= 4, (
        f"expected ~3 notifications for a 6-hour excursion, got {dispatch.call_count}"
    )


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_acknowledging_stops_the_renotifications(
    dispatch, db, seeded_company, device, temp_threshold
):
    """Acknowledging says "we know" — it silences the reminders without
    pretending the room is fixed."""
    _feed(db, seeded_company.id, device, [21.0, 27.0, 27.2, 27.4, 27.1])
    alarm = _alarms(db, device)[0]

    alarm_service.acknowledge(
        db, alarm.id, company_id=seeded_company.id, actor_id=None, note="Vet notified"
    )
    db.refresh(alarm)
    assert alarm.state is AlarmState.acknowledged

    calls_before = dispatch.call_count

    # Another five hours of excursion — well past renotify_after_minutes.
    _feed(
        db,
        seeded_company.id,
        device,
        [27.0] * 12,
        start=BASE + timedelta(hours=5),
    )

    assert dispatch.call_count == calls_before, (
        "an acknowledged alarm must not keep paging"
    )


@patch("api.v1.environmental.services.notify.dispatch", return_value=2)
def test_a_metric_with_no_threshold_is_simply_not_monitored(
    dispatch, db, seeded_company, device, temp_threshold
):
    """No threshold means no alarm — a legitimate state, not an error.

    The legacy's equivalent searched for its range row and used the result as a
    singleton: zero rows compared the reading against ``False`` (i.e. 0 °C), so
    an unconfigured facility never alarmed and looked perfectly healthy.
    """
    from api.v1.environmental.services.hobolink import VendorReading

    readings = [
        VendorReading(
            logger_sn=device.serial_number,
            sensor_sn="",
            metric=Metric.light_intensity,
            reading_at=BASE + timedelta(minutes=5 * i),
            value=99_999.0,
        )
        for i in range(10)
    ]
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=readings,
    )
    db.flush()
    stored = db.query(Reading).filter(Reading.device_id == device.id).all()
    alarm_service.evaluate(db, device=device, readings=stored)
    db.commit()

    assert _alarms(db, device) == []
    assert dispatch.call_count == 0


def test_threshold_resolution_prefers_device_over_room_over_company(
    db, seeded_company, make_device
):
    device = make_device(seeded_company.id)

    company_level = Threshold(
        company_id=seeded_company.id,
        name="Company default",
        metric=Metric.temperature,
        scope=ThresholdScope.company,
        min_value=18.0,
        max_value=28.0,
    )
    db.add(company_level)
    db.commit()

    resolved = alarm_service.resolve_threshold(
        db,
        company_id=seeded_company.id,
        metric=Metric.temperature,
        device_id=device.id,
        room_id=None,
    )
    assert resolved is not None
    assert resolved.id == company_level.id

    device_level = Threshold(
        company_id=seeded_company.id,
        name="This logger only",
        metric=Metric.temperature,
        scope=ThresholdScope.device,
        device_id=device.id,
        min_value=20.0,
        max_value=26.0,
    )
    db.add(device_level)
    db.commit()

    resolved = alarm_service.resolve_threshold(
        db,
        company_id=seeded_company.id,
        metric=Metric.temperature,
        device_id=device.id,
        room_id=None,
    )
    assert resolved.id == device_level.id, "the most specific threshold wins"

    db.delete(device_level)
    db.delete(company_level)
    db.commit()
