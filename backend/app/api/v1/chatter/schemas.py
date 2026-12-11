from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import MessageType


class AuthorMini(BaseModel):
    id: UUID
    full_name: str | None = None
    email: str | None = None
    picture: str | None = None


class TrackingValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field_name: str
    field_label: str
    old_value: str | None = None
    new_value: str | None = None
    field_type: str | None = None


class MessageResponse(BaseModel):
    id: UUID
    res_model: str
    res_id: UUID
    #: Set when the message comes from a related thread shown in this one
    #: (an SOP revision's "Rev 2" in its document's Audit Trail).
    thread_label: str | None = None
    author: AuthorMini | None = None
    message_type: MessageType
    body: str | None = None
    is_internal: bool
    #: An audit entry the system wrote; never deletable (CB-26).
    is_system: bool = False
    #: "ai_assistant" when the entry came from a change made through the AI
    #: assistant (still authored by the user who approved it).
    via: str | None = None
    tracking_values: list[TrackingValueResponse] = []
    created_at: datetime


class ThreadCount(BaseModel):
    """How long the thread is, for a header that pages the messages."""

    total: int


class MessageCreate(BaseModel):
    body: str = Field(min_length=1)
    is_internal: bool = False
    # Only `comment` and `note` may be posted by a user; `tracking` is system-only.
    message_type: MessageType = MessageType.comment
    mentioned_user_ids: list[UUID] = []


class FollowerResponse(BaseModel):
    user_id: UUID
    full_name: str | None = None
    email: str | None = None
    picture: str | None = None


class FollowerCreate(BaseModel):
    user_id: UUID


# ── Scheduled activities ──────────────────────────────────────────────────────

from datetime import date  # noqa: E402

from .models import ActivityStatus  # noqa: E402


class ActivityTypeResponse(BaseModel):
    id: UUID
    name: str
    icon: str | None = None
    sequence: int = 0
    is_active: bool = True


class ActivityCreate(BaseModel):
    activity_type_id: UUID
    summary: str | None = Field(default=None, max_length=255)
    note: str | None = None
    #: Left out, today.
    due_on: date | None = None
    #: Left out, whoever schedules it.
    assignee_id: UUID | None = None


class ActivityUpdate(BaseModel):
    activity_type_id: UUID | None = None
    summary: str | None = Field(default=None, max_length=255)
    note: str | None = None
    due_on: date | None = None
    assignee_id: UUID | None = None


class ActivityDone(BaseModel):
    feedback: str | None = None


class ActivityResponse(BaseModel):
    id: UUID
    res_model: str
    res_id: UUID
    #: The record's own title (the registry's ``title_field``), for lists
    #: across records.
    res_title: str | None = None
    activity_type: ActivityTypeResponse
    summary: str | None = None
    note: str | None = None
    due_on: date
    #: ``overdue`` / ``today`` / ``planned`` are read off ``due_on`` for an
    #: open activity; ``done`` and ``cancelled`` are stored.
    state: str
    status: ActivityStatus
    assignee: AuthorMini | None = None
    created_by: AuthorMini | None = None
    done_at: datetime | None = None
    feedback: str | None = None
    created_at: datetime | None = None
