"""Rooms as picker options.

Rooms have no register of their own: a room is the text on a class (its home
room) or on a lesson. The options are those texts, spelled as first stored,
with case and spacing differences folded together, since the timetable
treats "Lab 1" and "lab 1" as one room.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from core.search import ilike_any

from ..models import SchClass, SchTerm, SchTimetableSlot
from .common import get_or_404


def room_options(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    term_id: UUID | None = None,
    limit: int = 100,
) -> list[str]:
    """The rooms of a term (its classes' home rooms and its lessons' rooms), or
    of every year when no term is given, by name."""
    class_rooms = db.query(SchClass.room, SchClass.created_at).filter(
        SchClass.company_id == company_id, SchClass.room.isnot(None)
    )
    slot_rooms = db.query(SchTimetableSlot.room, SchTimetableSlot.created_at).filter(
        SchTimetableSlot.company_id == company_id, SchTimetableSlot.room.isnot(None)
    )
    if term_id is not None:
        term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
        class_rooms = class_rooms.filter(
            SchClass.academic_year_id == term.academic_year_id
        )
        slot_rooms = slot_rooms.filter(SchTimetableSlot.term_id == term.id)
    cond_class = ilike_any(q, SchClass.room)
    if cond_class is not None:
        class_rooms = class_rooms.filter(cond_class)
    cond_slot = ilike_any(q, SchTimetableSlot.room)
    if cond_slot is not None:
        slot_rooms = slot_rooms.filter(cond_slot)

    # Oldest first, so a room keeps the spelling it was first stored with.
    found = sorted(
        class_rooms.all() + slot_rooms.all(),
        key=lambda r: (r.created_at is None, r.created_at),
    )
    seen: dict[str, str] = {}
    for room, _ in found:
        text = " ".join(room.split())
        if text:
            seen.setdefault(text.casefold(), text)
    return sorted(seen.values(), key=lambda r: (r.casefold(), r))[:limit]
