"""Excursion detection.

Three mechanisms the legacy had none of, each answering a specific way its
alarms failed:

debounce (``min_duration_minutes``)
    A breach must persist before it becomes an alarm. One bad sample from
    somebody holding a door open is not an excursion.

hysteresis
    A reading must come back *inside* the band by a margin before the alarm
    closes. Without it, a value sitting on the limit opens and closes forever —
    the classic way an alarm system teaches people to ignore it.

re-notify throttle (``renotify_after_minutes``)
    While an alarm is open and unacknowledged we repeat ourselves at most this
    often. The legacy posted a message **per breaching reading**: a six-hour
    excursion at 5-minute sampling was 72 notifications, each one linking to a
    record id that did not exist (it set ``res_id`` to ``self.id`` on model
    ``event.data`` while running on ``hobolink.device``).

The same six hours here is three emails — open, one re-notify at +4h, resolve —
or one, if anybody acknowledges it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from api.v1.facility.models import Room
from core.db import safe_commit
from core.loggers import logger
from core.search import ilike_any
from core.sorting import apply_sort

from .. import tracking  # noqa: F401  registers the readable History listeners
from ..domain.enums import (
    ALARM_KIND_LABELS,
    ALARM_SEVERITY_LABELS,
    CANONICAL_UNITS,
    METRIC_LABELS,
    POLL_STATUS_LABELS,
    AlarmKind,
    AlarmState,
    Metric,
    ThresholdScope,
)
from ..domain.notification_policy import Channel, Transition, channel_for, is_critical
from ..models import AlarmEvent, Device, Reading, Threshold
from . import devices as device_service
from . import notify

#: Pushed over SSE; the frontend listens for this to refresh its alarm badge.
ALARM_EVENT_TYPE = "environmental_alarm"


def resolve_threshold(
    db: Session,
    *,
    company_id: UUID,
    metric: Metric,
    device_id: UUID,
    room_id: UUID | None,
) -> Threshold | None:
    """Most specific active threshold: device > room > company.

    ``None`` means this metric is not monitored for this device, which is a
    legitimate state. The legacy's equivalent did ``search(...)`` and used the
    recordset as a singleton — two rows raised, and zero rows compared the
    reading against ``False``, i.e. 0 °C, so an unconfigured facility never
    alarmed and looked perfectly healthy.
    """
    base = db.query(Threshold).filter(
        Threshold.company_id == company_id,
        Threshold.metric == metric,
        Threshold.is_active.is_(True),
    )

    found = base.filter(
        Threshold.scope == ThresholdScope.device,
        Threshold.device_id == device_id,
    ).first()
    if found is not None:
        return found

    if room_id is not None:
        found = base.filter(
            Threshold.scope == ThresholdScope.room,
            Threshold.room_id == room_id,
        ).first()
        if found is not None:
            return found

    return base.filter(Threshold.scope == ThresholdScope.company).first()


def _breach_kind(threshold: Threshold, value: float) -> AlarmKind | None:
    if threshold.min_value is not None and value < threshold.min_value:
        return AlarmKind.below_min
    if threshold.max_value is not None and value > threshold.max_value:
        return AlarmKind.above_max
    return None


def _is_inside_with_hysteresis(threshold: Threshold, value: float) -> bool:
    """Back inside the band by at least ``hysteresis`` on whichever side applies.

    Both bounds are optional, so each clause is vacuously true when its bound
    is unset — a threshold with only a maximum is cleared by any low reading.
    """
    margin = threshold.hysteresis or 0.0
    above_floor = threshold.min_value is None or value >= threshold.min_value + margin
    below_ceiling = threshold.max_value is None or value <= threshold.max_value - margin
    return above_floor and below_ceiling


def _open_alarm(
    db: Session, *, company_id: UUID, device_id: UUID, metric: Metric
) -> AlarmEvent | None:
    """The live *threshold* alarm for this device+metric, if any.

    Not filtered by ``kind``, because a room that swings from below-min to
    above-max is one continuing problem and treating it as two would double
    every notification during exactly the instability worth one phone call. But
    ``device_offline`` is excluded explicitly: it is stored against
    ``Metric.temperature`` as a placeholder (its table column is NOT NULL and
    an unreachable logger has no measurement), so without this filter a
    returning device's first temperature breach would find the offline alarm
    and mutate it into a threshold alarm.
    """
    return (
        db.query(AlarmEvent)
        .filter(
            AlarmEvent.company_id == company_id,
            AlarmEvent.device_id == device_id,
            AlarmEvent.metric == metric,
            AlarmEvent.kind != AlarmKind.device_offline,
            AlarmEvent.state != AlarmState.resolved,
        )
        .first()
    )


def _breach_run(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    metric: Metric,
    threshold: Threshold,
    before: datetime,
    kind: AlarmKind,
    lookback: timedelta,
) -> tuple[datetime, float]:
    """When the current unbroken run of breaching readings began, and its worst
    value.

    Walks backwards from ``before`` over stored readings until it finds one
    inside the band. Bounded by ``lookback`` so a device out of range for a
    month does not scan a month of rows on every poll.

    The peak comes from here, not from the opening reading, because the run
    starts at ``first_breach_at`` — which is *before* the debounce is
    satisfied. Seeding the peak from the opening sample alone would let the
    alarm claim an excursion began at 12:05 while reporting a worst value that
    ignored everything between 12:05 and 12:20. On a GLP record that is a
    number that is simply wrong.
    """
    window_start = before - lookback
    rows = (
        db.query(Reading.reading_at, Reading.value)
        .filter(
            Reading.company_id == company_id,
            Reading.device_id == device_id,
            Reading.metric == metric,
            Reading.reading_at >= window_start,
            Reading.reading_at <= before,
        )
        .order_by(Reading.reading_at.desc())
        .all()
    )

    run_start = before
    peak: float | None = None
    for reading_at, value in rows:
        value = float(value)
        if _breach_kind(threshold, value) is None:
            break
        run_start = reading_at
        peak = value if peak is None else _worse(kind, peak, value)
    return run_start, peak if peak is not None else 0.0


def evaluate(
    db: Session,
    *,
    device: Device,
    readings: list[Reading] | None = None,
    now: datetime | None = None,
) -> dict:
    """Evaluate ``device``'s recent readings and open/close alarms.

    Called from the poll task inside the same transaction as the insert, so an
    alarm and the reading that caused it commit together or not at all. Caller
    commits.
    """
    now = now or datetime.now(UTC)
    company_id = device.company_id
    opened = 0
    resolved = 0
    renotified = 0

    if readings is None:
        readings = []

    # Evaluate per metric, oldest first: a run's start matters, and processing
    # a 2pm sample before the 1pm one that opened the excursion would read the
    # debounce window backwards.
    by_metric: dict[Metric, list[Reading]] = {}
    for reading in readings:
        by_metric.setdefault(reading.metric, []).append(reading)

    for metric, metric_readings in by_metric.items():
        metric_readings.sort(key=lambda r: r.reading_at)

        for reading in metric_readings:
            room_id = device_service.room_at(
                db,
                company_id=company_id,
                device_id=device.id,
                moment=reading.reading_at,
            )
            threshold = resolve_threshold(
                db,
                company_id=company_id,
                metric=metric,
                device_id=device.id,
                room_id=room_id,
            )
            if threshold is None:
                continue

            value = float(reading.value)
            kind = _breach_kind(threshold, value)
            alarm = _open_alarm(
                db, company_id=company_id, device_id=device.id, metric=metric
            )

            if kind is not None and alarm is None:
                run_start, run_peak = _breach_run(
                    db,
                    company_id=company_id,
                    device_id=device.id,
                    metric=metric,
                    threshold=threshold,
                    before=reading.reading_at,
                    kind=kind,
                    lookback=timedelta(
                        minutes=max(threshold.min_duration_minutes * 4, 60)
                    ),
                )
                if reading.reading_at - run_start < timedelta(
                    minutes=threshold.min_duration_minutes
                ):
                    # Debounce not satisfied. Not an excursion yet.
                    continue

                alarm = AlarmEvent(
                    company_id=company_id,
                    device_id=device.id,
                    room_id=room_id,
                    threshold_id=threshold.id,
                    metric=metric,
                    kind=kind,
                    severity=threshold.severity,
                    state=AlarmState.open,
                    first_breach_at=run_start,
                    opened_at=reading.reading_at,
                    # Snapshot the limits. Without this, editing the threshold
                    # retroactively changes what every past alarm meant — which
                    # is precisely what a GLP record must not do.
                    threshold_min=threshold.min_value,
                    threshold_max=threshold.max_value,
                    # trigger_value is the reading that tipped it over the
                    # debounce; peak_value covers the whole run back to
                    # first_breach_at, which is the window the alarm claims.
                    trigger_value=value,
                    peak_value=_worse(kind, run_peak, value),
                    reading_count=1,
                )
                db.add(alarm)
                db.flush()
                alarm.notification_count = _notify_opened(
                    db, device=device, alarm=alarm, threshold=threshold
                )
                alarm.last_notified_at = now
                opened += 1

            elif kind is not None and alarm is not None:
                alarm.reading_count += 1
                if kind is not alarm.kind:
                    # The excursion flipped direction — a freezer that overshot
                    # its recovery, say. Still one problem, but the old
                    # peak_value is now tracking the wrong end of the band, so
                    # it restarts from here rather than reporting a "worst"
                    # value on the side the room has since left.
                    alarm.kind = kind
                    alarm.peak_value = value
                else:
                    alarm.peak_value = _worse(kind, alarm.peak_value, value)
                if alarm.state is AlarmState.open and _should_renotify(
                    alarm, threshold, now
                ):
                    alarm.notification_count += _notify_continuing(
                        db, device=device, alarm=alarm
                    )
                    alarm.last_notified_at = now
                    renotified += 1

            elif kind is None and alarm is not None:
                if _is_inside_with_hysteresis(threshold, value):
                    alarm.state = AlarmState.resolved
                    alarm.resolved_at = reading.reading_at
                    alarm.notification_count += _notify_resolved(
                        db, device=device, alarm=alarm, value=value
                    )
                    resolved += 1

    return {"opened": opened, "resolved": resolved, "renotified": renotified}


def _worse(kind: AlarmKind, current: float, candidate: float) -> float:
    """Keep the more extreme of two values, in the direction of the breach."""
    if kind is AlarmKind.below_min:
        return min(current, candidate)
    return max(current, candidate)


def _should_renotify(alarm: AlarmEvent, threshold: Threshold, now: datetime) -> bool:
    if alarm.last_notified_at is None:
        return True
    elapsed = now - alarm.last_notified_at
    return elapsed >= timedelta(minutes=threshold.renotify_after_minutes)


def _device_label(device: Device) -> str:
    return device.label or device.serial_number


def _when(db: Session, company_id, moment: datetime) -> str:
    """Company time with the zone named, as the header clock shows it — the
    emails used to print a bare UTC ISO string (CB-04)."""
    return device_service.format_moment(db, company_id, moment)


def _notify_opened(
    db: Session, *, device: Device, alarm: AlarmEvent, threshold: Threshold
) -> int:
    unit = CANONICAL_UNITS[alarm.metric]
    direction = (
        "below the minimum"
        if alarm.kind is AlarmKind.below_min
        else "above the maximum"
    )
    limit = (
        alarm.threshold_min
        if alarm.kind is AlarmKind.below_min
        else alarm.threshold_max
    )
    label = _device_label(device)
    metric_name = METRIC_LABELS[alarm.metric]

    subject = (
        f"[{ALARM_SEVERITY_LABELS[alarm.severity].upper()}] {metric_name} "
        f"excursion — {label}"
    )
    body = (
        f"<p><strong>{metric_name}</strong> on <strong>{label}</strong> "
        f"has been {direction} for at least {threshold.min_duration_minutes} minutes.</p>"
        f"<ul>"
        f"<li>Reading: <strong>{alarm.trigger_value:.2f} {unit}</strong></li>"
        f"<li>Limit: {limit:.2f} {unit}</li>"
        f"<li>Breach began: {_when(db, alarm.company_id, alarm.first_breach_at)}</li>"
        f"</ul>"
        f"<p>Acknowledging this alarm stops the reminders; it stays open until "
        f"the reading returns inside the band.</p>"
    )
    return notify.dispatch(
        db,
        company_id=alarm.company_id,
        subject=subject,
        html_body=body,
        event_type=ALARM_EVENT_TYPE,
        event_payload={
            "alarm_id": str(alarm.id),
            "device_id": str(device.id),
            "metric": alarm.metric.value,
            "kind": alarm.kind.value,
            "severity": alarm.severity.value,
            "state": "opened",
            "value": alarm.trigger_value,
        },
        channel=channel_for(
            kind=alarm.kind, severity=alarm.severity, transition=Transition.opened
        ),
        digest_headline=(
            f"{metric_name} excursion ({ALARM_KIND_LABELS[alarm.kind].lower()})"
        ),
        digest_detail=f"{label}: {alarm.trigger_value:.2f} {unit}",
        critical=is_critical(alarm.kind, alarm.severity),
    )


def _notify_continuing(db: Session, *, device: Device, alarm: AlarmEvent) -> int:
    unit = CANONICAL_UNITS[alarm.metric]
    label = _device_label(device)
    metric_name = METRIC_LABELS[alarm.metric]
    elapsed = datetime.now(UTC) - alarm.opened_at
    hours = elapsed.total_seconds() / 3600

    subject = f"[STILL OPEN] {metric_name} excursion — {label}"
    body = (
        f"<p>The {metric_name.lower()} excursion on <strong>{label}</strong> has been open "
        f"for {hours:.1f} hours and has not been acknowledged.</p>"
        f"<ul>"
        f"<li>Worst reading so far: <strong>{alarm.peak_value:.2f} {unit}</strong></li>"
        f"<li>Readings in breach: {alarm.reading_count}</li>"
        f"<li>Opened: {_when(db, alarm.company_id, alarm.opened_at)}</li>"
        f"</ul>"
    )
    return notify.dispatch(
        db,
        company_id=alarm.company_id,
        subject=subject,
        html_body=body,
        event_type=ALARM_EVENT_TYPE,
        event_payload={
            "alarm_id": str(alarm.id),
            "device_id": str(device.id),
            "metric": alarm.metric.value,
            "state": "continuing",
            "value": alarm.peak_value,
        },
        channel=channel_for(
            kind=alarm.kind, severity=alarm.severity, transition=Transition.continuing
        ),
        digest_headline=f"{metric_name} excursion still open",
        digest_detail=f"{label}: worst {alarm.peak_value:.2f} {unit}, {hours:.1f}h",
        critical=is_critical(alarm.kind, alarm.severity),
    )


def _notify_resolved(
    db: Session, *, device: Device, alarm: AlarmEvent, value: float
) -> int:
    unit = CANONICAL_UNITS[alarm.metric]
    label = _device_label(device)
    metric_name = METRIC_LABELS[alarm.metric]
    duration = (alarm.resolved_at - alarm.opened_at).total_seconds() / 3600

    subject = f"[RESOLVED] {metric_name} excursion — {label}"
    body = (
        f"<p>The {metric_name.lower()} excursion on <strong>{label}</strong> has cleared "
        f"after {duration:.1f} hours.</p>"
        f"<ul>"
        f"<li>Current reading: <strong>{value:.2f} {unit}</strong></li>"
        f"<li>Worst reading: {alarm.peak_value:.2f} {unit}</li>"
        f"<li>Readings in breach: {alarm.reading_count}</li>"
        f"</ul>"
    )
    return notify.dispatch(
        db,
        company_id=alarm.company_id,
        subject=subject,
        html_body=body,
        event_type=ALARM_EVENT_TYPE,
        event_payload={
            "alarm_id": str(alarm.id),
            "device_id": str(device.id),
            "metric": alarm.metric.value,
            "state": "resolved",
            "value": value,
        },
        channel=channel_for(
            kind=alarm.kind, severity=alarm.severity, transition=Transition.resolved
        ),
        digest_headline=f"{metric_name} excursion cleared",
        digest_detail=f"{label}: back to {value:.2f} {unit} after {duration:.1f}h",
        critical=False,
    )


# ── Offline detection ─────────────────────────────────────────────────────


def evaluate_offline(
    db: Session, *, device: Device, now: datetime | None = None
) -> str | None:
    """Open or close a ``device_offline`` alarm for one device.

    Entirely new. The legacy had no staleness concept at all, so a logger that
    had been unplugged for a week and a room that was perfectly stable produced
    identical output: a flat line and no alarms.
    """
    now = now or datetime.now(UTC)
    alarm = (
        db.query(AlarmEvent)
        .filter(
            AlarmEvent.company_id == device.company_id,
            AlarmEvent.device_id == device.id,
            AlarmEvent.kind == AlarmKind.device_offline,
            AlarmEvent.state != AlarmState.resolved,
        )
        .first()
    )

    silent_for = now - device.watermark_at if device.watermark_at is not None else None
    threshold_delta = timedelta(minutes=device.offline_after_minutes)
    # A device that has never reported is not "offline" — it is unconfigured,
    # and alarming on it would mean every newly-created device pages somebody.
    is_offline = silent_for is not None and silent_for > threshold_delta

    if is_offline and alarm is None:
        label = _device_label(device)
        hours = silent_for.total_seconds() / 3600
        alarm = AlarmEvent(
            company_id=device.company_id,
            device_id=device.id,
            room_id=device_service.room_at(
                db, company_id=device.company_id, device_id=device.id, moment=now
            ),
            threshold_id=None,
            # The metric column is NOT NULL and an offline device has no
            # measurement; temperature is the stand-in because it is the metric
            # every logger in this fleet carries and the one the uq_env_alarm_open
            # index needs a stable value for.
            metric=Metric.temperature,
            kind=AlarmKind.device_offline,
            severity=device_offline_severity(),
            state=AlarmState.open,
            first_breach_at=device.watermark_at,
            opened_at=now,
            trigger_value=0.0,
            peak_value=0.0,
            reading_count=1,
        )
        db.add(alarm)
        db.flush()
        alarm.notification_count = notify.dispatch(
            db,
            company_id=device.company_id,
            subject=f"[CRITICAL] Logger offline — {label}",
            html_body=(
                f"<p><strong>{label}</strong> has not reported for "
                f"{hours:.1f} hours (the limit is "
                f"{device.offline_after_minutes} minutes).</p>"
                f"<p>Last reading: "
                f"{_when(db, device.company_id, device.watermark_at)}</p>"
                f"<p>Last poll outcome: "
                f"{POLL_STATUS_LABELS[device.last_poll_status] if device.last_poll_status else 'Never polled'}"
                f"{f' — {device.last_poll_error}' if device.last_poll_error else ''}</p>"
                f"<p>While a logger is offline, nothing is monitoring that room.</p>"
            ),
            event_type=ALARM_EVENT_TYPE,
            event_payload={
                "alarm_id": str(alarm.id),
                "device_id": str(device.id),
                "kind": AlarmKind.device_offline.value,
                "state": "opened",
            },
            # Always the digest, never its own email. This is the transition
            # most prone to fleet-wide fan-out — one credential expiring takes
            # every logger offline at once — and "11 loggers offline" in one
            # message is both quieter and a better diagnosis than 11 separate
            # ones. `is_critical` deliberately excludes device_offline from the
            # reserve for the same reason.
            channel=channel_for(
                kind=AlarmKind.device_offline,
                severity=alarm.severity,
                transition=Transition.opened,
            ),
            digest_headline="Logger offline",
            digest_detail=f"{label} (silent {hours:.1f}h)",
            critical=is_critical(AlarmKind.device_offline, alarm.severity),
        )
        alarm.last_notified_at = now
        return "opened"

    if not is_offline and alarm is not None:
        alarm.state = AlarmState.resolved
        alarm.resolved_at = now
        alarm.notification_count += notify.dispatch(
            db,
            company_id=device.company_id,
            subject=f"[RESOLVED] Logger back online — {_device_label(device)}",
            html_body=(
                f"<p><strong>{_device_label(device)}</strong> is reporting again.</p>"
            ),
            event_type=ALARM_EVENT_TYPE,
            event_payload={
                "alarm_id": str(alarm.id),
                "device_id": str(device.id),
                "kind": AlarmKind.device_offline.value,
                "state": "resolved",
            },
            # In-app only. "Logger back online" needs no action from anyone,
            # and 82 of these in one morning are what exhausted the platform's
            # entire daily email quota on 2026-10-09. The SSE push still fires
            # and the alarm row still closes; only the inbox is spared.
            channel=Channel.in_app_only,
        )
        return "resolved"

    return None


def device_offline_severity():
    """A silent logger is always critical.

    Unlike a temperature excursion, there is no reading to judge: the room may
    be fine or it may be at 40 °C, and nothing can tell the difference. That
    uncertainty is the emergency.
    """
    from ..domain.enums import AlarmSeverity

    return AlarmSeverity.critical


# ── Operator actions ──────────────────────────────────────────────────────


def get_alarm(db: Session, alarm_id: UUID, *, company_id: UUID) -> AlarmEvent:
    alarm = (
        db.query(AlarmEvent)
        .filter(AlarmEvent.id == alarm_id, AlarmEvent.company_id == company_id)
        .first()
    )
    if alarm is None:
        raise HTTPException(status_code=404, detail="Alarm not found.")
    return alarm


def acknowledge(
    db: Session,
    alarm_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    note: str | None = None,
) -> AlarmEvent:
    """Acknowledge an open alarm: stops the reminders, does not close it.

    Deliberately distinct from resolving. An excursion is over when the reading
    comes back inside the band, which is a fact about the room — not something
    a person gets to assert. Acknowledging says "we know", which is the only
    part a person can honestly claim.
    """
    alarm = get_alarm(db, alarm_id, company_id=company_id)
    if alarm.state is AlarmState.resolved:
        raise HTTPException(status_code=409, detail="That alarm has already resolved.")
    if alarm.state is AlarmState.acknowledged:
        raise HTTPException(
            status_code=409, detail="That alarm is already acknowledged."
        )

    alarm.state = AlarmState.acknowledged
    alarm.acknowledged_at = datetime.now(UTC)
    alarm.acknowledged_by_id = actor_id
    alarm.acknowledgement_note = note
    safe_commit(db)
    db.refresh(alarm)
    return alarm


def resolve_manually(
    db: Session,
    alarm_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    note: str | None = None,
) -> AlarmEvent:
    """Close an alarm by hand.

    Only legitimate for ``device_offline``, which has no reading that could
    close it — a logger that has been returned to the vendor will never report
    again, and its alarm would otherwise stay open forever. A threshold alarm
    closes when the room does, so forcing one shut would be falsifying the
    record.
    """
    alarm = get_alarm(db, alarm_id, company_id=company_id)
    if alarm.state is AlarmState.resolved:
        raise HTTPException(status_code=409, detail="That alarm has already resolved.")
    if alarm.kind is not AlarmKind.device_offline:
        raise HTTPException(
            status_code=422,
            detail=(
                "Only offline alarms can be closed by hand. A threshold alarm "
                "resolves when the reading returns inside its band."
            ),
        )

    alarm.state = AlarmState.resolved
    alarm.resolved_at = datetime.now(UTC)
    alarm.acknowledged_by_id = alarm.acknowledged_by_id or actor_id
    if note:
        alarm.acknowledgement_note = note
    safe_commit(db)
    db.refresh(alarm)
    return alarm


def _room_name_of_alarm():
    return (
        select(func.lower(Room.name))
        .where(Room.id == AlarmEvent.room_id)
        .correlate(AlarmEvent)
        .scalar_subquery()
    )


#: Click-a-heading sort keys for the alarm log. Severity and state sort by
#: their declared order (info < warning < critical; open < acknowledged <
#: resolved), which is the useful one.
ALARM_SORT_COLUMNS = {
    "opened_at": AlarmEvent.opened_at,
    "first_breach_at": AlarmEvent.first_breach_at,
    "resolved_at": AlarmEvent.resolved_at,
    "room": _room_name_of_alarm(),
    "metric": cast(AlarmEvent.metric, String),
    "kind": cast(AlarmEvent.kind, String),
    "severity": AlarmEvent.severity,
    "state": AlarmEvent.state,
    "peak_value": AlarmEvent.peak_value,
    "notification_count": AlarmEvent.notification_count,
}


def list_alarms_query(
    db: Session,
    *,
    company_id: UUID,
    state: AlarmState | None = None,
    device_id: UUID | None = None,
    metric: Metric | None = None,
    severity=None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    open_only: bool = False,
    search: str | None = None,
    sort: str | None = None,
):
    query = db.query(AlarmEvent).filter(AlarmEvent.company_id == company_id)
    room_cond = ilike_any(search, Room.name)
    device_cond = ilike_any(search, Device.serial_number, Device.label)
    if room_cond is not None and device_cond is not None:
        # By the room or logger the alarm names — what the list shows.
        rooms = select(Room.id).where(Room.company_id == company_id, room_cond)
        devices = select(Device.id).where(Device.company_id == company_id, device_cond)
        query = query.filter(
            or_(AlarmEvent.room_id.in_(rooms), AlarmEvent.device_id.in_(devices))
        )
    if open_only:
        query = query.filter(AlarmEvent.state != AlarmState.resolved)
    if state is not None:
        query = query.filter(AlarmEvent.state == state)
    if device_id is not None:
        query = query.filter(AlarmEvent.device_id == device_id)
    if metric is not None:
        query = query.filter(AlarmEvent.metric == metric)
    if severity is not None:
        query = query.filter(AlarmEvent.severity == severity)
    if date_from is not None:
        query = query.filter(AlarmEvent.opened_at >= date_from)
    if date_to is not None:
        query = query.filter(AlarmEvent.opened_at < date_to)
    return apply_sort(
        query,
        sort,
        ALARM_SORT_COLUMNS,
        default=AlarmEvent.opened_at.desc(),
        tiebreak=AlarmEvent.id,
    )


def sweep_renotifications(db: Session, *, now: datetime | None = None) -> dict:
    """Safety net for the re-notify throttle, across every tenant.

    The poll task does this inline when new readings arrive. This exists for
    the case where they stop arriving mid-excursion: a logger that goes silent
    while a room is out of range would otherwise leave an open alarm that never
    says another word, which is the worst possible moment to go quiet.
    """
    now = now or datetime.now(UTC)
    renotified = 0

    alarms = (
        db.query(AlarmEvent)
        .filter(
            AlarmEvent.state == AlarmState.open,
            AlarmEvent.kind != AlarmKind.device_offline,
        )
        .all()
    )

    for alarm in alarms:
        threshold = (
            db.query(Threshold).filter(Threshold.id == alarm.threshold_id).first()
            if alarm.threshold_id
            else None
        )
        interval = timedelta(
            minutes=threshold.renotify_after_minutes if threshold else 240
        )
        if (
            alarm.last_notified_at is not None
            and now - alarm.last_notified_at < interval
        ):
            continue

        device = db.query(Device).filter(Device.id == alarm.device_id).first()
        if device is None:
            continue
        alarm.notification_count += _notify_continuing(db, device=device, alarm=alarm)
        alarm.last_notified_at = now
        renotified += 1

    if renotified:
        logger.info("environmental: re-notified %s open alarms", renotified)
    return {"renotified": renotified}
