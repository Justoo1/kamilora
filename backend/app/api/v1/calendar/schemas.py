import enum
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.validators import FieldValueError, check_date_order, clean_text

from .models import AlarmType, AttendeeStatus, Privacy, RecurrenceFreq, ShowAs

# The column is TEXT (unbounded); this is the limit the form's textarea shares
# so an oversize paste is a plain 422 rather than a silently huge row.
DESCRIPTION_MAX_LENGTH = 5000


def check_event_times(start_at, end_at) -> None:
    """An event must end after it starts — "End time must be after start time."
    under the End field (the wording the event form shows client-side)."""
    check_date_order(
        start_at,
        end_at,
        start_label="start time",
        end_label="End time",
        end_field="end_at",
        strict=True,
    )


def _clean_title(value: str | None) -> str:
    # Whitespace-only is empty, and empty is "Title is required." — never a
    # Save that silently stores "   ".
    cleaned = clean_text(value)
    if cleaned is None:
        raise ValueError("Title is required.")
    return cleaned


class RecurrenceUpdateMode(str, enum.Enum):
    """Which occurrences an update/delete applies to. Request-only — never
    persisted; it drives the branching in services/recurrence.py."""

    this_event = "this_event"
    this_and_following = "this_and_following"
    all_events = "all_events"


class RecurrenceRule(BaseModel):
    freq: RecurrenceFreq
    interval: int = Field(default=1, ge=1, le=365)
    weekdays: str | None = Field(default=None, max_length=20)  # e.g. "MO,WE,FR"
    count: int | None = Field(default=None, ge=1, le=720)
    until: datetime | None = None

    @model_validator(mode="after")
    def _count_xor_until(self):
        if self.count is not None and self.until is not None:
            raise FieldValueError(
                "recurrence.until",
                "Set either a number of occurrences or an end date, not both.",
            )
        return self


class AlarmCreate(BaseModel):
    alarm_type: AlarmType
    minutes_before: int = Field(ge=0, le=40320)  # cap at 28 days


class AlarmResponse(BaseModel):
    id: UUID
    alarm_type: AlarmType
    minutes_before: int
    last_fired_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class AttendeeResponse(BaseModel):
    user_id: UUID
    status: AttendeeStatus
    is_organizer: bool
    email: str | None = None
    full_name: str | None = None


class ConflictInfo(BaseModel):
    user_id: UUID
    user_email: str | None = None
    event_id: UUID
    event_title: str
    start_at: datetime
    end_at: datetime


class CalendarEventBase(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    location: str | None = Field(default=None, max_length=255)
    start_at: datetime
    end_at: datetime
    all_day: bool = False
    timezone: str = Field(default="UTC", max_length=64)
    privacy: Privacy = Privacy.public
    show_as: ShowAs = ShowAs.busy
    color: str | None = Field(default=None, max_length=20)
    allow_overtime: bool = False
    res_model: str | None = Field(default=None, max_length=64)
    res_id: UUID | None = None

    @model_validator(mode="after")
    def _end_after_start(self):
        check_event_times(self.start_at, self.end_at)
        return self

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v: str) -> str:
        return _clean_title(v)

    @field_validator("description", "location")
    @classmethod
    def _blank_to_none(cls, v: str | None) -> str | None:
        # Whitespace-only is "not given", not a value to store.
        return clean_text(v)


class CalendarEventCreate(CalendarEventBase):
    # Bounded on input only — CalendarEventResponse shares the base, and a
    # stored row must always serialise.
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    attendee_user_ids: list[UUID] = Field(default_factory=list)
    alarms: list[AlarmCreate] = Field(default_factory=list)
    recurrence: RecurrenceRule | None = None


class CalendarEventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    location: str | None = Field(default=None, max_length=255)
    start_at: datetime | None = None
    end_at: datetime | None = None
    all_day: bool | None = None
    timezone: str | None = Field(default=None, max_length=64)
    privacy: Privacy | None = None
    show_as: ShowAs | None = None
    color: str | None = Field(default=None, max_length=20)
    allow_overtime: bool | None = None

    attendee_user_ids: list[UUID] | None = None
    alarms: list[AlarmCreate] | None = None
    recurrence_update: RecurrenceUpdateMode = RecurrenceUpdateMode.this_event

    @model_validator(mode="after")
    def _end_after_start(self):
        # Both sides in the payload; a one-sided PATCH is checked against the
        # stored row in services/events.py::update_event.
        check_event_times(self.start_at, self.end_at)
        return self

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v: str | None) -> str:
        # Only runs when `title` is in the payload — an explicit null or blank
        # is a missing title, not "leave unchanged".
        return _clean_title(v)

    @field_validator("description", "location")
    @classmethod
    def _blank_to_none(cls, v: str | None) -> str | None:
        return clean_text(v)


class CalendarEventListItem(BaseModel):
    id: UUID
    title: str
    start_at: datetime
    end_at: datetime
    all_day: bool
    color: str | None = None
    show_as: ShowAs
    privacy: Privacy
    is_recurring: bool
    res_model: str | None = None
    res_id: UUID | None = None
    my_status: AttendeeStatus | None = None
    # Whether the requesting user may update/cancel this specific event —
    # mirrors the ownership + permission check enforced server-side in
    # services/events.py, so the UI can hide/disable actions it would 403 on
    # rather than let the user attempt them and fail.
    can_edit: bool = False
    can_delete: bool = False


class CalendarEventResponse(CalendarEventBase):
    id: UUID
    owner_id: UUID | None = None
    is_cancelled: bool
    recurrence_id: UUID | None = None
    is_recurrence_base: bool
    is_exception: bool
    created_at: datetime
    updated_at: datetime
    attendees: list[AttendeeResponse] = []
    alarms: list[AlarmResponse] = []
    can_edit: bool = False
    can_delete: bool = False

    model_config = ConfigDict(from_attributes=True)
