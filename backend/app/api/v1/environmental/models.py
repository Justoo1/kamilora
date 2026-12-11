"""Environmental monitoring tables.

Table prefix ``env_``. Depends one-way on ``facility_rooms`` (a logger lives in
a room) and on the cross-cutting ``chatter`` module; nothing in ``facility``
imports from here.

Two decisions here carry most of the weight, and both are structural rather
than conventional — i.e. the database enforces them, so the defect they
replace cannot be reintroduced by a careless service call:

* ``uq_env_readings_natural`` makes ingest idempotent. The live microservice
  had a uniqueness constraint but inserted row-by-row inside one
  ``commit()``/``rollback()``, so a single duplicate discarded the entire
  batch — new rows included. Polling a 5-minute window every 2 minutes
  guaranteed that overlap, which means it had been quietly losing data.
* ``uq_env_alarm_open`` allows at most one unresolved alarm per
  (device, metric, kind). One excursion is one row and one notification
  thread. The legacy posted a message per breaching reading: a six-hour
  excursion at 5-minute sampling produced 72 of them.
"""

from __future__ import annotations

import uuid
from typing import ClassVar

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

from .domain.enums import (
    AlarmKind,
    AlarmSeverity,
    AlarmState,
    BackfillState,
    DeviceStatus,
    DeviceVendor,
    Metric,
    PollStatus,
    ReadingSource,
    ThresholdScope,
)

APP_NAME = "environmental"


class Device(Chattered, BaseModel):
    """A physical data logger.

    One row per logger, not per logger-in-a-room: where it lives over time is
    :class:`DeviceAssignment`. The legacy addon conflated the two — moving a
    logger rewrote its ``name``, which is why every reading had to carry a
    denormalised room-name string to keep its history legible.
    """

    __tablename__ = "env_devices"
    __chatter_model__ = "env_device"
    #: Empty on purpose: this module tracks its own fields with readable
    #: values (labels, units, names) in ``tracking.py`` — chatter's generic
    #: tracker would print enum codes and raw floats (QA ENV-BUG-08/09).
    __chatter_track__: ClassVar[dict[str, str]] = {}

    serial_number = Column(String(64), nullable=False)
    #: Optional human tag, e.g. the asset sticker "AS-L-051". Distinct from the
    #: serial, which is what the vendor API is keyed on.
    label = Column(String(255), nullable=True)
    vendor = Column(
        Enum(DeviceVendor, name="env_device_vendor", native_enum=True),
        nullable=False,
        default=DeviceVendor.hobolink,
        server_default=DeviceVendor.hobolink.value,
    )
    device_model = Column(String(128), nullable=True)
    status = Column(
        Enum(DeviceStatus, name="env_device_status", native_enum=True),
        nullable=False,
        default=DeviceStatus.active,
        server_default=DeviceStatus.active.value,
    )
    #: Free-text asset number. A string rather than an FK because this platform
    #: has no equipment registry — the Odoo original pointed at
    #: ``maintenance.equipment``, which has no counterpart here. Same stub
    #: shape as ``test_management.Weight.scale_reference``.
    asset_reference = Column(String(128), nullable=True)

    poll_enabled = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    poll_interval_seconds = Column(
        Integer, nullable=False, default=300, server_default="300"
    )
    #: Silence longer than this opens a ``device_offline`` alarm.
    offline_after_minutes = Column(
        Integer, nullable=False, default=30, server_default="30"
    )

    # ── Ingestion cursor and sync state ───────────────────────────────────
    #: High-water mark: the newest ``reading_at`` we have stored. The next poll
    #: asks the vendor from here minus a deliberate overlap, which is safe only
    #: because the natural-key upsert makes re-reads free. The legacy had no
    #: cursor at all — the window was always ``now-5min → now``, so a restart
    #: or a vendor outage left a hole nothing ever went back for.
    watermark_at = Column(DateTime(timezone=True), nullable=True)
    last_poll_at = Column(DateTime(timezone=True), nullable=True)
    last_poll_status = Column(
        Enum(PollStatus, name="env_poll_status", native_enum=True), nullable=True
    )
    last_poll_error = Column(Text, nullable=True)
    consecutive_failures = Column(
        Integer, nullable=False, default=0, server_default="0"
    )

    assignments = relationship(
        "DeviceAssignment",
        back_populates="device",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        # One row per logger per tenant. The legacy allowed duplicates and keyed
        # reads on the serial, so two rows for one logger double-counted every
        # chart and report drawn from them.
        Index(
            "ix_env_devices_company_serial", "company_id", "serial_number", unique=True
        ),
        Index("ix_env_devices_company_poll", "company_id", "poll_enabled", "status"),
        CheckConstraint(
            "poll_interval_seconds >= 60", name="ck_env_device_poll_interval"
        ),
        CheckConstraint(
            "offline_after_minutes >= 1", name="ck_env_device_offline_after"
        ),
        CheckConstraint("consecutive_failures >= 0", name="ck_env_device_failures"),
    )


register_chatter_model(
    Device,
    app_name=APP_NAME,
    title_field="serial_number",
    label="Environmental Device",
)


class DeviceAssignment(BaseModel):
    """Which room a logger occupied, over a half-open interval.

    This is the real fix for the legacy's history problem. There, a reading
    carried a ``device_name`` *string* stamped at ingest, because the device's
    own name was recomputed from its current room; and the move wizard wrote a
    history row with no date bracketing at all, so "which room was this logger
    in on 2024-03-02" was unanswerable from the data.

    Readings deliberately carry **no** ``room_id``. Stamping one would cost
    ~16 bytes a row (~200 MB/year) and go stale the moment anyone back-dates a
    correction. Resolving "room X over window W" is instead one small query
    here returning a handful of intervals, then the ordinary device+time scan.
    """

    __tablename__ = "env_device_assignments"

    device_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: NULL means staged / not currently in a room — an honest state for a
    #: logger on the shelf, which the legacy expressed as the device's name
    #: computing to the literal string "Not In Use".
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_from = Column(DateTime(timezone=True), nullable=False)
    #: NULL means current.
    assigned_to = Column(DateTime(timezone=True), nullable=True)
    moved_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    note = Column(Text, nullable=True)

    device = relationship("Device", back_populates="assignments")
    room = relationship("Room")

    __table_args__ = (
        Index(
            "ix_env_device_assignments_company_device_from",
            "company_id",
            "device_id",
            "assigned_from",
        ),
        # At most one open assignment per device. A full non-overlap guarantee
        # would need `EXCLUDE USING gist` and therefore the btree_gist
        # extension, which no migration in this codebase creates; the service
        # closes the old row and opens the new one in one transaction, and this
        # partial unique index is the structural backstop under it.
        Index(
            "ix_env_device_assignments_current",
            "company_id",
            "device_id",
            unique=True,
            postgresql_where=text("assigned_to IS NULL"),
        ),
        CheckConstraint(
            "assigned_to IS NULL OR assigned_to > assigned_from",
            name="ck_env_assignment_interval",
        ),
    )


class Reading(BaseModel):
    """One sensor sample. Append-only; never updated.

    ~35k rows/day at this fleet size — 12.6M/year, ~1.5 GB heap plus ~0.9 GB
    index. Small enough that plain Postgres with the one composite index below
    answers the hot chart query in under 10 ms.
    """

    __tablename__ = "env_readings"

    # `id` and `company_id` are redeclared purely to drop BaseModel's
    # `index=True`. BaseModel sets primary_key=True *and* index=True on `id`,
    # which emits a second btree on top of the primary key's own — ~400 MB a
    # year here for an index nothing can ever use. And `company_id` leads the
    # composite below, so a standalone index on it is redundant too (~450
    # MB/yr). Both are harmless everywhere else in the platform and cost real
    # disk on this one table. company_id is also tightened to NOT NULL: a
    # reading with no tenant is unqueryable. Same redeclaration precedent as
    # test_management's tms_temperatures/tms_weights.
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
    )

    device_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: Empty string when the vendor reports no per-sensor serial. Part of the
    #: natural key so a logger carrying two probes of the same metric cannot
    #: silently lose one — the microservice keyed on
    #: (logger_sn, timestamp, measurement_type) and would have.
    sensor_sn = Column(String(32), nullable=False, server_default="")
    metric = Column(Enum(Metric, name="env_metric", native_enum=True), nullable=False)
    #: When the *logger* took the sample, UTC. ``created_at`` is when we learned
    #: of it; the two differ by the poll lag, and by a great deal during a
    #: backfill. Both matter when reconstructing what was known when.
    reading_at = Column(DateTime(timezone=True), nullable=False)
    #: Always in CANONICAL_UNITS[metric], converted at ingest. DOUBLE PRECISION
    #: rather than Numeric: these are approximate physical measurements
    #: arriving as JSON floats, so Numeric's exactness buys nothing and costs
    #: variable-length storage on the largest table in the module.
    value = Column(Float, nullable=False)
    source = Column(
        Enum(ReadingSource, name="env_reading_source", native_enum=True),
        nullable=False,
        default=ReadingSource.live,
        server_default=ReadingSource.live.value,
    )

    __table_args__ = (
        # ONE index serving both dedup and every read. The leading four columns
        # are exactly the predicate of the chart, table and latest-value
        # queries; `sensor_sn` rides along only to complete the uniqueness
        # tuple. A second, read-oriented index would cost ~0.9 GB/year and
        # duplicate a prefix this one already covers.
        #
        #   charts:  (company_id, device_id, metric, reading_at range) → prefix
        #   latest:  same prefix, ORDER BY reading_at DESC LIMIT 1     → prefix
        #   dedup:   all five columns                                  → exact
        #
        # The name is load-bearing: the ingest upsert names this constraint in
        # ON CONFLICT, so renaming it here breaks ingestion rather than a test.
        Index(
            "uq_env_readings_natural",
            "company_id",
            "device_id",
            "metric",
            "reading_at",
            "sensor_sn",
            unique=True,
        ),
    )


class Threshold(Chattered, BaseModel):
    """An acceptable band for one metric, at one scope.

    Resolution is device > room > company; the first active match wins, and no
    match means that metric simply is not monitored — a legitimate state, not
    an error.
    """

    __tablename__ = "env_thresholds"
    __chatter_model__ = "env_threshold"
    #: Empty on purpose: this module tracks its own fields with readable
    #: values (labels, units, names) in ``tracking.py`` — chatter's generic
    #: tracker would print enum codes and raw floats (QA ENV-BUG-08/09).
    __chatter_track__: ClassVar[dict[str, str]] = {}

    name = Column(String(255), nullable=False)
    metric = Column(Enum(Metric, name="env_metric", native_enum=True), nullable=False)
    scope = Column(
        Enum(ThresholdScope, name="env_threshold_scope", native_enum=True),
        nullable=False,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=True,
    )
    device_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_devices.id", ondelete="CASCADE"),
        nullable=True,
    )

    #: NULL means unbounded on that side. Float, not Integer: the legacy stored
    #: these as integers and compared against ``int(si_value)``, so 21.9 °C
    #: truncated to 21 and a genuine excursion to 22.4 read as 22.
    min_value = Column(Float, nullable=True)
    max_value = Column(Float, nullable=True)
    #: How far back inside the band a reading must come before the alarm
    #: closes. Without it a value oscillating on the limit opens and closes
    #: forever, which is the classic way an alarm system trains people to
    #: ignore it.
    hysteresis = Column(Float, nullable=False, default=0.5, server_default="0.5")
    #: A breach must persist this long before an alarm opens. One bad sample
    #: from somebody holding the door is not an excursion.
    min_duration_minutes = Column(
        Integer, nullable=False, default=15, server_default="15"
    )
    #: While an alarm stays open and unacknowledged, re-notify at most this
    #: often.
    renotify_after_minutes = Column(
        Integer, nullable=False, default=240, server_default="240"
    )
    severity = Column(
        Enum(AlarmSeverity, name="env_alarm_severity", native_enum=True),
        nullable=False,
        default=AlarmSeverity.warning,
        server_default=AlarmSeverity.warning.value,
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    room = relationship("Room")
    device = relationship("Device")

    __table_args__ = (
        Index(
            "ix_env_thresholds_company_metric_scope",
            "company_id",
            "metric",
            "scope",
            "is_active",
        ),
        Index("ix_env_thresholds_company_device", "company_id", "device_id"),
        Index("ix_env_thresholds_company_room", "company_id", "room_id"),
        # Exactly one active threshold per metric per scope target. The legacy
        # did `search([("range_type", "=", "temp")])` and used the resulting
        # recordset as if it were a singleton: two rows raised, and zero rows
        # compared the reading against `False` — i.e. 0 °C — so a facility that
        # had never configured a range never alarmed and looked fine.
        Index(
            "uq_env_thresholds_company_scope",
            "company_id",
            "metric",
            unique=True,
            postgresql_where=text("scope = 'company' AND is_active"),
        ),
        Index(
            "uq_env_thresholds_room_scope",
            "company_id",
            "metric",
            "room_id",
            unique=True,
            postgresql_where=text("scope = 'room' AND is_active"),
        ),
        Index(
            "uq_env_thresholds_device_scope",
            "company_id",
            "metric",
            "device_id",
            unique=True,
            postgresql_where=text("scope = 'device' AND is_active"),
        ),
        CheckConstraint(
            "min_value IS NOT NULL OR max_value IS NOT NULL",
            name="ck_env_threshold_has_bound",
        ),
        CheckConstraint(
            "min_value IS NULL OR max_value IS NULL OR max_value > min_value",
            name="ck_env_threshold_order",
        ),
        CheckConstraint("hysteresis >= 0", name="ck_env_threshold_hysteresis"),
        CheckConstraint("min_duration_minutes >= 0", name="ck_env_threshold_duration"),
        CheckConstraint(
            "renotify_after_minutes >= 1", name="ck_env_threshold_renotify"
        ),
        CheckConstraint(
            "(scope = 'device' AND device_id IS NOT NULL AND room_id IS NULL) OR "
            "(scope = 'room' AND room_id IS NOT NULL AND device_id IS NULL) OR "
            "(scope = 'company' AND room_id IS NULL AND device_id IS NULL)",
            name="ck_env_threshold_scope_target",
        ),
    )


register_chatter_model(
    Threshold,
    app_name=APP_NAME,
    title_field="name",
    label="Environmental Threshold",
    read_actions=("read",),
)


class AlarmEvent(Chattered, BaseModel):
    """One excursion — not one row per breaching reading.

    A six-hour excursion at 5-minute sampling is 72 breaching readings and
    exactly one row here.
    """

    __tablename__ = "env_alarm_events"
    __chatter_model__ = "env_alarm_event"
    #: Empty on purpose: this module tracks its own fields with readable
    #: values (labels, units, names) in ``tracking.py`` — chatter's generic
    #: tracker would print enum codes and raw floats (QA ENV-BUG-08/09).
    __chatter_track__: ClassVar[dict[str, str]] = {}

    device_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: Stamped at open from the then-current assignment. An alarm has to go on
    #: naming the room it happened in after the logger is moved somewhere else.
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    threshold_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_thresholds.id", ondelete="SET NULL"),
        nullable=True,
    )
    metric = Column(Enum(Metric, name="env_metric", native_enum=True), nullable=False)
    kind = Column(
        Enum(AlarmKind, name="env_alarm_kind", native_enum=True), nullable=False
    )
    severity = Column(
        Enum(AlarmSeverity, name="env_alarm_severity", native_enum=True),
        nullable=False,
    )
    state = Column(
        Enum(AlarmState, name="env_alarm_state", native_enum=True),
        nullable=False,
        default=AlarmState.open,
        server_default=AlarmState.open.value,
    )

    #: First breaching sample of the run.
    first_breach_at = Column(DateTime(timezone=True), nullable=False)
    #: When the debounce was satisfied and this became an alarm. Later than
    #: ``first_breach_at`` by at least the threshold's ``min_duration_minutes``.
    opened_at = Column(DateTime(timezone=True), nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    #: The limits that were in force when this opened. The legacy stored none,
    #: so editing the range table retroactively changed what every past alarm
    #: had meant — which is exactly the thing a GLP record cannot do.
    threshold_min = Column(Float, nullable=True)
    threshold_max = Column(Float, nullable=True)
    trigger_value = Column(Float, nullable=False)
    #: Worst value seen while open.
    peak_value = Column(Float, nullable=False)
    reading_count = Column(Integer, nullable=False, default=1, server_default="1")

    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledgement_note = Column(Text, nullable=True)
    last_notified_at = Column(DateTime(timezone=True), nullable=True)
    #: The auditable "how many times did we actually tell somebody", which the
    #: legacy could not answer at all.
    notification_count = Column(Integer, nullable=False, default=0, server_default="0")

    device = relationship("Device")
    room = relationship("Room")
    threshold = relationship("Threshold")

    __table_args__ = (
        Index(
            "ix_env_alarm_events_company_state_opened",
            "company_id",
            "state",
            "opened_at",
        ),
        Index(
            "ix_env_alarm_events_company_device_metric",
            "company_id",
            "device_id",
            "metric",
            "opened_at",
        ),
        # The structural guarantee: at most one unresolved alarm per
        # (device, metric, kind). One excursion, one row, one notification
        # thread. This makes the legacy's message-per-reading behaviour
        # impossible to reintroduce — it is a constraint in the database, not a
        # convention in the task that evaluates it.
        Index(
            "uq_env_alarm_open",
            "company_id",
            "device_id",
            "metric",
            "kind",
            unique=True,
            postgresql_where=text("state <> 'resolved'"),
        ),
        CheckConstraint(
            "resolved_at IS NULL OR resolved_at >= opened_at",
            name="ck_env_alarm_resolved_after",
        ),
        CheckConstraint(
            "opened_at >= first_breach_at", name="ck_env_alarm_open_after_breach"
        ),
        CheckConstraint("reading_count >= 1", name="ck_env_alarm_reading_count"),
        CheckConstraint(
            "notification_count >= 0", name="ck_env_alarm_notification_count"
        ),
    )


register_chatter_model(
    AlarmEvent,
    app_name=APP_NAME,
    title_field="id",
    label="Environmental Alarm",
)


class BackfillJob(BaseModel):
    """An operator-requested fetch of a historical window.

    Separate from the live poll because it is bounded, visible, and resumable.
    The legacy "backfill" was a hardcoded list of eleven 2022 month-pairs that
    ran inside the 5-minute cron and marked itself done with a boolean.
    """

    __tablename__ = "env_backfill_jobs"

    device_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    range_start = Column(DateTime(timezone=True), nullable=False)
    range_end = Column(DateTime(timezone=True), nullable=False)
    state = Column(
        Enum(BackfillState, name="env_backfill_state", native_enum=True),
        nullable=False,
        default=BackfillState.queued,
        server_default=BackfillState.queued.value,
    )
    chunks_total = Column(Integer, nullable=False, default=0, server_default="0")
    chunks_done = Column(Integer, nullable=False, default=0, server_default="0")
    rows_inserted = Column(Integer, nullable=False, default=0, server_default="0")
    #: Rows the natural-key upsert skipped. This is how an operator can tell
    #: "the window overlapped data we already had" from "it did nothing" —
    #: two outcomes the legacy reported identically.
    rows_skipped = Column(Integer, nullable=False, default=0, server_default="0")
    error = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    device = relationship("Device")

    __table_args__ = (
        Index(
            "ix_env_backfill_jobs_company_device",
            "company_id",
            "device_id",
            "created_at",
        ),
        Index("ix_env_backfill_jobs_company_state", "company_id", "state"),
        CheckConstraint("range_end > range_start", name="ck_env_backfill_range"),
    )


class IntempConfiguration(BaseModel):
    """Cursor for an InTemp logger, which is addressed by configuration date.

    InTemp has no "give me everything since T" call: you ask for the logger's
    recent configuration date, then for that date's readings. So the HOBOlink
    watermark model does not transfer, and this table is the honest replacement
    for the legacy addon's ``device.configuration.dates``.
    """

    __tablename__ = "env_intemp_configurations"

    device_id = Column(
        UUID(as_uuid=True),
        ForeignKey("env_devices.id", ondelete="CASCADE"),
        nullable=False,
    )
    config_date = Column(Date, nullable=False)
    fetched_at = Column(DateTime(timezone=True), nullable=True)
    row_count = Column(Integer, nullable=False, default=0, server_default="0")

    device = relationship("Device")

    __table_args__ = (
        Index(
            "uq_env_intemp_configurations",
            "company_id",
            "device_id",
            "config_date",
            unique=True,
        ),
    )
