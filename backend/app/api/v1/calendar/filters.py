from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class CalendarEventFilter(BaseModel):
    start: datetime
    end: datetime
    res_model: str | None = Field(default=None, max_length=64)
    res_id: UUID | None = None
    # Narrows to events the current user organizes (owner_id == current user).
    organizer_only: bool = False
    # Explicit opt-in to see every event in the company, not just the current
    # user's own — the default (both flags False) scopes to events the
    # current user is an attendee of (organizer or invited), avoiding an
    # Odoo-style "everybody's calendar" overlay by default.
    include_all: bool = False
    # Free-text search over title, location and description (``%``/``_``
    # match literally — core/search.py).
    q: str | None = Field(default=None, max_length=255)
