"""Enums and vendor vocabulary for environmental monitoring.

Kept out of ``models.py`` so the ingestion mappers and the alarm evaluator can
import them without pulling in SQLAlchemy table definitions.
"""

from __future__ import annotations

import enum


class DeviceVendor(str, enum.Enum):
    """Which cloud the logger reports to.

    ``hobolink`` is Onset HOBOlink, which Onset migrated to LiCOR Cloud
    (``api.licor.cloud``) — same vendor, same device fleet, new host and a new
    response envelope. ``intemp`` is Onset InTemp, addressed by configuration
    date rather than a time range, which is why it needs its own cursor table.
    """

    hobolink = "hobolink"
    intemp = "intemp"


class DeviceStatus(str, enum.Enum):
    """Where this logger is in its life.

    Replaces the legacy addon's five overlapping booleans (``not_in_use``,
    ``moved_out``, ``checked``, ``is_on_hobolink``, plus a computed ``name``
    that evaluated to the string ``'Not In Use'``).
    """

    active = "active"
    inactive = "inactive"
    retired = "retired"
    returned_to_vendor = "returned_to_vendor"


class PollStatus(str, enum.Enum):
    """Outcome of the last poll attempt.

    A closed vocabulary, deliberately. The legacy code decided what had gone
    wrong by comparing the vendor's error text against three literal English
    sentences, so a reworded message read as success.
    """

    ok = "ok"
    #: 200 with an empty payload. Success — the logger simply had nothing new.
    no_data = "no_data"
    #: No token/credentials configured. Permanent; retrying cannot help.
    not_configured = "not_configured"
    #: 401/403. Permanent: a rotated token should not burn five retries.
    auth_failed = "auth_failed"
    #: Connection reset, timeout, DNS. Transient; retried with backoff.
    transport_error = "transport_error"
    #: 5xx, or a 200 whose body we could not parse. Transient.
    vendor_error = "vendor_error"


class Metric(str, enum.Enum):
    """What is being measured.

    The unit is a property of the metric (see :data:`CANONICAL_UNITS`), not a
    column. The legacy row carried ``si_value``/``si_unit``/``us_value``/
    ``us_unit``/``scaled_value``/``scaled_unit``/``data_type_id``/
    ``sensor_key`` — and the live microservice never populated the ``us_*``,
    ``scaled_*`` or ``sensor_key`` ones at all.
    """

    temperature = "temperature"
    relative_humidity = "relative_humidity"
    light_intensity = "light_intensity"
    air_velocity = "air_velocity"
    battery_voltage = "battery_voltage"
    dew_point = "dew_point"


class ReadingSource(str, enum.Enum):
    """How this row reached us — live poll, operator backfill, or the one-time
    import from the legacy microservice's database."""

    live = "live"
    backfill = "backfill"
    imported = "imported"


class ThresholdScope(str, enum.Enum):
    """What a threshold applies to. Resolution is device > room > company."""

    company = "company"
    room = "room"
    device = "device"


class AlarmKind(str, enum.Enum):
    below_min = "below_min"
    above_max = "above_max"
    #: The logger stopped reporting. The legacy had no such concept, so a dead
    #: logger and a perfectly stable room produced identical output.
    device_offline = "device_offline"


class AlarmSeverity(str, enum.Enum):
    info = "info"
    warning = "warning"
    critical = "critical"


class AlarmState(str, enum.Enum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"


class BackfillState(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


#: The unit every stored value is converted to at ingest.
CANONICAL_UNITS: dict[Metric, str] = {
    Metric.temperature: "°C",
    Metric.relative_humidity: "%",
    Metric.light_intensity: "lux",
    Metric.air_velocity: "m/s",
    Metric.battery_voltage: "V",
    Metric.dew_point: "°C",
}

#: Vendor ``sensor_measurement_type`` → :class:`Metric`.
#:
#: Anything unmapped is dropped with a WARNING naming the string, so a sensor
#: type we have not seen before becomes a log line rather than a silent gap.
#: The live microservice branched on exactly three of these and discarded the
#: rest without a word — Air Velocity readings were being collected and thrown
#: away on every request.
HOBOLINK_MEASUREMENT_MAP: dict[str, Metric] = {
    "Temperature": Metric.temperature,
    "RH": Metric.relative_humidity,
    "Relative Humidity": Metric.relative_humidity,
    "Light Intensity": Metric.light_intensity,
    "Air Velocity": Metric.air_velocity,
    "Battery": Metric.battery_voltage,
    "Battery Voltage": Metric.battery_voltage,
    "Dew Point": Metric.dew_point,
}

#: Unit strings the vendor may send for a given metric that mean the canonical
#: unit under another spelling. Anything outside this set is logged and the row
#: is skipped rather than silently coerced — a Fahrenheit reading stored as
#: Celsius is worse than a missing reading, because nothing downstream can tell.
UNIT_ALIASES: dict[Metric, frozenset[str]] = {
    Metric.temperature: frozenset({"°C", "C", "degC", "celsius"}),
    Metric.relative_humidity: frozenset({"%", "%RH", "RH"}),
    Metric.light_intensity: frozenset({"lux", "Lux", "lx"}),
    Metric.air_velocity: frozenset({"m/s", "mps"}),
    Metric.battery_voltage: frozenset({"V", "volts", "Volts"}),
    Metric.dew_point: frozenset({"°C", "C", "degC", "celsius"}),
}

#: Metrics a device dashboard shows by default, in display order. Battery and
#: dew point are collected but not charted unless explicitly requested.
DEFAULT_CHART_METRICS: tuple[Metric, ...] = (
    Metric.temperature,
    Metric.relative_humidity,
    Metric.light_intensity,
    Metric.air_velocity,
)

#: States in which a device is polled.
POLLABLE_STATUSES: frozenset[DeviceStatus] = frozenset({DeviceStatus.active})

#: Alarm states that still count as "live" for the one-open-alarm constraint.
UNRESOLVED_ALARM_STATES: frozenset[AlarmState] = frozenset(
    {AlarmState.open, AlarmState.acknowledged}
)


# ── Display labels ──────────────────────────────────────────────────────────
#
# One map per enum, used wherever a value reaches a person — notification
# emails, the audit trail, error messages, CSV headers and PDF reports — so a
# reader sees "Relative Humidity", never ``relative_humidity`` (QA ENV-BUG-08 /
# CB-17). The frontend mirrors these in ``lib/environmental.ts``; keep the two
# in step.

METRIC_LABELS: dict[Metric, str] = {
    Metric.temperature: "Temperature",
    Metric.relative_humidity: "Relative Humidity",
    Metric.light_intensity: "Light Intensity",
    Metric.air_velocity: "Air Velocity",
    Metric.battery_voltage: "Battery Voltage",
    Metric.dew_point: "Dew Point",
}

DEVICE_VENDOR_LABELS: dict[DeviceVendor, str] = {
    DeviceVendor.hobolink: "HOBOlink",
    DeviceVendor.intemp: "InTemp",
}

DEVICE_STATUS_LABELS: dict[DeviceStatus, str] = {
    DeviceStatus.active: "Active",
    DeviceStatus.inactive: "Inactive",
    DeviceStatus.retired: "Retired",
    DeviceStatus.returned_to_vendor: "Returned to vendor",
}

POLL_STATUS_LABELS: dict[PollStatus, str] = {
    PollStatus.ok: "OK",
    PollStatus.no_data: "No new data",
    PollStatus.not_configured: "Not configured",
    PollStatus.auth_failed: "Auth failed",
    PollStatus.transport_error: "Unreachable",
    PollStatus.vendor_error: "Vendor error",
}

THRESHOLD_SCOPE_LABELS: dict[ThresholdScope, str] = {
    ThresholdScope.company: "Company-wide",
    ThresholdScope.room: "One room",
    ThresholdScope.device: "One logger",
}

ALARM_KIND_LABELS: dict[AlarmKind, str] = {
    AlarmKind.below_min: "Below minimum",
    AlarmKind.above_max: "Above maximum",
    AlarmKind.device_offline: "Logger offline",
}

ALARM_SEVERITY_LABELS: dict[AlarmSeverity, str] = {
    AlarmSeverity.info: "Info",
    AlarmSeverity.warning: "Warning",
    AlarmSeverity.critical: "Critical",
}

ALARM_STATE_LABELS: dict[AlarmState, str] = {
    AlarmState.open: "Open",
    AlarmState.acknowledged: "Acknowledged",
    AlarmState.resolved: "Resolved",
}

BACKFILL_STATE_LABELS: dict[BackfillState, str] = {
    BackfillState.queued: "Queued",
    BackfillState.running: "Running",
    BackfillState.succeeded: "Succeeded",
    BackfillState.failed: "Failed",
    BackfillState.cancelled: "Cancelled",
}

#: Every enum → its label map, for code that formats "some enum value".
ENUM_LABELS: dict[type[enum.Enum], dict] = {
    Metric: METRIC_LABELS,
    DeviceVendor: DEVICE_VENDOR_LABELS,
    DeviceStatus: DEVICE_STATUS_LABELS,
    PollStatus: POLL_STATUS_LABELS,
    ThresholdScope: THRESHOLD_SCOPE_LABELS,
    AlarmKind: ALARM_KIND_LABELS,
    AlarmSeverity: ALARM_SEVERITY_LABELS,
    AlarmState: ALARM_STATE_LABELS,
    BackfillState: BACKFILL_STATE_LABELS,
}


def label_of(value: enum.Enum | None) -> str | None:
    """The display label for any of this module's enum values."""
    if value is None:
        return None
    return ENUM_LABELS.get(type(value), {}).get(value, str(value.value))


# ── Device health ───────────────────────────────────────────────────────────


class DeviceHealth(str, enum.Enum):
    """Is this logger actually monitoring its room right now?

    Derived on read, never stored — and derived in exactly one place
    (``domain/health.py``) so the dashboard tiles, the "needing attention"
    list, the device register and the device page cannot disagree (QA
    ENV-BUG-04/05). The states are mutually exclusive, so the dashboard's
    counts add up to the number of active loggers.
    """

    #: Status is not Active — retired, inactive, returned. Not monitored, by choice.
    not_monitored = "not_monitored"
    #: Active but has never stored a reading — usually a serial mismatch.
    never_reported = "never_reported"
    #: Active, has reported before, silent past its own tolerance.
    offline = "offline"
    #: Reporting on time, but the last poll failed (credentials, vendor).
    failing = "failing"
    #: Active and reporting on time.
    reporting = "reporting"


DEVICE_HEALTH_LABELS: dict[DeviceHealth, str] = {
    DeviceHealth.not_monitored: "Not monitored",
    DeviceHealth.never_reported: "Never reported",
    DeviceHealth.offline: "Offline",
    DeviceHealth.failing: "Poll failing",
    DeviceHealth.reporting: "Reporting",
}
ENUM_LABELS[DeviceHealth] = DEVICE_HEALTH_LABELS

#: Poll outcomes that mean the last attempt did not work.
FAILED_POLL_STATUSES: frozenset[PollStatus] = frozenset(
    {
        PollStatus.not_configured,
        PollStatus.auth_failed,
        PollStatus.transport_error,
        PollStatus.vendor_error,
    }
)
