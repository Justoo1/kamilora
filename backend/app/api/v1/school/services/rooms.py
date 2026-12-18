"""Rooms: the register (``sch_rooms``, with seat counts) and the picker.

A class's home room and a lesson's room are still text. The picker offers
those texts and the register's active rooms, spelled as first stored, with
case and spacing differences folded together, since the timetable treats
"Lab 1" and "lab 1" as one room. Exam sittings pick from the register only.
A dependent app that uses rooms says so through ``register_room_usage``, so
a room in use is refused on delete with what uses it.
"""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import register_constraint_message, safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_key, name_taken, normalize_name

from ..models import MAX_ROOM_SEATS, SchClass, SchRoom, SchTerm, SchTimetableSlot
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    RoomCreate,
    RoomResponse,
    RoomsAdded,
    RoomUpdate,
)
from .common import conflict, get_or_404


def _fold(rows) -> list[str]:
    """Room texts, spaced and spelled as first given, case folded together,
    by name."""
    seen: dict[str, str] = {}
    for room in rows:
        text = " ".join(room.split())
        if text:
            seen.setdefault(text.casefold(), text)
    return sorted(seen.values(), key=lambda r: (r.casefold(), r))


def _oldest_first(rows) -> list[str]:
    return [
        r[0] for r in sorted(rows, key=lambda r: (r.created_at is None, r.created_at))
    ]


def room_options(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    term_id: UUID | None = None,
    limit: int = 100,
) -> list[str]:
    """The register's active rooms and the rooms of a term (its classes' home
    rooms and its lessons' rooms), or of every year when no term is given,
    by name."""
    class_rooms = db.query(SchClass.room, SchClass.created_at).filter(
        SchClass.company_id == company_id, SchClass.room.isnot(None)
    )
    slot_rooms = db.query(SchTimetableSlot.room, SchTimetableSlot.created_at).filter(
        SchTimetableSlot.company_id == company_id, SchTimetableSlot.room.isnot(None)
    )
    register = db.query(SchRoom.name, SchRoom.created_at).filter(
        SchRoom.company_id == company_id, SchRoom.is_active.is_(True)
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
    cond_register = ilike_any(q, SchRoom.name)
    if cond_register is not None:
        register = register.filter(cond_register)

    # The register's spelling wins, then the oldest typed one.
    names = _oldest_first(register.all()) + _oldest_first(
        class_rooms.all() + slot_rooms.all()
    )
    return _fold(names)[:limit]


def _typed_rooms(db: Session, *, company_id: UUID) -> list[str]:
    """Every room typed on a class or a lesson, as first stored."""
    rows = (
        db.query(SchClass.room, SchClass.created_at)
        .filter(SchClass.company_id == company_id, SchClass.room.isnot(None))
        .all()
        + db.query(SchTimetableSlot.room, SchTimetableSlot.created_at)
        .filter(
            SchTimetableSlot.company_id == company_id,
            SchTimetableSlot.room.isnot(None),
        )
        .all()
    )
    return _fold(_oldest_first(rows))


# ── The register ──────────────────────────────────────────────────────────────

#: ``fn(db, company_id, room_ids) -> {room_id: count}``: how many of a
#: dependent app's records use each room (Exams: sittings). A room any app
#: counts can't be deleted.
RoomUsage = Callable[[Session, UUID, list[UUID]], dict[UUID, int]]
_ROOM_USAGE: list[tuple[RoomUsage, str, str]] = []


def register_room_usage(fn: RoomUsage, *, one: str, many: str) -> RoomUsage:
    """Let a dependent app say a room is in use ("1 exam sitting", "3 exam
    sittings"). Registering the same function twice adds it once."""
    if all(existing is not fn for existing, _, _ in _ROOM_USAGE):
        _ROOM_USAGE.append((fn, one, many))
    return fn


def _usage(db: Session, company_id: UUID, ids: list[UUID]) -> dict[UUID, list[str]]:
    """room → what uses it, in words."""
    out: dict[UUID, list[str]] = {}
    if not ids:
        return out
    for fn, one, many in _ROOM_USAGE:
        for room_id, n in fn(db, company_id, ids).items():
            if n:
                out.setdefault(room_id, []).append(f"{n} {one if n == 1 else many}")
    return out


def _counts(db: Session, company_id: UUID, ids: list[UUID]) -> dict[UUID, int]:
    total: dict[UUID, int] = {}
    if not ids:
        return total
    for fn, _, _ in _ROOM_USAGE:
        for room_id, n in fn(db, company_id, ids).items():
            total[room_id] = total.get(room_id, 0) + n
    return total


ROOM_SORT = {
    "name": func.lower(SchRoom.name),
    "seats": SchRoom.seats,
    "is_active": SchRoom.is_active,
}

register_constraint_message(
    "uq_sch_rooms_name", "A room with this name already exists."
)
register_constraint_message(
    "ck_sch_rooms_seats", f"Seats must be between 1 and {MAX_ROOM_SEATS}."
)


def rooms_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    active: bool | None = None,
    sort: str | None = None,
):
    query = db.query(SchRoom).filter(SchRoom.company_id == company_id)
    cond = ilike_any(q, SchRoom.name, SchRoom.notes)
    if cond is not None:
        query = query.filter(cond)
    if active is not None:
        query = query.filter(SchRoom.is_active.is_(active))
    return apply_sort(
        query, sort, ROOM_SORT, default=func.lower(SchRoom.name), tiebreak=SchRoom.id
    )


def decorate(db: Session, company_id: UUID, rows: list[SchRoom]) -> list[RoomResponse]:
    used = _counts(db, company_id, [r.id for r in rows])
    return [
        RoomResponse(
            id=r.id,
            name=r.name,
            seats=r.seats,
            is_active=r.is_active,
            notes=r.notes,
            used_by=used.get(r.id, 0),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


def get_room(db: Session, room_id: UUID, *, company_id: UUID) -> SchRoom:
    return get_or_404(db, SchRoom, room_id, company_id=company_id, label="Room")


def room_out(db: Session, room: SchRoom) -> RoomResponse:
    return decorate(db, room.company_id, [room])[0]


def _check_name(
    db: Session, name: str, *, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        SchRoom.name,
        name,
        scope=(SchRoom.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=SchRoom.id,
    ):
        raise field_error("name", f"A room named '{name}' already exists.")


def create_room(db: Session, data: RoomCreate, *, company_id: UUID) -> RoomResponse:
    name = normalize_name(data.name) or ""
    _check_name(db, name, company_id=company_id)
    room = SchRoom(
        company_id=company_id,
        name=name,
        seats=data.seats,
        is_active=data.is_active,
        notes=data.notes,
    )
    db.add(room)
    safe_commit(db)
    db.refresh(room)
    return room_out(db, room)


def update_room(
    db: Session, room_id: UUID, data: RoomUpdate, *, company_id: UUID
) -> RoomResponse:
    room = get_room(db, room_id, company_id=company_id)
    values = data.model_dump(exclude_unset=True)
    if "name" in values:
        if values["name"] is None:
            raise field_error("name", "Name is required.")
        values["name"] = normalize_name(values["name"])
        _check_name(db, values["name"], company_id=company_id, exclude_id=room.id)
    if values.get("is_active", True) is None:
        values.pop("is_active")
    for key, value in values.items():
        setattr(room, key, value)
    safe_commit(db)
    db.refresh(room)
    return room_out(db, room)


def _in_use_message(room: SchRoom, uses: list[str]) -> str:
    return (
        f"{room.name} is used by {' and '.join(uses)} and can't be deleted. "
        "Make it inactive instead."
    )


def delete_room(db: Session, room_id: UUID, *, company_id: UUID) -> None:
    room = get_room(db, room_id, company_id=company_id)
    uses = _usage(db, company_id, [room.id]).get(room.id)
    if uses:
        raise conflict(_in_use_message(room, uses))
    db.delete(room)
    safe_commit(db)


def bulk_delete_rooms(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(SchRoom)
        .filter(SchRoom.company_id == company_id, SchRoom.id.in_(ids))
        .all()
    )
    used = _usage(db, company_id, [r.id for r in rows])
    failed: list[BulkDeleteFailure] = []
    deleted = 0
    for room in rows:
        if room.id in used:
            failed.append(
                BulkDeleteFailure(
                    id=room.id,
                    label=room.name,
                    reason=_in_use_message(room, used[room.id]),
                )
            )
            continue
        db.delete(room)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


def add_rooms_in_use(db: Session, *, company_id: UUID) -> RoomsAdded:
    """Every room typed on a class or a lesson that the register lacks,
    added with no seat count."""
    have = {
        name_key(n)
        for (n,) in db.query(SchRoom.name).filter(SchRoom.company_id == company_id)
    }
    added: list[str] = []
    for name in _typed_rooms(db, company_id=company_id):
        key = name_key(name)
        if key in have:
            continue
        db.add(SchRoom(company_id=company_id, name=name[:64]))
        have.add(key)
        added.append(name)
    safe_commit(db)
    return RoomsAdded(added=len(added), names=added)
