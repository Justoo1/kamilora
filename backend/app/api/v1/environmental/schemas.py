"""Pydantic v2 request/response schemas for environmental monitoring."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from core.validators import MAX_INT, FieldValueError, clean_text, normalize_name

from .domain.enums import (
    AlarmKind,
    AlarmSeverity,
    AlarmState,
    BackfillState,
    DeviceHealth,
    DeviceStatus,
    DeviceVendor,
    Metric,
    PollStatus,
    ReadingSource,
    ThresholdScope,
)

#: Bounds for a threshold limit or hysteresis. The column is a double, which
#: would happily store 1e308 — but no sensor in this fleet reads past a few
#: thousand lux, and an absurd limit is a typo, not a configuration (CB-07).
MAX_LIMIT = 1_000_000.0

#: Free-text notes (room moves, acknowledgements). The column is TEXT; the cap
#: keeps a pasted log file out of the audit trail.
MAX_NOTE = 2000


def _trim(value: str | None) -> str | None:
    """Trim; whitespace-only becomes None (CB: whitespace = empty)."""
    return clean_text(value) if isinstance(value, str) else value


# ── Devices ───────────────────────────────────────────────────────────────


class DeviceCreate(BaseModel):
    serial_number: str = Field(min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=255)
    vendor: DeviceVendor = DeviceVendor.hobolink
    device_model: str | None = Field(default=None, max_length=128)
    status: DeviceStatus = DeviceStatus.active
    asset_reference: str | None = Field(default=None, max_length=128)
    poll_enabled: bool = True
    poll_interval_seconds: int = Field(default=300, ge=60, le=MAX_INT)
    offline_after_minutes: int = Field(default=30, ge=1, le=MAX_INT)
    #: Optional initial room. Creates the first assignment interval.
    room_id: UUID | None = None

    @field_validator("serial_number", mode="before")
    @classmethod
    def _serial(cls, v):
        # Whitespace-only → "" so min_length reports "Serial number is required."
        return v.strip() if isinstance(v, str) else v

    @field_validator("label", "device_model", "asset_reference", mode="before")
    @classmethod
    def _optional_text(cls, v):
        return _trim(v)


class DeviceUpdate(BaseModel):
    serial_number: str | None = Field(default=None, min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=255)
    vendor: DeviceVendor | None = None
    device_model: str | None = Field(default=None, max_length=128)
    status: DeviceStatus | None = None
    asset_reference: str | None = Field(default=None, max_length=128)
    poll_enabled: bool | None = None
    poll_interval_seconds: int | None = Field(default=None, ge=60, le=MAX_INT)
    offline_after_minutes: int | None = Field(default=None, ge=1, le=MAX_INT)

    @field_validator("serial_number", mode="before")
    @classmethod
    def _serial(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("label", "device_model", "asset_reference", mode="before")
    @classmethod
    def _optional_text(cls, v):
        return _trim(v)

    @model_validator(mode="after")
    def _no_null_required(self):
        # These columns are NOT NULL: an explicit null in a PATCH is a mistake
        # to name, not a 409 from the database.
        for field, label in (
            ("serial_number", "Serial number"),
            ("vendor", "Vendor"),
            ("status", "Status"),
            ("poll_enabled", "Polling"),
            ("poll_interval_seconds", "Poll interval"),
            ("offline_after_minutes", "Offline after"),
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise FieldValueError(field, f"{label} is required.")
        return self


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    serial_number: str
    label: str | None
    vendor: DeviceVendor
    device_model: str | None
    status: DeviceStatus
    asset_reference: str | None
    poll_enabled: bool
    poll_interval_seconds: int
    offline_after_minutes: int
    watermark_at: datetime | None
    last_poll_at: datetime | None
    last_poll_status: PollStatus | None
    last_poll_error: str | None
    consecutive_failures: int
    created_at: datetime | None
    updated_at: datetime | None

    #: Derived, not stored. The legacy made this a computed field on the record
    #: and then tried to write to it, which was a silent no-op.
    room_id: UUID | None = None
    room_name: str | None = None
    display_name: str | None = None
    #: Derived by ``domain.health.device_health`` — the same function the
    #: dashboard counts with, so a row's pill and the tiles always agree.
    health: DeviceHealth | None = None


class DeviceListItem(DeviceResponse):
    pass


class AssignRoomRequest(BaseModel):
    #: NULL means "take it out of service" — a logger on the shelf.
    room_id: UUID | None = None
    effective_at: datetime | None = None
    note: str | None = Field(default=None, max_length=MAX_NOTE)

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, v):
        return _trim(v)


class DeviceAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: UUID
    room_id: UUID | None
    room_name: str | None = None
    assigned_from: datetime
    assigned_to: datetime | None
    moved_by_id: UUID | None
    moved_by_name: str | None = None
    note: str | None


class BulkDeleteRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteResponse(BaseModel):
    deleted: int


# ── Readings ──────────────────────────────────────────────────────────────


class SeriesPoint(BaseModel):
    t: datetime
    avg: float | None
    #: min/max per bucket, not just avg. An excursion is a spike, and averaging
    #: a 5-minute spike into a 6-hour bucket loses the one reading the chart
    #: exists to show.
    min: float | None
    max: float | None
    n: int


class MetricSeries(BaseModel):
    metric: Metric
    unit: str
    points: list[SeriesPoint]


class ReadingSeriesResponse(BaseModel):
    device_id: UUID
    serial_number: str
    room_name: str | None
    bucket_seconds: int
    #: "raw" today; flips to "rollup" for wide windows once the hourly rollup
    #: lands. The shape is identical either way so the client never branches.
    source: str
    truncated: bool
    series: list[MetricSeries]


class LatestReading(BaseModel):
    metric: Metric
    unit: str
    reading_at: datetime
    value: float


class LatestResponse(BaseModel):
    device_id: UUID
    serial_number: str
    room_name: str | None
    readings: list[LatestReading]


class ReadingMeasurement(BaseModel):
    value: float
    unit: str


class ReadingTableRow(BaseModel):
    reading_at: datetime
    #: metric value -> {value, unit}. Pivoted so one timestamp is one row.
    measurements: dict[str, ReadingMeasurement]


class ReadingRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: UUID
    sensor_sn: str
    metric: Metric
    reading_at: datetime
    value: float
    source: ReadingSource


# ── Backfill ──────────────────────────────────────────────────────────────


class BackfillRequest(BaseModel):
    range_start: datetime
    range_end: datetime

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.range_start.tzinfo is None or self.range_end.tzinfo is None:
            # Compared below; a naive and an aware datetime can't be. The
            # controller names the offending field.
            return self
        if self.range_end <= self.range_start:
            raise FieldValueError("range_end", "To must be after From.")
        return self


class BackfillJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: UUID
    requested_by_id: UUID | None
    range_start: datetime
    range_end: datetime
    state: BackfillState
    chunks_total: int
    chunks_done: int
    rows_inserted: int
    #: What the natural-key upsert rejected. Distinguishes "this window
    #: overlapped data we already had" from "this did nothing" — two outcomes
    #: the legacy reported identically.
    rows_skipped: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime | None


class TaskQueuedResponse(BaseModel):
    queued: bool = True
    detail: str


# ── Thresholds ────────────────────────────────────────────────────────────


def check_band(min_value: float | None, max_value: float | None) -> None:
    """Maximum strictly above minimum — the ``ck_env_threshold_order`` rule,
    reported under the Maximum field instead of as a 409."""
    if min_value is not None and max_value is not None and max_value <= min_value:
        raise FieldValueError("max_value", "Maximum must be greater than Minimum.")


def _limit():
    return Field(default=None, ge=-MAX_LIMIT, le=MAX_LIMIT, allow_inf_nan=False)


class ThresholdCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    metric: Metric
    scope: ThresholdScope
    room_id: UUID | None = None
    device_id: UUID | None = None
    min_value: float | None = _limit()
    max_value: float | None = _limit()
    hysteresis: float = Field(default=0.5, ge=0, le=MAX_LIMIT, allow_inf_nan=False)
    min_duration_minutes: int = Field(default=15, ge=0, le=MAX_INT)
    renotify_after_minutes: int = Field(default=240, ge=1, le=MAX_INT)
    severity: AlarmSeverity = AlarmSeverity.warning
    is_active: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        # Trim and collapse spaces; whitespace-only → "" → "Name is required."
        return (normalize_name(v) or "") if isinstance(v, str) else v

    @model_validator(mode="after")
    def _bounds(self):
        check_band(self.min_value, self.max_value)
        return self


class ThresholdUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    metric: Metric | None = None
    scope: ThresholdScope | None = None
    room_id: UUID | None = None
    device_id: UUID | None = None
    min_value: float | None = _limit()
    max_value: float | None = _limit()
    hysteresis: float | None = Field(
        default=None, ge=0, le=MAX_LIMIT, allow_inf_nan=False
    )
    min_duration_minutes: int | None = Field(default=None, ge=0, le=MAX_INT)
    renotify_after_minutes: int | None = Field(default=None, ge=1, le=MAX_INT)
    severity: AlarmSeverity | None = None
    is_active: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return (normalize_name(v) or "") if isinstance(v, str) else v

    @model_validator(mode="after")
    def _no_null_required(self):
        for field, label in (
            ("name", "Name"),
            ("metric", "Metric"),
            ("scope", "Scope"),
            ("hysteresis", "Hysteresis"),
            ("min_duration_minutes", "Debounce"),
            ("renotify_after_minutes", "Re-notify after"),
            ("severity", "Severity"),
            ("is_active", "Active"),
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise FieldValueError(field, f"{label} is required.")
        # The merged-row check (payload over the stored limits) runs in the
        # service; this catches a payload that contradicts itself.
        check_band(self.min_value, self.max_value)
        return self


class ThresholdResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    metric: Metric
    scope: ThresholdScope
    room_id: UUID | None
    device_id: UUID | None
    min_value: float | None
    max_value: float | None
    hysteresis: float
    min_duration_minutes: int
    renotify_after_minutes: int
    severity: AlarmSeverity
    is_active: bool
    created_at: datetime | None
    updated_at: datetime | None

    room_name: str | None = None
    device_serial: str | None = None


# ── Alarms ────────────────────────────────────────────────────────────────


class AlarmAcknowledgeRequest(BaseModel):
    note: str | None = Field(default=None, max_length=MAX_NOTE)

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, v):
        return _trim(v)


class AlarmResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: UUID
    room_id: UUID | None
    threshold_id: UUID | None
    metric: Metric
    kind: AlarmKind
    severity: AlarmSeverity
    state: AlarmState
    first_breach_at: datetime
    opened_at: datetime
    resolved_at: datetime | None
    threshold_min: float | None
    threshold_max: float | None
    trigger_value: float
    peak_value: float
    reading_count: int
    acknowledged_at: datetime | None
    acknowledged_by_id: UUID | None
    #: The user's name — never show a person as an id (CB-17).
    acknowledged_by_name: str | None = None
    acknowledgement_note: str | None
    last_notified_at: datetime | None
    notification_count: int
    created_at: datetime | None

    device_serial: str | None = None
    room_name: str | None = None
    unit: str | None = None


class AlarmListItem(AlarmResponse):
    pass


# ── Dashboard ─────────────────────────────────────────────────────────────


class DashboardResponse(BaseModel):
    devices_total: int
    devices_active: int
    #: The four health counts are mutually exclusive and sum to devices_active.
    devices_reporting: int
    devices_offline: int
    devices_never_reported: int
    devices_failing: int
    readings_last_24h: int
    alarms_open: int
    alarms_unacknowledged: int
    alarms_last_24h: int
    last_reading_at: datetime | None
    oldest_watermark_at: datetime | None
