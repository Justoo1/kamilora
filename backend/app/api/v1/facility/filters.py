from datetime import date
from uuid import UUID

from pydantic import BaseModel

from .models import AlertState, ReservationState, RoomStatus


class ReservationFilter(BaseModel):
    state: ReservationState | None = None
    partner_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    room_id: UUID | None = None
    # Free-text search: reservation no., study number, non-study reference,
    # sponsor, room name, or the study director/coordinator/lead technician.
    # The reservation list's search box and Quick Reserve's "add to an
    # existing reservation" picker both use it.
    q: str | None = None
    # Column-heading sort: a key from services._reservation_sort_columns(),
    # "-"-prefixed for descending. Unknown keys fall back to newest check-in.
    sort: str | None = None


class RoomFilter(BaseModel):
    floor_id: UUID | None = None
    room_type_id: UUID | None = None
    status: RoomStatus | None = None
    amenity_id: UUID | None = None
    q: str | None = None


class AlertFilter(BaseModel):
    state: AlertState | None = None
    manager_user_id: UUID | None = None
    # Free-text search over the employee's and the manager's name.
    q: str | None = None
