"""Calendar — a generic, tenant-scoped scheduling engine.

Other modules (HR, SOP tracker, partners, and future modules such as a
facility-booking module) attach their own scheduled items to it via the
polymorphic ``res_model``/``res_id`` link on :class:`CalendarEvent`, copied
from Chatter's pattern (``api/v1/chatter/models.py``): a string + UUID pair
with **no** foreign key, so deleting the parent record never cascades into
calendar history.

Recurring events are pre-materialized (one concrete ``CalendarEvent`` row per
occurrence, linked via ``recurrence_id``) rather than expanded on the fly —
see ``services/recurrence.py``.
"""

import enum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class Privacy(str, enum.Enum):
    public = "public"
    private = "private"
    confidential = "confidential"


class ShowAs(str, enum.Enum):
    busy = "busy"
    free = "free"


class AttendeeStatus(str, enum.Enum):
    needs_action = "needs_action"
    accepted = "accepted"
    declined = "declined"
    tentative = "tentative"


class RecurrenceFreq(str, enum.Enum):
    daily = "daily"
    weekly = "weekly"
    monthly = "monthly"
    yearly = "yearly"


class AlarmType(str, enum.Enum):
    notification = "notification"
    email = "email"


class CalendarRecurrence(BaseModel):
    __tablename__ = "calendar_recurrences"

    # Nullable + set after the first occurrence is created (chicken-and-egg
    # with CalendarEvent.recurrence_id); not modeled as an ORM relationship on
    # purpose to avoid an FK cycle between the two tables.
    base_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "calendar_events.id",
            ondelete="SET NULL",
            name="fk_calendar_recurrences_base_event_id_calendar_events",
            use_alter=True,
        ),
    )
    freq = Column(Enum(RecurrenceFreq, name="calendar_recurrence_freq"), nullable=False)
    interval = Column(Integer, nullable=False, default=1)
    weekdays = Column(String(20), nullable=True)  # e.g. "MO,WE,FR" (dateutil codes)
    count = Column(Integer, nullable=True)  # mutually exclusive with `until`
    until = Column(DateTime(timezone=True), nullable=True)

    events = relationship(
        "CalendarEvent",
        foreign_keys="CalendarEvent.recurrence_id",
        back_populates="recurrence",
        passive_deletes=True,
    )


class CalendarEvent(BaseModel):
    __tablename__ = "calendar_events"

    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    location = Column(String(255), nullable=True)

    start_at = Column(DateTime(timezone=True), nullable=False)
    end_at = Column(DateTime(timezone=True), nullable=False)
    all_day = Column(Boolean, nullable=False, default=False)
    timezone = Column(String(64), nullable=False, default="UTC")

    privacy = Column(
        Enum(Privacy, name="calendar_privacy"), nullable=False, default=Privacy.public
    )
    show_as = Column(
        Enum(ShowAs, name="calendar_show_as"), nullable=False, default=ShowAs.busy
    )
    color = Column(String(20), nullable=True)

    # Bypasses the hard-block attendee conflict check for this event.
    allow_overtime = Column(Boolean, nullable=False, default=False)

    owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Soft-cancel — never hard-deleted, so alarm/notification history and any
    # linked record's chip survive.
    is_cancelled = Column(Boolean, nullable=False, default=False)

    recurrence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_recurrences.id", ondelete="SET NULL"),
        nullable=True,
    )
    recurrence_seq = Column(Integer, nullable=True)
    is_recurrence_base = Column(Boolean, nullable=False, default=False)
    is_exception = Column(Boolean, nullable=False, default=False)

    # Generic polymorphic link — intentionally NOT a foreign key (see module
    # docstring / chatter/models.py).
    res_model = Column(String(64), nullable=True)
    res_id = Column(UUID(as_uuid=True), nullable=True)

    owner = relationship("User")
    recurrence = relationship(
        "CalendarRecurrence",
        foreign_keys=[recurrence_id],
        back_populates="events",
    )
    attendees = relationship(
        "CalendarAttendee",
        back_populates="event",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    alarms = relationship(
        "CalendarAlarm",
        back_populates="event",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_calendar_events_company_range", "company_id", "start_at", "end_at"),
        Index("ix_calendar_events_record", "res_model", "res_id"),
        Index("ix_calendar_events_recurrence", "recurrence_id"),
    )


class CalendarAttendee(BaseModel):
    __tablename__ = "calendar_attendees"

    event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = Column(
        Enum(AttendeeStatus, name="calendar_attendee_status"),
        nullable=False,
        default=AttendeeStatus.needs_action,
    )
    is_organizer = Column(Boolean, nullable=False, default=False)

    event = relationship("CalendarEvent", back_populates="attendees")
    user = relationship("User")

    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_calendar_attendee_per_event"),
    )


class CalendarAlarm(BaseModel):
    __tablename__ = "calendar_alarms"

    event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alarm_type = Column(Enum(AlarmType, name="calendar_alarm_type"), nullable=False)
    minutes_before = Column(Integer, nullable=False)
    # Idempotency guard for tasks.py::fire_due_alarms — set once dispatched.
    last_fired_at = Column(DateTime(timezone=True), nullable=True)

    event = relationship("CalendarEvent", back_populates="alarms")

    __table_args__ = (Index("ix_calendar_alarms_trigger", "event_id", "last_fired_at"),)
