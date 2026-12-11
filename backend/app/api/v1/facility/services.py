"""Facility module business logic — rooms, reservations, availability."""

from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta
from datetime import date as date_type
from decimal import Decimal
from typing import Any, NamedTuple
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Integer, func, or_
from sqlalchemy.orm import Session
from starlette import status

from core.db import safe_commit
from core.delete_guard import assert_not_referenced
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import (
    FieldValueError,
    check_date_order,
    check_not_future,
    company_today,
    field_error,
    name_taken,
)

from .filters import AlertFilter, ReservationFilter, RoomFilter
from .models import (
    AlertState,
    AlertType,
    Amenity,
    ChildTaskKind,
    FacilityChildTask,
    FacilityChildTaskPersonnelLink,
    FacilityEmployeeScheduleAlert,
    FacilityNecropsyRecord,
    FacilityReservation,
    FacilityReservationColorScheme,
    FacilityReservationLine,
    FacilityReservationLineOccupancy,
    FacilityReservationServiceLink,
    FacilityScheduleDetail,
    FacilityScheduleGroup,
    FacilitySchedulePersonnelLink,
    FacilitySequence,
    FacilityTask,
    FacilityTaskType,
    Floor,
    LineState,
    RelativeTo,
    ReservationState,
    Room,
    RoomAmenityLink,
    RoomConnection,
    RoomSpeciesCapacity,
    RoomStatus,
    RoomType,
    SchedulePattern,
    Service,
    StudyType,
)
from .schemas import (
    AlertResponse,
    AmenityCreate,
    AmenityResponse,
    AmenityUpdate,
    BulkDeleteFailure,
    BulkDeleteResult,
    CatalogRef,
    ChildTaskCreate,
    ChildTaskResponse,
    ChildTaskSummary,
    ColorSchemeCreate,
    ColorSchemeResponse,
    FloorCreate,
    FloorLayoutResponse,
    FloorLayoutRoom,
    FloorResponse,
    FloorUpdate,
    LineOccupancyItem,
    LineOccupancyUpdate,
    NecropsyCreate,
    NecropsyResponse,
    OpenTaskItem,
    PersonnelAvailabilityCheckRequest,
    PersonnelScheduleItem,
    ReservationCreate,
    ReservationInvoiceCreate,
    ReservationLineResponse,
    ReservationListItem,
    ReservationResponse,
    ReservationServiceLinkCreate,
    ReservationServiceLinkResponse,
    ReservationSummary,
    ReservationUpdate,
    RoomAvailabilityItem,
    RoomConnectionCreate,
    RoomConnectionResponse,
    RoomCreate,
    RoomGridReservationItem,
    RoomGridRow,
    RoomLayoutResponse,
    RoomLayoutUpdate,
    RoomReservationsWindowResponse,
    RoomResponse,
    RoomSpeciesCapacityCreate,
    RoomSpeciesCapacityResponse,
    RoomSpeciesCapacityUpdate,
    RoomTypeCreate,
    RoomTypeResponse,
    RoomTypeUpdate,
    RoomUpdate,
    ScheduleDetailCreate,
    ScheduleDetailRescheduleRequest,
    ScheduleDetailResponse,
    ScheduleGroupCreate,
    ScheduleGroupResponse,
    ScheduleOccurrencePerson,
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
    StudyLookupItem,
    SuggestedSlot,
    TaskAssignRequest,
    TaskCreate,
    TaskRescheduleRequest,
    TaskResponse,
    TaskSummary,
    TaskTypeCreate,
    TaskTypeResponse,
    TaskTypeUpdate,
    TodayActivityDashboard,
    TodayActivityItem,
    TodayActivityPerson,
    TodayTaskItem,
)

# Display labels for the stored enum codes, so a message reads "Confirmed",
# never "confirm" (CB-17). Mirrors RESERVATION_STATE_LABELS in
# frontend/lib/facility.ts.
RESERVATION_STATE_LABELS: dict[Any, str] = {
    ReservationState.draft: "Draft",
    ReservationState.tentative: "Tentative",
    ReservationState.confirm: "Confirmed",
    ReservationState.done: "Done",
    ReservationState.cancel: "Cancelled",
}

ALERT_STATE_LABELS: dict[Any, str] = {
    AlertState.new: "New",
    AlertState.notified: "Notified",
    AlertState.acknowledged: "Acknowledged",
    AlertState.resolved: "Resolved",
}


def _state_label(state: Any) -> str:
    return f"'{RESERVATION_STATE_LABELS.get(state, getattr(state, 'value', state))}'"


# ---------------------------------------------------------------------------
# ERP-502 / ERP-504 — sequence generation & availability (Sprint 1)
# ---------------------------------------------------------------------------


RESERVATION_PREFIX = "R/"


def _highest_reservation_no(db: Session, company_id: UUID) -> int:
    """The highest number among the company's "R/00418"-style reservation
    numbers: the ones brought over from the legacy system and the ones made here."""
    return (
        db.query(
            func.max(
                func.cast(func.substr(FacilityReservation.reservation_no, 3), Integer)
            )
        )
        .filter(
            FacilityReservation.company_id == company_id,
            FacilityReservation.reservation_no.op("~")(r"^R/[0-9]{1,9}$"),
        )
        .scalar()
        or 0
    )


def _next_reservation_no(db: Session, company_id: UUID) -> str:
    """The next reservation number, in the legacy system's format ("R/00427").

    It follows the highest number already used in the company, so after the
    migration brings the old reservations over, new ones carry on from where
    the old system stopped. The counter row is locked, so two reservations
    made at once never get the same number."""
    row = (
        db.query(FacilitySequence)
        .filter_by(company_id=company_id, sequence_code="RES")
        .with_for_update()
        .first()
    )
    if row is None:
        row = FacilitySequence(
            company_id=company_id, sequence_code="RES", sequence_number=0
        )
        db.add(row)
        db.flush()
        row = db.query(FacilitySequence).filter_by(id=row.id).with_for_update().one()
    row.sequence_number = (
        max(row.sequence_number, _highest_reservation_no(db, company_id)) + 1
    )
    db.flush()
    return f"{RESERVATION_PREFIX}{row.sequence_number:05d}"


def get_room_availability(
    db: Session,
    *,
    company_id: UUID,
    room_ids: list[UUID],
    date_from: date_type,
    date_to: date_type,
    exclude_reservation_id: UUID | None = None,
) -> dict[UUID, list[FacilityReservationLine]]:
    """Per room_id, the FacilityReservationLine rows overlapping [date_from, date_to)
    using half-open interval logic. Excludes lines on cancel-state reservations and,
    if given, lines belonging to exclude_reservation_id (the reservation being edited).
    Every id in room_ids is present in the result, with an empty list if no conflict.
    """
    availability: dict[UUID, list[FacilityReservationLine]] = {
        room_id: [] for room_id in room_ids
    }
    if not room_ids:
        return availability

    query = (
        db.query(FacilityReservationLine)
        .join(
            FacilityReservation,
            FacilityReservationLine.reservation_id == FacilityReservation.id,
        )
        .filter(
            FacilityReservationLine.company_id == company_id,
            FacilityReservationLine.room_id.in_(room_ids),
            FacilityReservation.state != ReservationState.cancel,
            FacilityReservation.is_active.is_(True),
            FacilityReservationLine.check_in < date_to,
            FacilityReservationLine.check_out > date_from,
        )
    )
    if exclude_reservation_id is not None:
        query = query.filter(
            FacilityReservationLine.reservation_id != exclude_reservation_id
        )

    for line in query.all():
        availability[line.room_id].append(line)

    return availability


def _effective_room_capacity(
    db: Session, *, room_id: UUID, species_id: UUID | None, company_id: UUID
) -> int:
    """The true capacity denominator for a room/species pair: a configured
    RoomSpeciesCapacity for this room+species if one exists, else the room's
    flat Room.capacity. Single source of truth for every occupancy-ratio
    display and for check_room_capacity's booking-time gate below."""
    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room not found")
    if species_id is not None:
        specific = (
            db.query(RoomSpeciesCapacity.capacity)
            .filter(
                RoomSpeciesCapacity.room_id == room_id,
                RoomSpeciesCapacity.species_id == species_id,
            )
            .scalar()
        )
        if specific is not None:
            return specific
    return room.capacity


def check_room_capacity(
    db: Session,
    *,
    company_id: UUID,
    room_id: UUID,
    requested_test_systems: int,
    species_id: UUID | None = None,
) -> bool:
    """Whether the room's effective capacity (species-specific if configured,
    else the room's flat capacity) covers the requested test-system headcount.
    Scoped to company_id so a bare room_id can't leak cross-tenant capacity info."""
    capacity = _effective_room_capacity(
        db, room_id=room_id, species_id=species_id, company_id=company_id
    )
    return capacity >= requested_test_systems


# ---------------------------------------------------------------------------
# Shared-room capacity
#
# A room is not booked exclusively: several reservations can share it on the
# same dates as long as their test systems fit. Per day, the room's capacity
# is set by the species housed in it -- a RoomSpeciesCapacity row for that
# species, else the flat Room.capacity -- and the room only counts as full
# when that day's remaining capacity reaches zero.
#
# Nothing here is stored: capacity is recomputed from the live per-day
# occupancy rows every time. That is what makes a species-specific capacity
# hold only "for the period the reservation is scheduled" -- once a booking
# is completed (its unused tail zeroed by _release_remaining_occupancy) or its
# checkout date passes, it contributes no species and no headcount, and the
# room falls back to its default capacity on its own.
# ---------------------------------------------------------------------------

# Draft is a sketch, not a hold on the room: only bookings that have reached
# tentative consume capacity. done stays in the set because a completed
# booking's past days really were occupied -- its unused future days are
# already zeroed by complete_reservation.
_CAPACITY_CONSUMING_STATES = (
    ReservationState.tentative,
    ReservationState.confirm,
    ReservationState.done,
)


class _RoomDayLoad(NamedTuple):
    used: int
    species_ids: frozenset[UUID | None]
    reservation_nos: tuple[str, ...]


_EMPTY_DAY_LOAD = _RoomDayLoad(used=0, species_ids=frozenset(), reservation_nos=())


def _species_capacities(
    db: Session, room_ids: set[UUID]
) -> dict[tuple[UUID, UUID], int]:
    """(room_id, species_id) -> configured species capacity, one IN() query."""
    if not room_ids:
        return {}
    return {
        (room_id, species_id): capacity
        for room_id, species_id, capacity in db.query(
            RoomSpeciesCapacity.room_id,
            RoomSpeciesCapacity.species_id,
            RoomSpeciesCapacity.capacity,
        ).filter(RoomSpeciesCapacity.room_id.in_(room_ids))
    }


def _day_capacity(
    room: Room,
    species_ids: set[UUID | None] | frozenset[UUID | None],
    species_caps: dict[tuple[UUID, UUID], int],
) -> tuple[int, UUID | None]:
    """The room's capacity on a day housing `species_ids`, and the species that
    set it (None when it is the room's own default).

    With one species in the room this is simply that species' capacity. With
    more than one, the strictest wins: a room whose dog capacity is 60 cannot
    take 100 animals just because a rat booking shares it."""
    best: tuple[int, UUID | None] = (room.capacity, None)
    first = True
    for species_id in species_ids:
        specific = (
            species_caps.get((room.id, species_id)) if species_id is not None else None
        )
        candidate = (
            (specific, species_id) if specific is not None else (room.capacity, None)
        )
        if first or candidate[0] < best[0]:
            best = candidate
            first = False
    return best


def _rooms_daily_load(
    db: Session,
    *,
    company_id: UUID,
    room_ids: set[UUID],
    date_from: date_type,
    date_to: date_type,
    exclude_reservation_id: UUID | None = None,
) -> dict[UUID, dict[date_type, _RoomDayLoad]]:
    """Per room, per day in [date_from, date_to): how many test systems the
    capacity-consuming bookings hold there, which species they are, and which
    reservations they belong to. Days with nothing booked are simply absent.

    Two queries regardless of room count: the overlapping lines, then their
    occupancy rows. A line with no occupancy row for a day (lines created
    outside create_reservation) counts its reservation's full headcount."""
    result: dict[UUID, dict[date_type, _RoomDayLoad]] = {rid: {} for rid in room_ids}
    if not room_ids or date_to <= date_from:
        return result

    query = (
        db.query(FacilityReservationLine, FacilityReservation)
        .join(
            FacilityReservation,
            FacilityReservationLine.reservation_id == FacilityReservation.id,
        )
        .filter(
            FacilityReservationLine.company_id == company_id,
            FacilityReservationLine.room_id.in_(room_ids),
            FacilityReservation.state.in_(_CAPACITY_CONSUMING_STATES),
            FacilityReservation.is_active.is_(True),
            FacilityReservationLine.check_in < date_to,
            FacilityReservationLine.check_out > date_from,
        )
    )
    if exclude_reservation_id is not None:
        query = query.filter(
            FacilityReservationLine.reservation_id != exclude_reservation_id
        )
    rows = query.all()
    if not rows:
        return result

    counts: dict[tuple[UUID, date_type], int] = {
        (line_id, d): count
        for line_id, d, count in db.query(
            FacilityReservationLineOccupancy.reservation_line_id,
            FacilityReservationLineOccupancy.date,
            FacilityReservationLineOccupancy.test_system_count,
        ).filter(
            FacilityReservationLineOccupancy.reservation_line_id.in_(
                [line.id for line, _ in rows]
            ),
            FacilityReservationLineOccupancy.date >= date_from,
            FacilityReservationLineOccupancy.date < date_to,
        )
    }

    for line, reservation in rows:
        by_day = result[line.room_id]
        for d in _date_range(
            max(line.check_in, date_from), min(line.check_out, date_to)
        ):
            count = counts.get((line.id, d), reservation.no_of_test_systems)
            if count <= 0:
                continue
            prev = by_day.get(d, _EMPTY_DAY_LOAD)
            by_day[d] = _RoomDayLoad(
                used=prev.used + count,
                species_ids=prev.species_ids | {reservation.species_id},
                reservation_nos=(*prev.reservation_nos, reservation.reservation_no),
            )
    return result


def _line_own_counts(
    db: Session, line: FacilityReservationLine, *, default: int
) -> dict[date_type, int]:
    """This line's own per-day headcount — its occupancy rows, falling back to
    the reservation total for any day without one."""
    rows = dict(
        db.query(
            FacilityReservationLineOccupancy.date,
            FacilityReservationLineOccupancy.test_system_count,
        ).filter(FacilityReservationLineOccupancy.reservation_line_id == line.id)
    )
    return {d: rows.get(d, default) for d in _date_range(line.check_in, line.check_out)}


def _capacity_basis_label(db: Session, species_id: UUID | None) -> str:
    if species_id is None:
        return "room default"
    return f"{_species_name(db, species_id) or 'species'} capacity"


def _assert_room_capacity(
    db: Session, reservation: FacilityReservation, *, company_id: UUID
) -> None:
    """Raise 409 when any of this reservation's rooms cannot fit its test
    systems on some day, given every other capacity-consuming booking already
    sharing that room. Replaces the old whole-room overlap rule: an overlap
    alone no longer blocks anything — only running out of space does.

    Callers must flush pending line/occupancy changes first (the session does
    not autoflush)."""
    room_ids = {line.room_id for line in reservation.lines}
    if not room_ids:
        return
    rooms = {
        room.id: room
        for room in db.query(Room).filter(
            Room.id.in_(room_ids), Room.company_id == company_id
        )
    }
    species_caps = _species_capacities(db, room_ids)
    for line in reservation.lines:
        room = rooms.get(line.room_id)
        if room is None or line.check_out <= line.check_in:
            continue
        load = _rooms_daily_load(
            db,
            company_id=company_id,
            room_ids={room.id},
            date_from=line.check_in,
            date_to=line.check_out,
            exclude_reservation_id=reservation.id,
        )[room.id]
        own = _line_own_counts(db, line, default=reservation.no_of_test_systems)
        for d, needed in own.items():
            if needed <= 0:
                continue
            day = load.get(d, _EMPTY_DAY_LOAD)
            capacity, basis = _day_capacity(
                room, day.species_ids | {reservation.species_id}, species_caps
            )
            remaining = max(capacity - day.used, 0)
            if needed <= remaining:
                continue
            booked_by = (
                f" by {', '.join(dict.fromkeys(day.reservation_nos))}"
                if day.reservation_nos
                else ""
            )
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=(
                    f"Room '{room.name}' does not have enough space on "
                    f"{d.isoformat()}: capacity is {capacity} "
                    f"({_capacity_basis_label(db, basis)}), {day.used} already "
                    f"booked{booked_by}, so {remaining} left — this reservation "
                    f"needs {needed}."
                ),
            )


def _refresh_room_status(
    db: Session,
    room_ids: set[UUID],
    *,
    company_id: UUID,
    today: date_type | None = None,
) -> None:
    """Room.status reads `occupied` only while the room is full today, and
    `available` otherwise — a partly-booked room can still take another
    reservation, so it must not look unavailable. A room under maintenance is
    left alone: that is a manual hold, not a capacity fact. Callers flush
    first (no autoflush)."""
    if not room_ids:
        return
    today = today or date_type.today()
    rooms = (
        db.query(Room)
        .filter(Room.id.in_(room_ids), Room.company_id == company_id)
        .all()
    )
    load = _rooms_daily_load(
        db,
        company_id=company_id,
        room_ids={r.id for r in rooms},
        date_from=today,
        date_to=today + timedelta(days=1),
    )
    species_caps = _species_capacities(db, {r.id for r in rooms})
    for room in rooms:
        if room.status == RoomStatus.maintenance:
            continue
        day = load[room.id].get(today, _EMPTY_DAY_LOAD)
        capacity, _ = _day_capacity(room, day.species_ids, species_caps)
        room.status = (
            RoomStatus.occupied
            if day.used > 0 and day.used >= capacity
            else RoomStatus.available
        )


def refresh_all_room_statuses(db: Session, *, today: date_type | None = None) -> int:
    """Daily sweep for the beat task: a booking that ends (or starts) on a
    date with no state transition still changes whether its room is full."""
    by_company: dict[UUID, set[UUID]] = {}
    for room_id, company_id in db.query(Room.id, Room.company_id).filter(
        Room.is_active.is_(True)
    ):
        by_company.setdefault(company_id, set()).add(room_id)
    for company_id, room_ids in by_company.items():
        _refresh_room_status(db, room_ids, company_id=company_id, today=today)
    db.commit()
    return sum(len(ids) for ids in by_company.values())


def get_room_availability_status(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
    exclude_reservation_id: UUID | None = None,
    species_id: UUID | None = None,
    test_systems: int | None = None,
) -> list[RoomAvailabilityItem]:
    """Every active room's spare capacity over [date_from, date_to), for the
    reservation form's room picker. A room is offered while it has space left
    on every day of the window — the tightest day decides — and, when the
    caller says how many test systems it needs, only if they fit. species_id
    lets the picker show the capacity that species would actually get."""
    if date_to <= date_from:
        date_to = date_from + timedelta(days=1)
    rooms = (
        db.query(Room)
        .filter(Room.company_id == company_id, Room.is_active.is_(True))
        .order_by(Room.name)
        .all()
    )
    room_ids = {r.id for r in rooms}
    load = _rooms_daily_load(
        db,
        company_id=company_id,
        room_ids=room_ids,
        date_from=date_from,
        date_to=date_to,
        exclude_reservation_id=exclude_reservation_id,
    )
    species_caps = _species_capacities(db, room_ids)
    days = _date_range(date_from, date_to)

    items: list[RoomAvailabilityItem] = []
    for room in rooms:
        tightest_capacity = None
        tightest_remaining = None
        peak_booked = 0
        for d in days:
            day = load[room.id].get(d, _EMPTY_DAY_LOAD)
            capacity, _ = _day_capacity(
                room, day.species_ids | {species_id}, species_caps
            )
            remaining = max(capacity - day.used, 0)
            peak_booked = max(peak_booked, day.used)
            if tightest_remaining is None or remaining < tightest_remaining:
                tightest_remaining = remaining
                tightest_capacity = capacity
        remaining = (
            tightest_remaining if tightest_remaining is not None else room.capacity
        )
        effective = (
            tightest_capacity if tightest_capacity is not None else room.capacity
        )
        needed = test_systems or 0
        items.append(
            RoomAvailabilityItem(
                room_id=room.id,
                room_name=room.name,
                capacity=room.capacity,
                effective_capacity=effective,
                booked=peak_booked,
                remaining_capacity=remaining,
                available=remaining > 0 and remaining >= needed,
            )
        )
    return items


def get_room_calendar_grid(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
    q: str | None = None,
) -> list[RoomGridRow]:
    """Per-room reservation lines overlapping the window, for ERP-525's room
    availability grid (rooms as rows, dates as columns). Distinct from
    get_room_availability_status(), which only answers "is this room free" —
    this returns the actual reservations so the grid can render/color/link
    each occupied stretch. One batched query, no N+1 across rooms."""
    from sqlalchemy.orm import joinedload

    rooms_query = db.query(Room).filter(
        Room.company_id == company_id, Room.is_active.is_(True)
    )
    search = ilike_any(q, Room.name)
    if search is not None:
        rooms_query = rooms_query.filter(search)
    rooms = rooms_query.order_by(Room.name).all()
    lines = (
        db.query(FacilityReservationLine)
        .join(
            FacilityReservation,
            FacilityReservationLine.reservation_id == FacilityReservation.id,
        )
        .options(
            joinedload(FacilityReservationLine.reservation).joinedload(
                FacilityReservation.partner
            )
        )
        .filter(
            FacilityReservationLine.company_id == company_id,
            FacilityReservation.state != ReservationState.cancel,
            FacilityReservation.is_active.is_(True),
            FacilityReservationLine.check_in < date_to,
            FacilityReservationLine.check_out > date_from,
        )
        .all()
    )
    by_room: dict[UUID, list[RoomGridReservationItem]] = {room.id: [] for room in rooms}
    for line in lines:
        if line.room_id not in by_room:
            continue
        reservation = line.reservation
        by_room[line.room_id].append(
            RoomGridReservationItem(
                reservation_id=reservation.id,
                reservation_no=reservation.reservation_no,
                partner_name=reservation.partner.name if reservation.partner else "",
                state=reservation.state,
                check_in=line.check_in,
                check_out=line.check_out,
            )
        )
    return [
        RoomGridRow(room_id=room.id, room_name=room.name, reservations=by_room[room.id])
        for room in rooms
    ]


# ---------------------------------------------------------------------------
# HR catalog reads — skills & species
# ---------------------------------------------------------------------------
#
# HR owns `hr_training_skills` and `hr_species` (HR → Training Setup). Facility
# reads them directly with company-scoped queries — never through HR's
# controllers or services, whose endpoints are gated on `require_training_
# config_*`, an HR-app permission a Facility Coordinator/Manager does not hold.
# Same cross-module read pattern as _check_leave_conflicts below.


def _list_hr_catalog(
    db: Session, model, *, company_id: UUID, search: str | None = None
) -> list:
    query = db.query(model.id, model.name).filter(model.company_id == company_id)
    condition = ilike_any(search, model.name)
    if condition is not None:
        query = query.filter(condition)
    return query.order_by(model.name).all()


def list_skills_for_dropdown(
    db: Session, *, company_id: UUID, search: str | None = None
) -> list[CatalogRef]:
    """Backs `GET /facility/skills` — the picker a Facility Manager uses to
    choose which HR skill a new task-type duration overlay attaches to."""
    from api.v1.hr.models import TrainingSkill

    return [
        CatalogRef(id=row_id, name=name)
        for row_id, name in _list_hr_catalog(
            db, TrainingSkill, company_id=company_id, search=search
        )
    ]


def list_species_for_dropdown(
    db: Session, *, company_id: UUID, search: str | None = None
) -> list[CatalogRef]:
    """Backs `GET /facility/species` — the reservation form's species picker."""
    from api.v1.hr.models import Species

    return [
        CatalogRef(id=row_id, name=name)
        for row_id, name in _list_hr_catalog(
            db, Species, company_id=company_id, search=search
        )
    ]


def _validate_species_id(db: Session, species_id: UUID | None, *, company_id: UUID):
    """Facility's own 422 for an unknown species — deliberately not HR's
    get_species(), which raises HR-flavoured errors for an HR-permissioned
    caller. Mirrors how room_id/task_type_id are validated in this module."""
    from api.v1.hr.models import Species

    if species_id is None:
        return
    exists = (
        db.query(Species.id)
        .filter(Species.id == species_id, Species.company_id == company_id)
        .first()
    )
    if exists is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unknown species_id for this company",
        )


def _species_name(db: Session, species_id: UUID | None) -> str | None:
    """The denormalized display name on ReservationResponse. Kept a single
    scalar read because only the detail response carries species —
    ReservationListItem has no species field, so there is no list to batch."""
    from api.v1.hr.models import Species

    if species_id is None:
        return None
    return db.query(Species.name).filter(Species.id == species_id).scalar()


def _validate_study_reference_id(
    db: Session, study_reference_id: UUID | None, *, company_id: UUID
):
    """Facility's own 422 for an unknown study — mirrors
    _validate_species_id above. Study Radar's Study is imported directly
    (this module's established cross-module pattern; see
    FacilityReservation.study_reference_id's own comment), never through an
    ORM relationship()."""
    from api.v1.study_radar.models import Study

    if study_reference_id is None:
        return
    exists = (
        db.query(Study.id)
        .filter(Study.id == study_reference_id, Study.company_id == company_id)
        .first()
    )
    if exists is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unknown study_reference_id for this company",
        )


def _study_title(db: Session, study_reference_id: UUID | None) -> str | None:
    """The denormalized display title on ReservationResponse. A single scalar
    read, same reasoning as _species_name above."""
    from api.v1.study_radar.models import Study

    if study_reference_id is None:
        return None
    return db.query(Study.title).filter(Study.id == study_reference_id).scalar()


def _partner_names_by_id(db: Session, partner_ids: set[UUID]) -> dict[UUID, str]:
    """Batched partner_id -> name, same shape as _user_names_by_id below —
    used to resolve a study's sponsor/client onto StudyLookupItem without an
    N+1 query per study in the picker's result list."""
    from api.v1.partners.models import Partner

    if not partner_ids:
        return {}
    return dict(
        db.query(Partner.id, Partner.name).filter(Partner.id.in_(partner_ids)).all()
    )


def search_studies_for_reservation(
    db: Session, *, company_id: UUID, q: str | None, partner_id: UUID | None = None
) -> list[StudyLookupItem]:
    """Study search for the reservation form's picker. Deliberately calls
    Study Radar's own list_studies() rather than hand-rolling a second query
    against Study, so the two modules' notion of "which studies match" never
    drifts apart. Gated by Facility's own `read` verb, not any Study Radar
    permission — see facility/controllers.py's endpoint for why.

    Also carries the sponsor/client/director/coordinator/technician id+name
    pairs the reservation form uses to auto-populate its own fields on
    selection (ERP-facility: study-linked reservations).

    `partner_id` narrows the list to that sponsor's studies — the form picks
    the sponsor first and only offers studies booked for it. A study counts
    as the partner's when it is either the study's sponsor or its client,
    the same fallback the form has always used to read a study's sponsor
    (many studies only have the client filled in). Filtered before the
    20-row cut so a partner's studies aren't crowded out by other sponsors'."""
    from api.v1.study_radar.services import studies as study_radar_studies

    studies = study_radar_studies.list_studies(db, company_id=company_id, q=q)
    if partner_id is not None:
        studies = [s for s in studies if partner_id in (s.sponsor_id, s.client_id)]
    studies = studies[:20]

    partner_ids = {
        pid for s in studies for pid in (s.sponsor_id, s.client_id) if pid is not None
    }
    user_ids = {
        uid
        for s in studies
        for uid in (s.study_director_id, s.study_coordinator_id, s.lead_technician_id)
        if uid is not None
    }
    partner_names = _partner_names_by_id(db, partner_ids)
    user_names = _user_names_by_id(db, user_ids)
    study_species = _study_species_by_study_id(
        db, company_id=company_id, study_ids={s.id for s in studies}
    )

    return [
        StudyLookupItem(
            id=s.id,
            study_number=s.study_number,
            title=s.title,
            sponsor_id=s.sponsor_id,
            sponsor_name=partner_names.get(s.sponsor_id) if s.sponsor_id else None,
            client_id=s.client_id,
            client_name=partner_names.get(s.client_id) if s.client_id else None,
            study_director_id=s.study_director_id,
            study_director_name=(
                user_names.get(s.study_director_id) if s.study_director_id else None
            ),
            study_coordinator_id=s.study_coordinator_id,
            study_coordinator_name=(
                user_names.get(s.study_coordinator_id)
                if s.study_coordinator_id
                else None
            ),
            lead_technician_id=s.lead_technician_id,
            lead_technician_name=(
                user_names.get(s.lead_technician_id) if s.lead_technician_id else None
            ),
            **study_species.get(s.id, {}),
        )
        for s in studies
    ]


def _study_species_by_study_id(
    db: Session, *, company_id: UUID, study_ids: set[UUID]
) -> dict[UUID, dict]:
    """Each study's species, translated into the HR species a reservation
    stores. Study Radar keeps species in its own reference list (sr_reference_
    value, domain "species" — what the study number is composed from), while
    reservations point at HR's hr_species; the two catalogs share no key, so
    they are matched by name, case-insensitively, on the reference value's
    label or code ("Dog"/"dog" -> HR "Dog"). No match leaves species_id None
    and the reservation form falls back to manual selection."""
    from api.v1.hr.models import Species
    from api.v1.study_radar.models import ReferenceValue, StudyDesign

    if not study_ids:
        return {}
    rows = (
        db.query(StudyDesign.study_id, ReferenceValue.label, ReferenceValue.code)
        .join(ReferenceValue, ReferenceValue.id == StudyDesign.species_id)
        .filter(StudyDesign.study_id.in_(study_ids))
        .all()
    )
    if not rows:
        return {}
    hr_by_name = {
        name.strip().lower(): (species_id, name)
        for species_id, name in db.query(Species.id, Species.name).filter(
            Species.company_id == company_id
        )
    }
    result: dict[UUID, dict] = {}
    for study_id, label, code in rows:
        match = hr_by_name.get((label or "").strip().lower()) or hr_by_name.get(
            (code or "").strip().lower()
        )
        result[study_id] = {
            "study_species_name": label,
            "species_id": match[0] if match else None,
            "species_name": match[1] if match else None,
        }
    return result


def _room_info_by_id(
    db: Session, room_ids: set[UUID]
) -> dict[UUID, tuple[str, UUID | None, str | None]]:
    """Batch-loads (room_name, room_type_id, room_type_name) for a reservation's
    own line room_ids — one query per response, not one per line."""
    if not room_ids:
        return {}
    rows = (
        db.query(Room.id, Room.name, Room.room_type_id, RoomType.name)
        .outerjoin(RoomType, RoomType.id == Room.room_type_id)
        .filter(Room.id.in_(room_ids))
        .all()
    )
    return {
        room_id: (room_name, room_type_id, room_type_name)
        for room_id, room_name, room_type_id, room_type_name in rows
    }


# ---------------------------------------------------------------------------
# Per-day occupancy tracking
#
# A line's check_in/check_out never change post-creation (no endpoint edits
# them — the only place reservation.lines is ever assigned is create_
# reservation), so occupancy only needs seeding once at creation; there is no
# reconciliation-on-edit case to handle.
# ---------------------------------------------------------------------------


def _date_range(check_in: date_type, check_out: date_type) -> list[date_type]:
    """Half-open [check_in, check_out) — the same interval convention used
    everywhere else in this module (e.g. _rooms_daily_load)."""
    return [check_in + timedelta(days=i) for i in range((check_out - check_in).days)]


def _seed_line_occupancy(
    db: Session, line: FacilityReservationLine, *, count: int
) -> None:
    for d in _date_range(line.check_in, line.check_out):
        db.add(
            FacilityReservationLineOccupancy(
                company_id=line.company_id,
                reservation_line_id=line.id,
                date=d,
                test_system_count=count,
            )
        )


def get_line_occupancy(
    db: Session, line_id: UUID, *, company_id: UUID
) -> list[LineOccupancyItem]:
    line = (
        db.query(FacilityReservationLine)
        .filter(
            FacilityReservationLine.id == line_id,
            FacilityReservationLine.company_id == company_id,
        )
        .first()
    )
    if line is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Reservation line not found"
        )
    return [
        LineOccupancyItem.model_validate(o)
        for o in db.query(FacilityReservationLineOccupancy)
        .filter(FacilityReservationLineOccupancy.reservation_line_id == line_id)
        .order_by(FacilityReservationLineOccupancy.date)
        .all()
    ]


def update_line_occupancy(
    db: Session, line_id: UUID, data: LineOccupancyUpdate, *, company_id: UUID
) -> list[LineOccupancyItem]:
    line = (
        db.query(FacilityReservationLine)
        .filter(
            FacilityReservationLine.id == line_id,
            FacilityReservationLine.company_id == company_id,
        )
        .first()
    )
    if line is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Reservation line not found"
        )
    # A done or cancelled reservation is closed: its day-by-day headcount is
    # part of the finished record and can't be rewritten (CB-27).
    if line.reservation.state in (ReservationState.done, ReservationState.cancel):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Occupancy can't be changed on a reservation that is "
                f"{_state_label(line.reservation.state)}"
            ),
        )
    valid_dates = set(_date_range(line.check_in, line.check_out))
    for entry in data.entries:
        if entry.date not in valid_dates:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"{entry.date} is outside this line's booked range "
                    f"({line.check_in} to {line.check_out})"
                ),
            )
    existing = {
        o.date: o
        for o in db.query(FacilityReservationLineOccupancy).filter(
            FacilityReservationLineOccupancy.reservation_line_id == line_id
        )
    }
    for entry in data.entries:
        row = existing.get(entry.date)
        if row is not None:
            row.test_system_count = entry.test_system_count
        else:
            db.add(
                FacilityReservationLineOccupancy(
                    company_id=company_id,
                    reservation_line_id=line_id,
                    date=entry.date,
                    test_system_count=entry.test_system_count,
                )
            )
    # Raising a day's headcount on a booking that already holds room space
    # must still fit alongside everyone else sharing the room that day.
    if line.reservation.state in _CAPACITY_CONSUMING_STATES:
        db.flush()
        _assert_room_capacity(db, line.reservation, company_id=company_id)
        _refresh_room_status(db, {line.room_id}, company_id=company_id)
    safe_commit(db)
    return get_line_occupancy(db, line_id, company_id=company_id)


def _occupancy_for_reservation_room_date(
    db: Session, *, reservation_id: UUID, room_id: UUID, date: date_type
) -> int | None:
    """The occupancy count for one specific (reservation, room, date) — what
    the reservation summary popover/modal needs for its "N = A/B" ratio."""
    return (
        db.query(FacilityReservationLineOccupancy.test_system_count)
        .join(
            FacilityReservationLine,
            FacilityReservationLine.id
            == FacilityReservationLineOccupancy.reservation_line_id,
        )
        .filter(
            FacilityReservationLine.reservation_id == reservation_id,
            FacilityReservationLine.room_id == room_id,
            FacilityReservationLineOccupancy.date == date,
        )
        .scalar()
    )


def _release_remaining_occupancy(
    db: Session, line: FacilityReservationLine, *, from_date: date_type
) -> None:
    """Zero out whatever occupancy remains on a line's unused tail — called
    when a reservation completes, possibly before its original checkout
    date, so the room reads as empty for the days that would otherwise still
    show the original booked headcount."""
    start = max(from_date, line.check_in)
    if start >= line.check_out:
        return
    existing = {
        o.date: o
        for o in db.query(FacilityReservationLineOccupancy).filter(
            FacilityReservationLineOccupancy.reservation_line_id == line.id,
            FacilityReservationLineOccupancy.date >= start,
        )
    }
    for d in _date_range(start, line.check_out):
        row = existing.get(d)
        if row is not None:
            row.test_system_count = 0
        else:
            db.add(
                FacilityReservationLineOccupancy(
                    company_id=line.company_id,
                    reservation_line_id=line.id,
                    date=d,
                    test_system_count=0,
                )
            )


def record_necropsy(
    db: Session,
    reservation_id: UUID,
    data: NecropsyCreate,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> NecropsyResponse:
    """Record one removal event and immediately reduce this reservation's
    occupancy for every date from data.date through checkout — this is the
    mechanism that frees up capacity. Necropsies must be entered in date
    order so the forward-only reduction chain stays consistent (a later
    necropsy's "currently remaining" read already reflects every earlier
    one)."""
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)

    if reservation.state in (ReservationState.done, ReservationState.cancel):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Cannot record a necropsy on a {_state_label(reservation.state)} reservation",
        )

    # A necropsy records animals already removed — it can't be dated ahead
    # of today in the company's time zone (CB-02).
    check_not_future(
        data.date,
        today=company_today(db, company_id),
        label="Necropsy date",
        field="date",
    )
    if not (reservation.checkin_date <= data.date < reservation.checkout_date):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"{data.date} is outside this reservation's booked range "
                f"({reservation.checkin_date} to {reservation.checkout_date})"
            ),
        )

    latest = (
        db.query(FacilityNecropsyRecord.date)
        .filter(FacilityNecropsyRecord.reservation_id == reservation_id)
        .order_by(FacilityNecropsyRecord.date.desc())
        .first()
    )
    if latest is not None and data.date < latest[0]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"{data.date} is earlier than the most recently recorded "
                f"necropsy ({latest[0]}) for this reservation"
            ),
        )

    for line in reservation.lines:
        remaining = _occupancy_for_reservation_room_date(
            db, reservation_id=reservation_id, room_id=line.room_id, date=data.date
        )
        if remaining is None:
            remaining = reservation.no_of_test_systems
        if data.count_removed > remaining:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Cannot remove {data.count_removed} test systems — only "
                    f"{remaining} remaining on {data.date}"
                ),
            )
        existing = {
            o.date: o
            for o in db.query(FacilityReservationLineOccupancy).filter(
                FacilityReservationLineOccupancy.reservation_line_id == line.id,
                FacilityReservationLineOccupancy.date >= data.date,
            )
        }
        for d in _date_range(max(data.date, line.check_in), line.check_out):
            row = existing.get(d)
            if row is not None:
                row.test_system_count = max(
                    row.test_system_count - data.count_removed, 0
                )
            else:
                db.add(
                    FacilityReservationLineOccupancy(
                        company_id=company_id,
                        reservation_line_id=line.id,
                        date=d,
                        test_system_count=max(
                            reservation.no_of_test_systems - data.count_removed, 0
                        ),
                    )
                )

    necropsy = FacilityNecropsyRecord(
        company_id=company_id,
        reservation_id=reservation_id,
        date=data.date,
        group=data.group,
        sex=data.sex,
        count_removed=data.count_removed,
        recorded_by_user_id=current_user_id,
    )
    db.add(necropsy)
    db.flush()
    _refresh_room_status(
        db, {line.room_id for line in reservation.lines}, company_id=company_id
    )
    safe_commit(db)
    db.refresh(necropsy)

    names = _user_names_by_id(db, {current_user_id})
    return NecropsyResponse(
        id=necropsy.id,
        reservation_id=necropsy.reservation_id,
        date=necropsy.date,
        group=necropsy.group,
        sex=necropsy.sex,
        count_removed=necropsy.count_removed,
        recorded_by_user_id=necropsy.recorded_by_user_id,
        recorded_by_name=names.get(current_user_id),
        created_at=necropsy.created_at,
    )


def list_necropsies_for_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> list[NecropsyResponse]:
    _get_reservation_or_404(db, reservation_id, company_id=company_id)
    records = (
        db.query(FacilityNecropsyRecord)
        .filter(FacilityNecropsyRecord.reservation_id == reservation_id)
        .order_by(FacilityNecropsyRecord.date)
        .all()
    )
    user_ids = {
        r.recorded_by_user_id for r in records if r.recorded_by_user_id is not None
    }
    names = _user_names_by_id(db, user_ids)
    return [
        NecropsyResponse(
            id=r.id,
            reservation_id=r.reservation_id,
            date=r.date,
            group=r.group,
            sex=r.sex,
            count_removed=r.count_removed,
            recorded_by_user_id=r.recorded_by_user_id,
            recorded_by_name=(
                names.get(r.recorded_by_user_id) if r.recorded_by_user_id else None
            ),
            created_at=r.created_at,
        )
        for r in records
    ]


# ---------------------------------------------------------------------------
# ERP-505 — Reservation CRUD
# ---------------------------------------------------------------------------


def _get_reservation_or_404(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> FacilityReservation:
    reservation = (
        db.query(FacilityReservation)
        .filter(
            FacilityReservation.id == reservation_id,
            FacilityReservation.company_id == company_id,
        )
        .first()
    )
    if reservation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Reservation not found")
    return reservation


def _assert_reservation_schedulable(reservation: FacilityReservation) -> None:
    """New scheduled work (a Schedule Detail, Schedule Group, or Child Task)
    cannot be added to a reservation that's done or cancelled — there's no
    legitimate reason to schedule new work against a reservation that's
    already finished or been called off. Deliberately does NOT gate
    reassigning personnel on already-existing tasks — correcting who actually
    did previously-scheduled work is a separate, legitimate need."""
    if reservation.state in (ReservationState.done, ReservationState.cancel):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Cannot add scheduled work to a reservation that is "
                f"{_state_label(reservation.state)}"
            ),
        )


def _build_reservation_line_responses(
    db: Session, lines: list[FacilityReservationLine]
) -> list[ReservationLineResponse]:
    room_info = _room_info_by_id(db, {line.room_id for line in lines})
    responses = []
    for line in lines:
        room_name, room_type_id, room_type_name = room_info.get(
            line.room_id, ("", None, None)
        )
        responses.append(
            ReservationLineResponse(
                id=line.id,
                room_id=line.room_id,
                room_name=room_name,
                room_type_id=room_type_id,
                room_type_name=room_type_name,
                check_in=line.check_in,
                check_out=line.check_out,
                line_state=line.line_state,
            )
        )
    return responses


# The reservation fields whose requiredness `is_study_related` switches. A
# PATCH is re-validated against its merged final state only when it touches one
# of these (or the flag itself) — see update_reservation.
_STUDY_CONDITIONAL_FIELDS = frozenset(
    {
        "is_study_related",
        "partner_id",
        "study_number",
        "study_type",
        "none_study_number",
    }
)


def _validate_study_related_requirements(
    *,
    is_study_related: bool,
    partner_id: UUID | None,
    study_number: str | None,
    study_type: StudyType | None,
    none_study_number: str | None,
) -> None:
    """Legacy Odoo's `is_study` gate, as a pure function of the final field set.

    A study-related reservation must name its sponsor, study number and study
    type; a non-study-related one must instead carry `none_study_number` (its
    stand-in reference) and may leave the three study fields either way — no
    value is cleared implicitly, so a booking that stops being study-related
    keeps whatever sponsor it already had on record.

    Callers pass the values *about to be persisted*, not a request payload, so
    the same check covers POST and the merged result of a PATCH.
    """
    missing: list[str] = []
    if is_study_related:
        if partner_id is None:
            missing.append("partner_id")
        if not (study_number or "").strip():
            missing.append("study_number")
        if study_type is None:
            missing.append("study_type")
        if missing:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "A study-related reservation requires "
                    f"{', '.join(missing)} — supply "
                    f"{'them' if len(missing) > 1 else 'it'} or set "
                    "is_study_related to false"
                ),
            )
    elif not (none_study_number or "").strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "A reservation that is not study-related requires "
                "none_study_number as its reference"
            ),
        )


def _build_reservation_response(
    db: Session, reservation: FacilityReservation
) -> ReservationResponse:
    invoice_number: str | None = None
    invoice_status: str | None = None
    if reservation.invoice_id is not None:
        from api.v1.accounting.models import Invoice

        invoice = db.query(Invoice).filter(Invoice.id == reservation.invoice_id).first()
        if invoice is not None:
            invoice_number = invoice.number
            invoice_status = invoice.status.value

    return ReservationResponse(
        id=reservation.id,
        reservation_no=reservation.reservation_no,
        state=reservation.state,
        partner_id=reservation.partner_id,
        checkin_date=reservation.checkin_date,
        checkout_date=reservation.checkout_date,
        no_of_test_systems=reservation.no_of_test_systems,
        species_id=reservation.species_id,
        species_name=_species_name(db, reservation.species_id),
        study_reference_id=reservation.study_reference_id,
        study_title=_study_title(db, reservation.study_reference_id),
        is_study_related=reservation.is_study_related,
        study_number=reservation.study_number,
        none_study_number=reservation.none_study_number,
        study_type=reservation.study_type,
        study_director=reservation.study_director,
        coordinator=reservation.coordinator,
        lead_technician=reservation.lead_technician,
        route_sc_count=reservation.route_sc_count,
        route_iv_count=reservation.route_iv_count,
        route_po_count=reservation.route_po_count,
        notes=reservation.notes,
        is_active=reservation.is_active,
        invoice_id=reservation.invoice_id,
        invoice_number=invoice_number,
        invoice_status=invoice_status,
        calendar_event_id=reservation.calendar_event_id,
        created_at=reservation.created_at,
        lines=_build_reservation_line_responses(db, reservation.lines),
        service_links=[
            ReservationServiceLinkResponse.model_validate(link)
            for link in reservation.service_links
        ],
        color_schemes=[
            ColorSchemeResponse.model_validate(scheme)
            for scheme in reservation.color_schemes
        ],
    )


def _validate_new_reservation_rooms(
    db: Session, room_ids: list[UUID], *, company_id: UUID
) -> None:
    """Rooms booked onto a reservation must be this company's, and active — a
    deactivated room can't be used in a new booking (CB-27)."""
    wanted = set(room_ids)
    rooms = (
        db.query(Room).filter(Room.id.in_(wanted), Room.company_id == company_id).all()
    )
    if len(rooms) != len(wanted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room not found")
    inactive = sorted(str(room.name) for room in rooms if not room.is_active)
    if inactive:
        raise field_error(
            "room_ids",
            f"Room {', '.join(inactive)} is inactive and can't be booked.",
        )


def create_reservation(
    db: Session, data: ReservationCreate, *, company_id: UUID
) -> ReservationResponse:
    # Date order (header and each line) is enforced by ReservationCreate's
    # own validators, which file the message under the field (CB-01).
    _validate_new_reservation_rooms(
        db, [line.room_id for line in data.lines], company_id=company_id
    )
    _validate_species_id(db, data.species_id, company_id=company_id)
    _validate_study_reference_id(db, data.study_reference_id, company_id=company_id)
    _validate_study_related_requirements(
        is_study_related=data.is_study_related,
        partner_id=data.partner_id,
        study_number=data.study_number,
        study_type=data.study_type,
        none_study_number=data.none_study_number,
    )

    reservation = FacilityReservation(
        company_id=company_id,
        reservation_no=_next_reservation_no(db, company_id),
        partner_id=data.partner_id,
        checkin_date=data.checkin_date,
        checkout_date=data.checkout_date,
        no_of_test_systems=data.no_of_test_systems,
        species_id=data.species_id,
        state=ReservationState.draft,
        study_reference_id=data.study_reference_id,
        is_study_related=data.is_study_related,
        study_number=data.study_number,
        none_study_number=data.none_study_number,
        study_type=data.study_type,
        study_director=data.study_director,
        coordinator=data.coordinator,
        lead_technician=data.lead_technician,
        route_sc_count=data.route_sc_count,
        route_iv_count=data.route_iv_count,
        route_po_count=data.route_po_count,
        notes=data.notes,
        is_active=True,
    )
    reservation.lines = [
        FacilityReservationLine(
            company_id=company_id,
            room_id=line.room_id,
            check_in=line.check_in,
            check_out=line.check_out,
            line_state=LineState.unassigned,
        )
        for line in data.lines
    ]
    db.add(reservation)
    db.flush()
    for line in reservation.lines:
        _seed_line_occupancy(db, line, count=data.no_of_test_systems)
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


# Click-a-heading sort keys for the reservation list (`?sort=` / `?sort=-`).
# Text columns compare case-insensitively (SR-BUG-27).
def _reservation_sort_columns() -> dict:
    from api.v1.partners.models import Partner

    return {
        "reservation_no": func.lower(FacilityReservation.reservation_no),
        "partner_name": func.lower(Partner.name),
        "study_number": func.lower(FacilityReservation.study_number),
        "checkin_date": FacilityReservation.checkin_date,
        "checkout_date": FacilityReservation.checkout_date,
        "state": FacilityReservation.state,
    }


def list_reservations(
    db: Session, *, company_id: UUID, filter: ReservationFilter
) -> list[ReservationListItem]:
    from sqlalchemy.orm import joinedload

    from api.v1.partners.models import Partner

    query = (
        db.query(FacilityReservation)
        .outerjoin(Partner, Partner.id == FacilityReservation.partner_id)
        .options(joinedload(FacilityReservation.partner))
        .filter(
            FacilityReservation.company_id == company_id,
            FacilityReservation.is_active.is_(True),
        )
    )
    if filter.state is not None:
        query = query.filter(FacilityReservation.state == filter.state)
    if filter.partner_id is not None:
        query = query.filter(FacilityReservation.partner_id == filter.partner_id)
    if filter.date_from is not None:
        query = query.filter(FacilityReservation.checkout_date >= filter.date_from)
    if filter.date_to is not None:
        query = query.filter(FacilityReservation.checkin_date <= filter.date_to)
    if filter.room_id is not None:
        # EXISTS rather than JOIN + DISTINCT: a DISTINCT query can't ORDER BY
        # an expression (the sponsor-name sort) that isn't in its select list.
        query = query.filter(
            FacilityReservation.lines.any(
                FacilityReservationLine.room_id == filter.room_id
            )
        )
    search = ilike_any(
        filter.q,
        FacilityReservation.reservation_no,
        FacilityReservation.study_number,
        FacilityReservation.none_study_number,
        FacilityReservation.study_director,
        FacilityReservation.coordinator,
        FacilityReservation.lead_technician,
        Partner.name,
    )
    if search is not None:
        room_match = ilike_any(filter.q, Room.name)
        query = query.filter(
            or_(
                search,
                FacilityReservation.lines.any(
                    FacilityReservationLine.room.has(room_match)
                ),
            )
        )
    reservations = apply_sort(
        query,
        filter.sort,
        _reservation_sort_columns(),
        default=FacilityReservation.checkin_date.desc(),
        tiebreak=FacilityReservation.id,
    ).all()
    return [
        ReservationListItem(
            id=r.id,
            reservation_no=r.reservation_no,
            state=r.state,
            partner_id=r.partner_id,
            partner_name=r.partner.name if r.partner else "",
            checkin_date=r.checkin_date,
            checkout_date=r.checkout_date,
            is_active=r.is_active,
            study_number=r.study_number,
        )
        for r in reservations
    ]


def get_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    return _build_reservation_response(db, reservation)


def _assert_no_scheduled_work_outside_range(
    db: Session,
    reservation: FacilityReservation,
    *,
    new_checkin: date_type,
    new_checkout: date_type,
) -> None:
    """Reject a date-range edit that would strand already-created work.

    Narrowing (or moving) a reservation's window can leave occurrences that
    were materialized under the old dates sitting outside the new one. Per the
    epic's product decision the edit is *rejected outright* rather than
    silently trimmed or shifted: an occurrence already has assignees, calendar
    attendees and possibly a completion record on it, and none of that is safe
    for the header edit to quietly rewrite. The coordinator reschedules or
    removes the offending work first, then moves the dates.

    Both occurrence shapes are checked — FacilityTask (standalone tasks plus
    every schedule-pattern-generated occurrence, which carry their own
    scheduled_start/end) and FacilityChildTask (whose times live only on its
    calendar event, so they are read back through the join). The error names
    the single earliest offender; enumerating every conflict would bury it.
    """
    from api.v1.calendar.models import CalendarEvent

    window_start, window_end = _day_window(new_checkin, new_checkout)

    offenders: list[tuple[datetime, str, UUID]] = []

    task = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.company_id == reservation.company_id,
            FacilityTask.reservation_id == reservation.id,
            or_(
                FacilityTask.scheduled_start < window_start,
                FacilityTask.scheduled_end > window_end,
            ),
        )
        .order_by(FacilityTask.scheduled_start)
        .first()
    )
    if task is not None:
        offenders.append((task.scheduled_start, "task", task.task_type_id))

    child_row = (
        db.query(FacilityChildTask, CalendarEvent)
        .join(CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id)
        .join(
            FacilityScheduleDetail,
            FacilityChildTask.schedule_detail_id == FacilityScheduleDetail.id,
        )
        .filter(
            FacilityChildTask.company_id == reservation.company_id,
            FacilityScheduleDetail.reservation_id == reservation.id,
            CalendarEvent.is_cancelled.is_(False),
            or_(
                CalendarEvent.start_at < window_start,
                CalendarEvent.end_at > window_end,
            ),
        )
        .order_by(CalendarEvent.start_at)
        .first()
    )
    if child_row is not None:
        child_task, event = child_row
        offenders.append((event.start_at, "child task", child_task.task_type_id))

    if not offenders:
        return

    scheduled_at, kind, task_type_id = min(offenders, key=lambda row: row[0])
    name = _task_type_names_by_id(db, {task_type_id}).get(task_type_id, "")
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=(
            f"Cannot change this reservation's dates to "
            f"{new_checkin.isoformat()} to {new_checkout.isoformat()}: the "
            f"{kind} '{name}' is already scheduled for "
            f"{scheduled_at.date().isoformat()}, which falls outside the new "
            "range. Reschedule or remove that scheduled work first."
        ),
    )


def _check_reservation_dates(checkin: date_type, checkout: date_type) -> None:
    try:
        check_date_order(
            checkin,
            checkout,
            start_label="Check-in",
            end_label="Check-out",
            end_field="checkout_date",
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc


def update_reservation(
    db: Session,
    reservation_id: UUID,
    data: ReservationUpdate,
    *,
    company_id: UUID,
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    if reservation.state not in (ReservationState.draft, ReservationState.tentative):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Only draft or tentative reservations can be edited, "
                f"current state is {_state_label(reservation.state)}"
            ),
        )

    updates = data.model_dump(exclude_unset=True)
    effective_checkin = updates.get("checkin_date", reservation.checkin_date)
    effective_checkout = updates.get("checkout_date", reservation.checkout_date)
    # Compare the merged values: a PATCH that only moves check-in past the
    # stored check-out must be refused under the Check-out field (CB-01).
    _check_reservation_dates(effective_checkin, effective_checkout)
    # Only when the window actually moves — a PATCH that merely re-sends the
    # same dates (or touches unrelated fields) must not pay for, or be
    # rejected by, this scan.
    if effective_checkin != reservation.checkin_date or (
        effective_checkout != reservation.checkout_date
    ):
        _assert_no_scheduled_work_outside_range(
            db,
            reservation,
            new_checkin=effective_checkin,
            new_checkout=effective_checkout,
        )
    if "species_id" in updates:
        _validate_species_id(db, updates["species_id"], company_id=company_id)
    if "study_reference_id" in updates:
        _validate_study_reference_id(
            db, updates["study_reference_id"], company_id=company_id
        )
    # Validate the *merged* final state, not the raw patch: with
    # exclude_unset=True a payload of {"is_study_related": true} says nothing
    # about the study_type already on the row, and {"study_number": null} says
    # nothing about the flag. Only patches that touch one of these fields are
    # re-checked, so a reservation predating the toggle stays editable in every
    # unrelated respect (its notes, dates, personnel) instead of being locked
    # behind a validation error it cannot see the cause of.
    if _STUDY_CONDITIONAL_FIELDS & updates.keys():

        def _merged(field: str):
            return updates[field] if field in updates else getattr(reservation, field)

        _validate_study_related_requirements(
            is_study_related=_merged("is_study_related"),
            partner_id=_merged("partner_id"),
            study_number=_merged("study_number"),
            study_type=_merged("study_type"),
            none_study_number=_merged("none_study_number"),
        )

    room_ids = updates.pop("room_ids", None)
    previous_count = reservation.no_of_test_systems
    for field, value in updates.items():
        setattr(reservation, field, value)
    if reservation.no_of_test_systems != previous_count:
        _resync_seeded_occupancy(db, reservation, old_count=previous_count)
    if room_ids is not None:
        _replace_reservation_rooms(
            db, reservation, room_ids=room_ids, company_id=company_id
        )
    # A tentative booking already holds room space, so anything that changes
    # how much it needs (headcount, species, rooms) is re-checked against
    # whoever else shares those rooms.
    if reservation.state == ReservationState.tentative and (
        {"no_of_test_systems", "species_id"} & updates.keys() or room_ids is not None
    ):
        db.flush()
        _assert_room_capacity(db, reservation, company_id=company_id)
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def _resync_seeded_occupancy(
    db: Session, reservation: FacilityReservation, *, old_count: int
) -> None:
    """Carry a changed no_of_test_systems onto the per-day occupancy rows that
    still hold the old seeded value. Days someone edited by hand (or reduced
    via a necropsy) keep their own number. Without this, capacity checks would
    keep reading the headcount the reservation was created with."""
    line_ids = [line.id for line in reservation.lines]
    if not line_ids:
        return
    for row in db.query(FacilityReservationLineOccupancy).filter(
        FacilityReservationLineOccupancy.reservation_line_id.in_(line_ids),
        FacilityReservationLineOccupancy.test_system_count == old_count,
    ):
        row.test_system_count = reservation.no_of_test_systems


def _replace_reservation_rooms(
    db: Session,
    reservation: FacilityReservation,
    *,
    room_ids: list[UUID],
    company_id: UUID,
) -> None:
    """Make the reservation hold exactly `room_ids` (QA: rooms used to be
    fixed at creation even while the reservation was still a draft).

    Kept lines are left alone (their occupancy edits survive); new ones take
    the header window and the reservation's current state's line state. A room
    with scheduled tasks can't be dropped — the tasks are booked in it. For a
    tentative reservation update_reservation re-runs the capacity check
    set-tentative ran, since a newly added room hasn't been through it. Does
    not commit."""
    wanted = list(dict.fromkeys(room_ids))
    found = {
        room.id: room
        for room in db.query(Room).filter(
            Room.id.in_(wanted), Room.company_id == company_id
        )
    }
    missing = [rid for rid in wanted if rid not in found]
    if missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room not found")

    existing = {line.room_id: line for line in reservation.lines}
    inactive = sorted(
        str(room.name)
        for room_id, room in found.items()
        if room_id not in existing and not room.is_active
    )
    if inactive:
        raise field_error(
            "room_ids",
            f"Room {', '.join(inactive)} is inactive and can't be booked.",
        )
    for room_id, line in existing.items():
        if room_id in found:
            continue
        has_tasks = (
            db.query(FacilityTask.id)
            .filter(
                FacilityTask.reservation_id == reservation.id,
                FacilityTask.room_id == room_id,
            )
            .first()
        )
        if has_tasks is not None:
            room = db.query(Room).filter(Room.id == room_id).first()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=(
                    f"Room '{room.name if room else room_id}' has scheduled tasks "
                    "on this reservation and can't be removed. Move or delete "
                    "those tasks first."
                ),
            )
        reservation.lines.remove(line)
        db.delete(line)

    line_state = (
        LineState.tentative
        if reservation.state == ReservationState.tentative
        else LineState.unassigned
    )
    added: list[FacilityReservationLine] = []
    for room_id in wanted:
        if room_id in existing:
            continue
        line = FacilityReservationLine(
            company_id=company_id,
            room_id=room_id,
            check_in=reservation.checkin_date,
            check_out=reservation.checkout_date,
            line_state=line_state,
        )
        reservation.lines.append(line)
        added.append(line)
    db.flush()
    for line in added:
        _seed_line_occupancy(db, line, count=reservation.no_of_test_systems)


def _delete_reservation_record(
    db: Session,
    reservation: FacilityReservation,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> None:
    """Guard + audit note + cascade + hard delete, shared by the
    single-reservation delete endpoint and bulk_delete_reservations.
    Deliberately does not commit — callers own the commit boundary (one
    commit for a single reservation, per-item for bulk so one failure
    doesn't roll back the rest).

    An attached invoice blocks the delete outright — the reservation can
    still be cancelled instead, which leaves the invoice and its state
    machine intact. Chatter has no FK to the reservation (by design, so a
    delete never erases the record's history), so a final note is posted
    before the row is removed."""
    if reservation.invoice_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete reservation '{reservation.reservation_no}' — it "
                "has an invoice attached. Void or reassign the invoice first, "
                "or use Cancel Reservation instead of Delete."
            ),
        )
    from api.v1.chatter.schemas import MessageCreate, MessageType
    from api.v1.chatter.services import post_message

    post_message(
        db,
        res_model="facility.reservation",
        res_id=reservation.id,
        company_id=company_id,
        author_id=current_user_id,
        auto_follow=False,
        data=MessageCreate(
            body=f"Reservation {reservation.reservation_no} deleted.",
            message_type=MessageType.note,
            is_internal=True,
        ),
    )
    _cascade_cancel_reservation_events(
        db, reservation, company_id=company_id, actor_user_id=current_user_id
    )
    db.delete(reservation)


def delete_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> None:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    _delete_reservation_record(
        db, reservation, company_id=company_id, current_user_id=current_user_id
    )
    safe_commit(db)


def bulk_delete_reservations(
    db: Session,
    reservation_ids: list[UUID],
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> BulkDeleteResult:
    deleted_ids: list[UUID] = []
    failed: list[BulkDeleteFailure] = []
    for reservation_id in reservation_ids:
        try:
            reservation = _get_reservation_or_404(
                db, reservation_id, company_id=company_id
            )
            _delete_reservation_record(
                db, reservation, company_id=company_id, current_user_id=current_user_id
            )
            safe_commit(db)
            deleted_ids.append(reservation_id)
        except HTTPException as exc:
            db.rollback()
            reason = exc.detail if isinstance(exc.detail, str) else "Failed to delete"
            failed.append(BulkDeleteFailure(id=reservation_id, reason=reason))
    return BulkDeleteResult(deleted_ids=deleted_ids, failed=failed)


def _assert_services_editable(reservation: FacilityReservation) -> None:
    """Billable services are frozen once the reservation is invoiced (the
    invoice was built from them) or cancelled (CB-27). A done reservation that
    hasn't been invoiced yet stays editable, so a service that was forgotten
    can still be added before the invoice is generated."""
    if reservation.invoice_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Reservation {reservation.reservation_no} has been invoiced — "
                "its services can't be changed."
            ),
        )
    if reservation.state == ReservationState.cancel:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Reservation {reservation.reservation_no} is cancelled — "
                "its services can't be changed."
            ),
        )


def add_reservation_service(
    db: Session,
    reservation_id: UUID,
    data: ReservationServiceLinkCreate,
    *,
    company_id: UUID,
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    _assert_services_editable(reservation)
    service = _get_service_or_404(db, data.service_id, company_id=company_id)
    if not service.is_active:
        raise field_error(
            "service_id",
            f"Service '{service.name}' is inactive and can't be added.",
        )
    db.add(
        FacilityReservationServiceLink(
            company_id=company_id,
            reservation_id=reservation.id,
            service_id=service.id,
            quantity=data.quantity,
        )
    )
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def remove_reservation_service(
    db: Session,
    reservation_id: UUID,
    service_link_id: UUID,
    *,
    company_id: UUID,
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    _assert_services_editable(reservation)
    link = (
        db.query(FacilityReservationServiceLink)
        .filter(
            FacilityReservationServiceLink.id == service_link_id,
            FacilityReservationServiceLink.reservation_id == reservation.id,
            FacilityReservationServiceLink.company_id == company_id,
        )
        .first()
    )
    if link is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Reservation service link not found"
        )
    db.delete(link)
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


# ---------------------------------------------------------------------------
# Color Scheme — study number → colour (legacy parity)
# ---------------------------------------------------------------------------


def create_color_scheme(
    db: Session,
    reservation_id: UUID,
    data: ColorSchemeCreate,
    *,
    company_id: UUID,
) -> ReservationResponse:
    """Add a study-number → colour mapping under a reservation.

    Returns the whole reservation (like add_reservation_service) so the form
    gets the refreshed `color_schemes` list back in one round trip.
    """
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    study_number = data.study_number or reservation.study_number
    if not study_number:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "A study number is required for a colour scheme — set one on "
                "the reservation or supply study_number explicitly"
            ),
        )
    db.add(
        FacilityReservationColorScheme(
            company_id=company_id,
            reservation_id=reservation.id,
            study_number=study_number,
            color=data.color,
        )
    )
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def delete_color_scheme(
    db: Session,
    reservation_id: UUID,
    color_scheme_id: UUID,
    *,
    company_id: UUID,
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    scheme = (
        db.query(FacilityReservationColorScheme)
        .filter(
            FacilityReservationColorScheme.id == color_scheme_id,
            FacilityReservationColorScheme.reservation_id == reservation.id,
            FacilityReservationColorScheme.company_id == company_id,
        )
        .first()
    )
    if scheme is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Colour scheme not found")
    db.delete(scheme)
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def list_color_schemes_for_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> list[ColorSchemeResponse]:
    """The rows authored *against this reservation* — deliberately not "the
    colours that apply to this reservation's study", which is the by-text
    company-wide question _study_color_by_number answers."""
    _get_reservation_or_404(db, reservation_id, company_id=company_id)
    rows = (
        db.query(FacilityReservationColorScheme)
        .filter(
            FacilityReservationColorScheme.reservation_id == reservation_id,
            FacilityReservationColorScheme.company_id == company_id,
        )
        .order_by(FacilityReservationColorScheme.created_at)
        .all()
    )
    return [ColorSchemeResponse.model_validate(row) for row in rows]


def _study_color_by_number(
    db: Session, *, company_id: UUID, study_numbers: set[str]
) -> dict[str, str]:
    """study_number → hex colour, in one query for the whole set.

    Company-scoped and keyed on the study-number *text*, never on
    reservation_id — that is the legacy lookup shape
    FacilityReservationColorScheme documents, and it is what lets two
    reservations sharing a study number share its colour. Where several rows
    name the same study number (each reservation gets its own input), the
    oldest wins, so a colour does not flip as reservations are added.
    """
    if not study_numbers:
        return {}
    rows = (
        db.query(
            FacilityReservationColorScheme.study_number,
            FacilityReservationColorScheme.color,
        )
        .filter(
            FacilityReservationColorScheme.company_id == company_id,
            FacilityReservationColorScheme.study_number.in_(study_numbers),
        )
        .order_by(FacilityReservationColorScheme.created_at)
        .all()
    )
    colors: dict[str, str] = {}
    for study_number, color in rows:
        colors.setdefault(study_number, color)
    return colors


def _study_colors_by_reservation(
    db: Session, *, company_id: UUID, reservation_ids: set[UUID]
) -> dict[UUID, str]:
    """reservation_id → hex colour, for the Scheduled board's task blocks and
    the Today's Activity cards.

    A reservation's own colour wins: the colour row authored on *that*
    reservation for its study number, else its earliest colour row. Without
    this, two reservations on the same study both showed whichever colour was
    entered first anywhere (the company-wide by-study-number lookup), so a
    second reservation's own colour never appeared. The shared by-number
    colour is now only the fallback for a reservation that never set one.

    Three queries regardless of how many occurrences are rendered. Reservations
    with no colour of their own and no shared one are absent from the result.
    """
    if not reservation_ids:
        return {}
    study_number_by_reservation = {
        reservation_id: study_number
        for reservation_id, study_number in db.query(
            FacilityReservation.id, FacilityReservation.study_number
        ).filter(FacilityReservation.id.in_(reservation_ids))
    }

    own_matching: dict[UUID, str] = {}
    own_first: dict[UUID, str] = {}
    for reservation_id, study_number, color in (
        db.query(
            FacilityReservationColorScheme.reservation_id,
            FacilityReservationColorScheme.study_number,
            FacilityReservationColorScheme.color,
        )
        .filter(
            FacilityReservationColorScheme.company_id == company_id,
            FacilityReservationColorScheme.reservation_id.in_(reservation_ids),
        )
        .order_by(FacilityReservationColorScheme.created_at)
    ):
        own_first.setdefault(reservation_id, color)
        if study_number == study_number_by_reservation.get(reservation_id):
            own_matching.setdefault(reservation_id, color)

    needs_shared = {
        study_number
        for reservation_id, study_number in study_number_by_reservation.items()
        if study_number and reservation_id not in own_first
    }
    shared = _study_color_by_number(
        db, company_id=company_id, study_numbers=needs_shared
    )

    colors: dict[UUID, str] = {}
    for reservation_id, study_number in study_number_by_reservation.items():
        color = (
            own_matching.get(reservation_id)
            or own_first.get(reservation_id)
            or (shared.get(study_number) if study_number else None)
        )
        if color:
            colors[reservation_id] = color
    return colors


# ---------------------------------------------------------------------------
# ERP-506 — State Transitions & Room Overlap Enforcement
# ---------------------------------------------------------------------------


def set_tentative_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    if reservation.state != ReservationState.draft:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Only draft reservations can be set to tentative, current state "
                f"is {_state_label(reservation.state)}"
            ),
        )
    _assert_room_capacity(db, reservation, company_id=company_id)

    reservation.state = ReservationState.tentative
    for line in reservation.lines:
        line.line_state = LineState.tentative
    db.flush()
    _refresh_room_status(
        db, {line.room_id for line in reservation.lines}, company_id=company_id
    )

    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def _create_reservation_calendar_event(
    db: Session,
    reservation: FacilityReservation,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> None:
    """The reservation-window event, created once on confirm. All-day, exclusive
    end (per iCal/FullCalendar convention — Calendar itself has no all-day
    normalization of its own). allow_overtime=True since the confirming user is
    only the event's technical owner, not personally busy for the whole span —
    Facility's own room-capacity check (_assert_room_capacity) is the real
    conflict source of truth here, not Calendar's per-attendee check."""
    from datetime import datetime, time, timedelta

    from api.v1.calendar.services.events import create_event_for_record
    from api.v1.company.models import Company

    company = db.query(Company).filter(Company.id == company_id).first()
    company_tz = company.timezone if company and company.timezone else "UTC"
    partner_name = reservation.partner.name if reservation.partner else ""

    event = create_event_for_record(
        db,
        company_id=company_id,
        res_model="facility_reservation",
        res_id=reservation.id,
        title=f"{reservation.reservation_no} — {partner_name}",
        start_at=datetime.combine(reservation.checkin_date, time.min, tzinfo=UTC),
        end_at=datetime.combine(
            reservation.checkout_date + timedelta(days=1), time.min, tzinfo=UTC
        ),
        attendee_user_ids=[],
        owner_id=current_user_id,
        all_day=True,
        allow_overtime=True,
        timezone=company_tz,
    )
    reservation.calendar_event_id = event.id


def confirm_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    if reservation.state != ReservationState.tentative:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Only tentative reservations can be confirmed, current state is "
                f"{_state_label(reservation.state)}"
            ),
        )
    _assert_room_capacity(db, reservation, company_id=company_id)

    reservation.state = ReservationState.confirm
    for line in reservation.lines:
        line.line_state = LineState.assigned
    db.flush()
    _refresh_room_status(
        db, {line.room_id for line in reservation.lines}, company_id=company_id
    )

    _create_reservation_calendar_event(
        db, reservation, company_id=company_id, current_user_id=current_user_id
    )

    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def _cascade_cancel_reservation_events(
    db: Session,
    reservation: FacilityReservation,
    *,
    company_id: UUID,
    actor_user_id: UUID,
) -> None:
    """Best-effort soft-cancel of every CalendarEvent tied to this
    reservation — its own event, every materialized task occurrence, and
    every child-task event — not just the reservation's own top-level event.
    A failure cancelling one event (already cancelled, an ownership
    mismatch) never blocks the others or the caller's own state change.

    No pattern-specific branching is needed: the base/first event
    `generate_schedule_detail_calendar_events` creates for a schedule detail
    is itself one of that detail's materialized FacilityTask rows' own
    events, so walking every FacilityTask.calendar_event_id already covers
    every occurrence regardless of single/every_day/weekdays_only/custom."""
    from api.v1.calendar.schemas import RecurrenceUpdateMode
    from api.v1.calendar.services.events import delete_event

    event_ids: set[UUID] = set()
    if reservation.calendar_event_id is not None:
        event_ids.add(reservation.calendar_event_id)
    event_ids.update(
        event_id
        for (event_id,) in db.query(FacilityTask.calendar_event_id).filter(
            FacilityTask.reservation_id == reservation.id,
            FacilityTask.calendar_event_id.isnot(None),
        )
    )
    event_ids.update(
        event_id
        for (event_id,) in db.query(FacilityChildTask.calendar_event_id)
        .join(
            FacilityScheduleDetail,
            FacilityChildTask.schedule_detail_id == FacilityScheduleDetail.id,
        )
        .filter(
            FacilityScheduleDetail.reservation_id == reservation.id,
            FacilityChildTask.calendar_event_id.isnot(None),
        )
    )
    event_ids.update(
        event_id
        for (event_id,) in db.query(FacilityScheduleDetail.calendar_event_id).filter(
            FacilityScheduleDetail.reservation_id == reservation.id,
            FacilityScheduleDetail.calendar_event_id.isnot(None),
        )
    )

    for event_id in event_ids:
        try:
            delete_event(
                db,
                event_id,
                company_id=company_id,
                recurrence_update=RecurrenceUpdateMode.this_event,
                actor_user_id=actor_user_id,
            )
        except HTTPException:
            continue


def cancel_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    if reservation.state == ReservationState.cancel:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Reservation is already cancelled"
        )

    reservation.state = ReservationState.cancel
    for line in reservation.lines:
        line.line_state = LineState.unassigned
    db.flush()
    _refresh_room_status(
        db, {line.room_id for line in reservation.lines}, company_id=company_id
    )

    _cascade_cancel_reservation_events(
        db, reservation, company_id=company_id, actor_user_id=current_user_id
    )

    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def complete_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    if reservation.state != ReservationState.confirm:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Only confirmed reservations can be completed, current state is "
                f"{_state_label(reservation.state)}"
            ),
        )

    reservation.state = ReservationState.done
    today = date_type.today()
    for line in reservation.lines:
        _release_remaining_occupancy(db, line, from_date=today)
    db.flush()
    _refresh_room_status(
        db, {line.room_id for line in reservation.lines}, company_id=company_id
    )

    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


def set_draft_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> ReservationResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    if reservation.state != ReservationState.tentative:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Only tentative reservations can be reset to draft, current state "
                f"is {_state_label(reservation.state)}"
            ),
        )

    reservation.state = ReservationState.draft
    for line in reservation.lines:
        line.line_state = LineState.unassigned
    db.flush()
    _refresh_room_status(
        db, {line.room_id for line in reservation.lines}, company_id=company_id
    )

    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


# ---------------------------------------------------------------------------
# ERP-507 — Reservation → Invoice (Accounting Integration)
# ---------------------------------------------------------------------------


def generate_invoice_for_reservation(
    db: Session,
    reservation_id: UUID,
    data: ReservationInvoiceCreate,
    *,
    company_id: UUID,
) -> ReservationResponse:
    from api.v1.accounting.schemas import InvoiceCreate, InvoiceLineCreate
    from api.v1.accounting.services import create_invoice
    from api.v1.company.models import Company

    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    # A non-study-related reservation may have been booked with no sponsor, and
    # an invoice has to have a bill-to party — InvoiceCreate.partner_id below is
    # required, so this is the explicit 422 in place of a validation crash.
    if reservation.partner_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A sponsor is required to generate an invoice for this reservation.",
        )
    if reservation.state not in (ReservationState.confirm, ReservationState.done):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "Reservation must be confirmed or done before invoicing, current "
                f"state is {_state_label(reservation.state)}"
            ),
        )
    if reservation.invoice_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="An invoice already exists for this reservation",
        )
    if not reservation.lines:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot invoice a reservation with no lines",
        )

    invoice_lines: list[InvoiceLineCreate] = []
    for line in reservation.lines:
        room = (
            db.query(Room)
            .filter(Room.id == line.room_id, Room.company_id == company_id)
            .first()
        )
        nights = max((line.check_out - line.check_in).days, 1)
        rate = room.room_type.default_rate if room and room.room_type else None
        invoice_lines.append(
            InvoiceLineCreate(
                account_id=data.account_id,
                description=f"{room.name if room else 'Room'} — {nights} night(s)",
                quantity=Decimal(nights),
                price_unit=rate or Decimal("0"),
            )
        )
    for link in reservation.service_links:
        invoice_lines.append(
            InvoiceLineCreate(
                account_id=data.account_id,
                description=link.service.name,
                quantity=Decimal(link.quantity),
                price_unit=link.service.price or Decimal("0"),
            )
        )

    company = db.query(Company).filter(Company.id == company_id).first()
    invoice_data = InvoiceCreate(
        partner_id=reservation.partner_id,
        journal_id=data.journal_id,
        date=data.invoice_date,
        due_date=data.due_date,
        currency=(
            company.default_currency if company and company.default_currency else "USD"
        ),
        ref=reservation.reservation_no,
        lines=invoice_lines,
    )
    invoice = create_invoice(db, invoice_data, company_id=company_id)

    reservation.invoice_id = invoice.id
    safe_commit(db)
    db.refresh(reservation)
    return _build_reservation_response(db, reservation)


# ---------------------------------------------------------------------------
# ERP-508 — Room & Floor Admin CRUD
# ---------------------------------------------------------------------------


def _assert_name_free(
    db: Session,
    model,
    name: str | None,
    *,
    company_id: UUID,
    thing: str,
    exclude_id: Any = None,
) -> None:
    """Config names are unique per company ignoring case and extra spaces
    (CB-13) — "Room 1" and " room  1 " are the same room. Checked on create
    and on rename; inactive rows count too, so reactivating one can't create
    a duplicate."""
    if name is None:
        return
    if name_taken(
        db,
        model.name,
        name,
        scope=(model.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=model.id,
    ):
        raise field_error(
            "name",
            f"A {thing} named '{name}' already exists.",
            status.HTTP_409_CONFLICT,
        )


def _in_use_conflict(label: str, count: int, what: str) -> HTTPException:
    """The 409 for deleting a config record other records still point at
    (CB-28): says what uses it and offers deactivation instead."""
    noun = what if count == 1 else f"{what}s"
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail=(
            f"{label} is used by {count} {noun} and can't be deleted — "
            "deactivate it instead."
        ),
    )


def _get_floor_or_404(db: Session, floor_id: UUID, *, company_id: UUID) -> Floor:
    floor = (
        db.query(Floor)
        .filter(Floor.id == floor_id, Floor.company_id == company_id)
        .first()
    )
    if floor is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Floor not found")
    return floor


def create_floor(db: Session, data: FloorCreate, *, company_id: UUID) -> FloorResponse:
    _assert_name_free(db, Floor, data.name, company_id=company_id, thing="floor")
    floor = Floor(company_id=company_id, name=data.name, sequence=data.sequence)
    db.add(floor)
    safe_commit(db)
    db.refresh(floor)
    return FloorResponse.model_validate(floor)


def list_floors(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[Floor]:
    query = db.query(Floor).filter(Floor.company_id == company_id)
    if not include_inactive:
        query = query.filter(Floor.is_active.is_(True))
    search = ilike_any(q, Floor.name)
    if search is not None:
        query = query.filter(search)
    return query.order_by(Floor.sequence, func.lower(Floor.name), Floor.id).all()


def get_floor(db: Session, floor_id: UUID, *, company_id: UUID) -> FloorResponse:
    return FloorResponse.model_validate(
        _get_floor_or_404(db, floor_id, company_id=company_id)
    )


def update_floor(
    db: Session, floor_id: UUID, data: FloorUpdate, *, company_id: UUID
) -> FloorResponse:
    floor = _get_floor_or_404(db, floor_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True)
    _assert_name_free(
        db,
        Floor,
        updates.get("name"),
        company_id=company_id,
        thing="floor",
        exclude_id=floor.id,
    )
    for field, value in updates.items():
        setattr(floor, field, value)
    safe_commit(db)
    db.refresh(floor)
    return FloorResponse.model_validate(floor)


def delete_floor(db: Session, floor_id: UUID, *, company_id: UUID) -> None:
    floor = _get_floor_or_404(db, floor_id, company_id=company_id)
    room_count = (
        db.query(func.count(Room.id)).filter(Room.floor_id == floor.id).scalar()
    )
    if room_count:
        raise _in_use_conflict(f"Floor '{floor.name}'", room_count, "room")
    db.delete(floor)
    safe_commit(db)


def _get_room_type_or_404(
    db: Session, room_type_id: UUID, *, company_id: UUID
) -> RoomType:
    room_type = (
        db.query(RoomType)
        .filter(RoomType.id == room_type_id, RoomType.company_id == company_id)
        .first()
    )
    if room_type is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room type not found")
    return room_type


def create_room_type(
    db: Session, data: RoomTypeCreate, *, company_id: UUID
) -> RoomTypeResponse:
    _assert_name_free(db, RoomType, data.name, company_id=company_id, thing="room type")
    room_type = RoomType(
        company_id=company_id,
        name=data.name,
        description=data.description,
        default_rate=data.default_rate,
    )
    db.add(room_type)
    safe_commit(db)
    db.refresh(room_type)
    return RoomTypeResponse.model_validate(room_type)


def list_room_types(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[RoomType]:
    query = db.query(RoomType).filter(RoomType.company_id == company_id)
    if not include_inactive:
        query = query.filter(RoomType.is_active.is_(True))
    search = ilike_any(q, RoomType.name, RoomType.description)
    if search is not None:
        query = query.filter(search)
    return query.order_by(func.lower(RoomType.name), RoomType.id).all()


def get_room_type(
    db: Session, room_type_id: UUID, *, company_id: UUID
) -> RoomTypeResponse:
    return RoomTypeResponse.model_validate(
        _get_room_type_or_404(db, room_type_id, company_id=company_id)
    )


def update_room_type(
    db: Session, room_type_id: UUID, data: RoomTypeUpdate, *, company_id: UUID
) -> RoomTypeResponse:
    room_type = _get_room_type_or_404(db, room_type_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True)
    _assert_name_free(
        db,
        RoomType,
        updates.get("name"),
        company_id=company_id,
        thing="room type",
        exclude_id=room_type.id,
    )
    for field, value in updates.items():
        setattr(room_type, field, value)
    safe_commit(db)
    db.refresh(room_type)
    return RoomTypeResponse.model_validate(room_type)


def delete_room_type(db: Session, room_type_id: UUID, *, company_id: UUID) -> None:
    room_type = _get_room_type_or_404(db, room_type_id, company_id=company_id)
    room_count = (
        db.query(func.count(Room.id)).filter(Room.room_type_id == room_type.id).scalar()
    )
    if room_count:
        raise _in_use_conflict(f"Room type '{room_type.name}'", room_count, "room")
    db.delete(room_type)
    safe_commit(db)


def _get_amenity_or_404(db: Session, amenity_id: UUID, *, company_id: UUID) -> Amenity:
    amenity = (
        db.query(Amenity)
        .filter(Amenity.id == amenity_id, Amenity.company_id == company_id)
        .first()
    )
    if amenity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Amenity not found")
    return amenity


def create_amenity(
    db: Session, data: AmenityCreate, *, company_id: UUID
) -> AmenityResponse:
    _assert_name_free(db, Amenity, data.name, company_id=company_id, thing="amenity")
    amenity = Amenity(
        company_id=company_id, name=data.name, description=data.description
    )
    db.add(amenity)
    safe_commit(db)
    db.refresh(amenity)
    return AmenityResponse.model_validate(amenity)


def list_amenities(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[Amenity]:
    query = db.query(Amenity).filter(Amenity.company_id == company_id)
    if not include_inactive:
        query = query.filter(Amenity.is_active.is_(True))
    search = ilike_any(q, Amenity.name, Amenity.description)
    if search is not None:
        query = query.filter(search)
    return query.order_by(func.lower(Amenity.name), Amenity.id).all()


def get_amenity(db: Session, amenity_id: UUID, *, company_id: UUID) -> AmenityResponse:
    return AmenityResponse.model_validate(
        _get_amenity_or_404(db, amenity_id, company_id=company_id)
    )


def update_amenity(
    db: Session, amenity_id: UUID, data: AmenityUpdate, *, company_id: UUID
) -> AmenityResponse:
    amenity = _get_amenity_or_404(db, amenity_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True)
    _assert_name_free(
        db,
        Amenity,
        updates.get("name"),
        company_id=company_id,
        thing="amenity",
        exclude_id=amenity.id,
    )
    for field, value in updates.items():
        setattr(amenity, field, value)
    safe_commit(db)
    db.refresh(amenity)
    return AmenityResponse.model_validate(amenity)


def delete_amenity(db: Session, amenity_id: UUID, *, company_id: UUID) -> None:
    amenity = _get_amenity_or_404(db, amenity_id, company_id=company_id)
    # The room link cascades on delete, so without this check deleting an
    # amenity would silently strip it from every room that has it (CB-28).
    room_count = (
        db.query(func.count(RoomAmenityLink.id))
        .filter(RoomAmenityLink.amenity_id == amenity.id)
        .scalar()
    )
    if room_count:
        raise _in_use_conflict(f"Amenity '{amenity.name}'", room_count, "room")
    db.delete(amenity)
    safe_commit(db)


def _get_service_or_404(db: Session, service_id: UUID, *, company_id: UUID) -> Service:
    service = (
        db.query(Service)
        .filter(Service.id == service_id, Service.company_id == company_id)
        .first()
    )
    if service is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Service not found")
    return service


def create_service(
    db: Session, data: ServiceCreate, *, company_id: UUID
) -> ServiceResponse:
    _assert_name_free(db, Service, data.name, company_id=company_id, thing="service")
    service = Service(
        company_id=company_id,
        name=data.name,
        description=data.description,
        price=data.price,
        unit=data.unit,
    )
    db.add(service)
    safe_commit(db)
    db.refresh(service)
    return ServiceResponse.model_validate(service)


def list_services(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[Service]:
    query = db.query(Service).filter(Service.company_id == company_id)
    if not include_inactive:
        query = query.filter(Service.is_active.is_(True))
    search = ilike_any(q, Service.name, Service.description, Service.unit)
    if search is not None:
        query = query.filter(search)
    return query.order_by(func.lower(Service.name), Service.id).all()


def get_service(db: Session, service_id: UUID, *, company_id: UUID) -> ServiceResponse:
    return ServiceResponse.model_validate(
        _get_service_or_404(db, service_id, company_id=company_id)
    )


def update_service(
    db: Session, service_id: UUID, data: ServiceUpdate, *, company_id: UUID
) -> ServiceResponse:
    service = _get_service_or_404(db, service_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True)
    _assert_name_free(
        db,
        Service,
        updates.get("name"),
        company_id=company_id,
        thing="service",
        exclude_id=service.id,
    )
    for field, value in updates.items():
        setattr(service, field, value)
    safe_commit(db)
    db.refresh(service)
    return ServiceResponse.model_validate(service)


def delete_service(db: Session, service_id: UUID, *, company_id: UUID) -> None:
    service = _get_service_or_404(db, service_id, company_id=company_id)
    reservation_count = (
        db.query(
            func.count(func.distinct(FacilityReservationServiceLink.reservation_id))
        )
        .filter(FacilityReservationServiceLink.service_id == service.id)
        .scalar()
    )
    if reservation_count:
        raise _in_use_conflict(
            f"Service '{service.name}'", reservation_count, "reservation"
        )
    db.delete(service)
    safe_commit(db)


def _build_room_response(room: Room) -> RoomResponse:
    return RoomResponse(
        id=room.id,
        name=room.name,
        floor_id=room.floor_id,
        room_type_id=room.room_type_id,
        capacity=room.capacity,
        status=room.status,
        is_active=room.is_active,
        amenity_ids=[amenity.id for amenity in room.amenities],
    )


def _sync_room_amenities(
    db: Session, room: Room, amenity_ids: list[UUID], *, company_id: UUID
) -> None:
    db.query(RoomAmenityLink).filter(RoomAmenityLink.room_id == room.id).delete()
    for amenity_id in amenity_ids:
        db.add(
            RoomAmenityLink(
                company_id=company_id, room_id=room.id, amenity_id=amenity_id
            )
        )


def _get_room_or_404(db: Session, room_id: UUID, *, company_id: UUID) -> Room:
    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room not found")
    return room


def create_room(db: Session, data: RoomCreate, *, company_id: UUID) -> RoomResponse:
    _assert_name_free(db, Room, data.name, company_id=company_id, thing="room")
    room = Room(
        company_id=company_id,
        name=data.name,
        floor_id=data.floor_id,
        room_type_id=data.room_type_id,
        capacity=data.capacity,
    )
    db.add(room)
    db.flush()
    _sync_room_amenities(db, room, data.amenity_ids, company_id=company_id)
    safe_commit(db)
    db.refresh(room)
    return _build_room_response(room)


def list_rooms(
    db: Session, *, company_id: UUID, filter: RoomFilter
) -> list[RoomResponse]:
    query = db.query(Room).filter(Room.company_id == company_id)
    if filter.floor_id is not None:
        query = query.filter(Room.floor_id == filter.floor_id)
    if filter.room_type_id is not None:
        query = query.filter(Room.room_type_id == filter.room_type_id)
    if filter.status is not None:
        query = query.filter(Room.status == filter.status)
    if filter.amenity_id is not None:
        query = (
            query.join(RoomAmenityLink, RoomAmenityLink.room_id == Room.id)
            .filter(RoomAmenityLink.amenity_id == filter.amenity_id)
            .distinct()
        )
    search = ilike_any(filter.q, Room.name)
    if search is not None:
        query = query.filter(search)
    rooms = query.order_by(func.lower(Room.name), Room.id).all()
    return [_build_room_response(room) for room in rooms]


def get_room(db: Session, room_id: UUID, *, company_id: UUID) -> RoomResponse:
    return _build_room_response(_get_room_or_404(db, room_id, company_id=company_id))


def update_room(
    db: Session, room_id: UUID, data: RoomUpdate, *, company_id: UUID
) -> RoomResponse:
    room = _get_room_or_404(db, room_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True, exclude={"amenity_ids"})
    _assert_name_free(
        db,
        Room,
        updates.get("name"),
        company_id=company_id,
        thing="room",
        exclude_id=room.id,
    )
    for field, value in updates.items():
        setattr(room, field, value)
    if data.amenity_ids is not None:
        _sync_room_amenities(db, room, data.amenity_ids, company_id=company_id)
    safe_commit(db)
    db.refresh(room)
    return _build_room_response(room)


def delete_room(db: Session, room_id: UUID, *, company_id: UUID) -> None:
    room = _get_room_or_404(db, room_id, company_id=company_id)
    has_history = (
        db.query(FacilityReservationLine.id)
        .filter(FacilityReservationLine.room_id == room.id)
        .first()
        is not None
    )
    if has_history:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete room '{room.name}' — it has reservation history; "
                "deactivate it instead"
            ),
        )
    # The same for stock issued to it: the issue would lose which room it was for.
    from api.v1.inventory.consumption import issued_on

    reference = issued_on(db, room_id=room.id)
    if reference is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete room '{room.name}' — stock has been issued to it "
                f"({reference}); deactivate it instead"
            ),
        )
    # RoomConnection is real floor-plan data a user configured — not an
    # attribute of the room like its amenity links or per-species capacities
    # (both plain ON DELETE CASCADE composition, left alone) — so a
    # connection to another room blocks the delete instead of silently
    # vanishing with it.
    assert_not_referenced(
        db,
        "facility_rooms",
        room.id,
        label="This room",
        include_cascade=("facility_room_connections",),
    )
    db.delete(room)
    safe_commit(db)


# ---------------------------------------------------------------------------
# Per-species room capacity
# ---------------------------------------------------------------------------


def _build_room_species_capacity_response(
    db: Session, capacity: RoomSpeciesCapacity
) -> RoomSpeciesCapacityResponse:
    return RoomSpeciesCapacityResponse(
        id=capacity.id,
        room_id=capacity.room_id,
        species_id=capacity.species_id,
        species_name=_species_name(db, capacity.species_id) or "",
        capacity=capacity.capacity,
    )


def list_room_species_capacities(
    db: Session, room_id: UUID, *, company_id: UUID
) -> list[RoomSpeciesCapacityResponse]:
    _get_room_or_404(db, room_id, company_id=company_id)
    capacities = (
        db.query(RoomSpeciesCapacity)
        .filter(RoomSpeciesCapacity.room_id == room_id)
        .all()
    )
    return [_build_room_species_capacity_response(db, c) for c in capacities]


def create_room_species_capacity(
    db: Session,
    room_id: UUID,
    data: RoomSpeciesCapacityCreate,
    *,
    company_id: UUID,
) -> RoomSpeciesCapacityResponse:
    _get_room_or_404(db, room_id, company_id=company_id)
    _validate_species_id(db, data.species_id, company_id=company_id)
    existing = (
        db.query(RoomSpeciesCapacity.id)
        .filter(
            RoomSpeciesCapacity.room_id == room_id,
            RoomSpeciesCapacity.species_id == data.species_id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This room already has a capacity configured for that species",
        )
    capacity = RoomSpeciesCapacity(
        company_id=company_id,
        room_id=room_id,
        species_id=data.species_id,
        capacity=data.capacity,
    )
    db.add(capacity)
    safe_commit(db)
    db.refresh(capacity)
    return _build_room_species_capacity_response(db, capacity)


def _get_room_species_capacity_or_404(
    db: Session, room_id: UUID, capacity_id: UUID, *, company_id: UUID
) -> RoomSpeciesCapacity:
    capacity = (
        db.query(RoomSpeciesCapacity)
        .join(Room, Room.id == RoomSpeciesCapacity.room_id)
        .filter(
            RoomSpeciesCapacity.id == capacity_id,
            RoomSpeciesCapacity.room_id == room_id,
            Room.company_id == company_id,
        )
        .first()
    )
    if capacity is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Room species capacity not found"
        )
    return capacity


def update_room_species_capacity(
    db: Session,
    room_id: UUID,
    capacity_id: UUID,
    data: RoomSpeciesCapacityUpdate,
    *,
    company_id: UUID,
) -> RoomSpeciesCapacityResponse:
    capacity = _get_room_species_capacity_or_404(
        db, room_id, capacity_id, company_id=company_id
    )
    capacity.capacity = data.capacity
    safe_commit(db)
    db.refresh(capacity)
    return _build_room_species_capacity_response(db, capacity)


def delete_room_species_capacity(
    db: Session, room_id: UUID, capacity_id: UUID, *, company_id: UUID
) -> None:
    capacity = _get_room_species_capacity_or_404(
        db, room_id, capacity_id, company_id=company_id
    )
    db.delete(capacity)
    safe_commit(db)


# ---------------------------------------------------------------------------
# ERP-529 — Structured Floor Layout (Sprint 9)
# ---------------------------------------------------------------------------


def update_room_layout(
    db: Session, room_id: UUID, data: RoomLayoutUpdate, *, company_id: UUID
) -> RoomLayoutResponse:
    """Persist one room's floor-plan coordinates.

    Deliberately minimal: this is the target of the editor's debounced PATCH on
    every drag/resize, so it does a single row lookup and a single UPDATE — no
    amenity sync, no response rebuild, none of update_room()'s extra work."""
    room = _get_room_or_404(db, room_id, company_id=company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(room, field, value)
    safe_commit(db)
    db.refresh(room)
    return RoomLayoutResponse.model_validate(room)


def _normalize_connection_pair(room_a_id: UUID, room_b_id: UUID) -> tuple[UUID, UUID]:
    """Order the pair so the lexicographically smaller UUID is always room_a_id.

    A connection is undirected, but Postgres cannot express uniqueness over an
    unordered pair with a plain UNIQUE constraint. Normalizing here — rather
    than with a functional index over LEAST/GREATEST, which would need a text
    cast and would still let two orientations of the same edge be written from
    other code paths — makes `uq_facility_room_connection_pair` behave as a
    true unordered-pair constraint. Every write goes through this helper."""
    return (
        (room_a_id, room_b_id)
        if str(room_a_id) <= str(room_b_id)
        else (room_b_id, room_a_id)
    )


def create_room_connection(
    db: Session, data: RoomConnectionCreate, *, company_id: UUID
) -> RoomConnectionResponse:
    room_a_id, room_b_id = _normalize_connection_pair(data.room_a_id, data.room_b_id)
    # Both endpoints must be this tenant's rooms — _get_room_or_404 is the
    # company-scoping gate, not the FK.
    _get_room_or_404(db, room_a_id, company_id=company_id)
    _get_room_or_404(db, room_b_id, company_id=company_id)

    existing = (
        db.query(RoomConnection)
        .filter(
            RoomConnection.company_id == company_id,
            RoomConnection.room_a_id == room_a_id,
            RoomConnection.room_b_id == room_b_id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="These two rooms are already connected",
        )

    connection = RoomConnection(
        company_id=company_id,
        room_a_id=room_a_id,
        room_b_id=room_b_id,
        connection_type=data.connection_type,
    )
    db.add(connection)
    safe_commit(db)
    db.refresh(connection)
    return RoomConnectionResponse.model_validate(connection)


def delete_room_connection(
    db: Session, connection_id: UUID, *, company_id: UUID
) -> None:
    connection = (
        db.query(RoomConnection)
        .filter(
            RoomConnection.id == connection_id,
            RoomConnection.company_id == company_id,
        )
        .first()
    )
    if connection is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Connection not found")
    db.delete(connection)
    safe_commit(db)


def get_floor_layout(
    db: Session, floor_id: UUID, *, company_id: UUID
) -> FloorLayoutResponse:
    """The whole floor plan in one call (ERP-529): one query for the floor's
    rooms, one for the connections among them. The query count is constant —
    it does not grow with the number of rooms or connections."""
    floor = _get_floor_or_404(db, floor_id, company_id=company_id)

    rooms = (
        db.query(Room)
        .filter(Room.company_id == company_id, Room.floor_id == floor.id)
        .order_by(Room.name)
        .all()
    )
    room_ids = [room.id for room in rooms]

    connections: list[RoomConnection] = []
    if room_ids:
        # Both endpoints must be on this floor — a connection to a room the
        # caller isn't rendering has nothing to draw between.
        connections = (
            db.query(RoomConnection)
            .filter(
                RoomConnection.company_id == company_id,
                RoomConnection.room_a_id.in_(room_ids),
                RoomConnection.room_b_id.in_(room_ids),
            )
            .order_by(RoomConnection.created_at)
            .all()
        )

    return FloorLayoutResponse(
        floor_id=floor.id,
        floor_name=floor.name,
        rooms=[FloorLayoutRoom.model_validate(room) for room in rooms],
        connections=[
            RoomConnectionResponse.model_validate(connection)
            for connection in connections
        ],
    )


# ---------------------------------------------------------------------------
# ERP-510 — Facility Tasks
# ---------------------------------------------------------------------------


def _get_task_type_or_404(
    db: Session, task_type_id: UUID, *, company_id: UUID
) -> FacilityTaskType:
    task_type = (
        db.query(FacilityTaskType)
        .filter(
            FacilityTaskType.id == task_type_id,
            FacilityTaskType.company_id == company_id,
        )
        .first()
    )
    if task_type is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task type not found")
    return task_type


def _task_type_names_by_id(db: Session, task_type_ids: set[UUID]) -> dict[UUID, str]:
    """Display names for facility task types.

    FacilityTaskType is an overlay row with no name column of its own — the
    name lives in HR's `hr_training_skills`, so every display site resolves it
    through this join. One IN() query regardless of how many ids, the same rule
    _names_by_id follows for facility-owned lookups.
    """
    from api.v1.hr.models import TrainingSkill

    if not task_type_ids:
        return {}
    return {
        task_type_id: name
        for task_type_id, name in db.query(FacilityTaskType.id, TrainingSkill.name)
        .join(TrainingSkill, TrainingSkill.id == FacilityTaskType.skill_id)
        .filter(FacilityTaskType.id.in_(task_type_ids))
        .all()
    }


def _task_type_name(db: Session, task_type: FacilityTaskType) -> str:
    """Single-row convenience over _task_type_names_by_id, for the event-title
    and Chatter-note sites that already hold one loaded task type."""
    from api.v1.hr.models import TrainingSkill

    name = (
        db.query(TrainingSkill.name)
        .filter(TrainingSkill.id == task_type.skill_id)
        .scalar()
    )
    return name or ""


def _task_type_ids_in_use(db: Session, task_type_ids: set[UUID]) -> set[UUID]:
    """The subset of task_type_ids referenced by any task, schedule detail or
    child task — the rows whose display name history depends on their skill."""
    if not task_type_ids:
        return set()
    in_use: set[UUID] = set()
    for model in (FacilityTask, FacilityScheduleDetail, FacilityChildTask):
        in_use.update(
            row[0]
            for row in db.query(model.task_type_id)
            .filter(model.task_type_id.in_(task_type_ids))
            .distinct()
        )
    return in_use


def _build_task_type_response(
    db: Session, task_type: FacilityTaskType
) -> TaskTypeResponse:
    return TaskTypeResponse(
        id=task_type.id,
        skill_id=task_type.skill_id,
        skill_name=_task_type_name(db, task_type),
        default_duration_minutes=task_type.default_duration_minutes,
        is_active=task_type.is_active,
        in_use=bool(_task_type_ids_in_use(db, {task_type.id})),
    )


def create_task_type(
    db: Session, data: TaskTypeCreate, *, company_id: UUID
) -> TaskTypeResponse:
    """Attach a duration overlay to an existing HR training skill.

    The skill is validated with a plain company-scoped query rather than HR's
    own get_training_skill() — a Facility Manager holds no HR permission, and
    calling through HR's service layer would surface HR-flavoured errors for a
    facility-owned failure.
    """
    from api.v1.hr.models import TrainingSkill

    skill = (
        db.query(TrainingSkill)
        .filter(
            TrainingSkill.id == data.skill_id,
            TrainingSkill.company_id == company_id,
        )
        .first()
    )
    if skill is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Training skill not found"
        )

    existing = (
        db.query(FacilityTaskType)
        .filter(
            FacilityTaskType.company_id == company_id,
            FacilityTaskType.skill_id == data.skill_id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Skill '{skill.name}' already has a facility task type",
        )

    task_type = FacilityTaskType(
        company_id=company_id,
        skill_id=skill.id,
        default_duration_minutes=data.default_duration_minutes,
    )
    db.add(task_type)
    safe_commit(db)
    db.refresh(task_type)
    return _build_task_type_response(db, task_type)


def list_task_types(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[TaskTypeResponse]:
    from api.v1.hr.models import TrainingSkill

    query = (
        db.query(FacilityTaskType, TrainingSkill.name)
        .join(TrainingSkill, TrainingSkill.id == FacilityTaskType.skill_id)
        .filter(FacilityTaskType.company_id == company_id)
    )
    if not include_inactive:
        query = query.filter(FacilityTaskType.is_active.is_(True))
    search = ilike_any(q, TrainingSkill.name)
    if search is not None:
        query = query.filter(search)
    rows = query.order_by(func.lower(TrainingSkill.name), FacilityTaskType.id).all()
    in_use = _task_type_ids_in_use(db, {task_type.id for task_type, _ in rows})
    return [
        TaskTypeResponse(
            id=task_type.id,
            skill_id=task_type.skill_id,
            skill_name=skill_name,
            default_duration_minutes=task_type.default_duration_minutes,
            is_active=task_type.is_active,
            in_use=task_type.id in in_use,
        )
        for task_type, skill_name in rows
    ]


def get_task_type(
    db: Session, task_type_id: UUID, *, company_id: UUID
) -> TaskTypeResponse:
    return _build_task_type_response(
        db, _get_task_type_or_404(db, task_type_id, company_id=company_id)
    )


def update_task_type(
    db: Session, task_type_id: UUID, data: TaskTypeUpdate, *, company_id: UUID
) -> TaskTypeResponse:
    from api.v1.hr.models import TrainingSkill

    task_type = _get_task_type_or_404(db, task_type_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True)
    new_skill_id = updates.pop("skill_id", None)
    if new_skill_id is not None and new_skill_id != task_type.skill_id:
        if _task_type_ids_in_use(db, {task_type.id}):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=(
                    "The training skill can't be changed once a task type is in "
                    "use: existing tasks and calendar events take their name from "
                    "it. Create a new task type for the other skill instead."
                ),
            )
        skill = (
            db.query(TrainingSkill)
            .filter(
                TrainingSkill.id == new_skill_id,
                TrainingSkill.company_id == company_id,
            )
            .first()
        )
        if skill is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail="Training skill not found"
            )
        taken = (
            db.query(FacilityTaskType.id)
            .filter(
                FacilityTaskType.company_id == company_id,
                FacilityTaskType.skill_id == new_skill_id,
                FacilityTaskType.id != task_type.id,
            )
            .first()
        )
        if taken is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"Skill '{skill.name}' already has a facility task type",
            )
        task_type.skill_id = new_skill_id
    for field, value in updates.items():
        setattr(task_type, field, value)
    safe_commit(db)
    db.refresh(task_type)
    return _build_task_type_response(db, task_type)


def delete_task_type(db: Session, task_type_id: UUID, *, company_id: UUID) -> None:
    task_type = _get_task_type_or_404(db, task_type_id, company_id=company_id)
    usage = []
    for model, what in (
        (FacilityTask, "task"),
        (FacilityScheduleDetail, "schedule detail"),
        (FacilityChildTask, "child task"),
    ):
        n = (
            db.query(func.count(model.id))
            .filter(model.task_type_id == task_type.id)
            .scalar()
        )
        if n:
            usage.append(f"{n} {what}{'' if n == 1 else 's'}")
    if usage:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Task type '{_task_type_name(db, task_type)}' is used by "
                f"{', '.join(usage)} and can't be deleted — deactivate it instead."
            ),
        )
    db.delete(task_type)
    safe_commit(db)


def _get_task_or_404(db: Session, task_id: UUID, *, company_id: UUID) -> FacilityTask:
    task = (
        db.query(FacilityTask)
        .filter(FacilityTask.id == task_id, FacilityTask.company_id == company_id)
        .first()
    )
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


def _reservation_study_team_description(reservation: FacilityReservation) -> str:
    """Denormalized study-team snapshot for a calendar event's description —
    the study number plus the free-text director/coordinator/lead technician
    fields captured on the reservation. These are plain snapshots, not user
    FKs (Kamilora has no Study module to source them from — see models.py), so
    embedding the text here is the only way they reach the calendar."""
    lines = [f"Reservation {reservation.reservation_no}"]
    if reservation.study_number:
        lines.append(f"Study {reservation.study_number}")
    if reservation.study_director:
        lines.append(f"Study Director: {reservation.study_director}")
    if reservation.coordinator:
        lines.append(f"Coordinator: {reservation.coordinator}")
    if reservation.lead_technician:
        lines.append(f"Lead Technician: {reservation.lead_technician}")
    return "\n".join(lines)


def _create_task_calendar_event(
    db: Session,
    task: FacilityTask,
    reservation: FacilityReservation,
    task_type: FacilityTaskType,
    room: Room,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> None:
    """A task's own event, distinct from the reservation-window event. Title
    and location embed the room name; description carries the study team
    snapshot (_reservation_study_team_description) — all denormalized plain
    text at creation time, not a live join — mirrors the legacy pattern of
    denormalizing room_name onto the event for fast display.
    No attendees are attached here beyond the organizer Calendar's
    create_event() always adds (the creating user): per-occurrence personnel
    are assigned afterwards through assign_task_personnel() (ERP-534), which
    writes real CalendarAttendee rows — never a facility-owned column, per the
    epic's architectural decision #6."""
    from api.v1.calendar.services.events import create_event_for_record

    event = create_event_for_record(
        db,
        company_id=company_id,
        res_model="facility_task",
        res_id=task.id,
        title=f"{_task_type_name(db, task_type)} — {room.name}",
        description=_reservation_study_team_description(reservation),
        location=room.name,
        start_at=task.scheduled_start,
        end_at=task.scheduled_end,
        attendee_user_ids=[],
        owner_id=current_user_id,
        all_day=False,
        allow_overtime=True,
    )
    task.calendar_event_id = event.id


def create_task(
    db: Session, data: TaskCreate, *, company_id: UUID, current_user_id: UUID
) -> TaskResponse:
    reservation = _get_reservation_or_404(
        db, data.reservation_id, company_id=company_id
    )
    task_type = _get_task_type_or_404(db, data.task_type_id, company_id=company_id)
    room = _get_room_or_404(db, data.room_id, company_id=company_id)

    task = FacilityTask(
        company_id=company_id,
        reservation_id=reservation.id,
        task_type_id=task_type.id,
        room_id=room.id,
        scheduled_start=data.scheduled_start,
        scheduled_end=data.scheduled_end,
        is_non_skilled=data.is_non_skilled,
    )
    db.add(task)
    db.flush()

    _create_task_calendar_event(
        db,
        task,
        reservation,
        task_type,
        room,
        company_id=company_id,
        current_user_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(task)
    return _build_task_response(db, task)


def get_task(db: Session, task_id: UUID, *, company_id: UUID) -> TaskResponse:
    return _build_task_response(
        db, _get_task_or_404(db, task_id, company_id=company_id)
    )


# ---------------------------------------------------------------------------
# ERP-511 — Facility Summary Endpoints for Calendar Popovers
# ---------------------------------------------------------------------------


def _build_reservation_summary(
    db: Session,
    reservation: FacilityReservation,
    *,
    room_id: UUID | None = None,
    occupancy_date: date_type | None = None,
) -> ReservationSummary:
    """A fast, single-purpose read for the calendar popover/modal —
    deliberately not _build_reservation_response, which does per-relationship
    lazy loads that would scale with the number of lines. Room names are
    fetched with one batched IN() query, not one query per line.

    occupancy_* fields are populated only when both room_id and
    occupancy_date are given (the calendar grid cell popover passes the
    clicked date; the room-window list passes each reservation's own
    checkin_date, since there is no single date to click there) — otherwise
    they're None, since "occupancy" is meaningless without a room and a
    date."""
    room_ids = [line.room_id for line in reservation.lines]
    rooms = db.query(Room).filter(Room.id.in_(room_ids)).all() if room_ids else []

    occupancy_count: int | None = None
    occupancy_capacity: int | None = None
    occupancy_others: int | None = None
    occupancy_remaining: int | None = None
    occupancy_capacity_basis: str | None = None
    if room_id is not None and occupancy_date is not None:
        occupancy_count = _occupancy_for_reservation_room_date(
            db, reservation_id=reservation.id, room_id=room_id, date=occupancy_date
        )
        room = next((r for r in rooms if r.id == room_id), None)
        if occupancy_count is not None and room is not None:
            # "N / capacity" alone read as ambiguous (whose N? which
            # capacity?), so the summary spells out this booking's share, what
            # everyone else holds in the room, and what is left.
            others = _rooms_daily_load(
                db,
                company_id=reservation.company_id,
                room_ids={room_id},
                date_from=occupancy_date,
                date_to=occupancy_date + timedelta(days=1),
                exclude_reservation_id=reservation.id,
            )[room_id].get(occupancy_date, _EMPTY_DAY_LOAD)
            holds_space = reservation.state in _CAPACITY_CONSUMING_STATES
            species_ids = set(others.species_ids)
            # This booking's species counts once it actually holds space —
            # or, in an otherwise empty room, to show what it would get.
            if (holds_space and occupancy_count > 0) or not species_ids:
                species_ids.add(reservation.species_id)
            capacity, basis = _day_capacity(
                room, species_ids, _species_capacities(db, {room_id})
            )
            occupancy_capacity = capacity
            occupancy_others = others.used
            occupancy_remaining = max(
                capacity - others.used - (occupancy_count if holds_space else 0), 0
            )
            occupancy_capacity_basis = _capacity_basis_label(db, basis)

    return ReservationSummary(
        id=reservation.id,
        reservation_no=reservation.reservation_no,
        partner_name=reservation.partner.name if reservation.partner else "",
        room_names=[room.name for room in rooms],
        study_number=reservation.study_number,
        state=reservation.state,
        checkin_date=reservation.checkin_date,
        checkout_date=reservation.checkout_date,
        species_id=reservation.species_id,
        species_name=_species_name(db, reservation.species_id),
        study_reference_id=reservation.study_reference_id,
        study_title=_study_title(db, reservation.study_reference_id),
        no_of_test_systems=reservation.no_of_test_systems,
        study_director=reservation.study_director,
        coordinator=reservation.coordinator,
        lead_technician=reservation.lead_technician,
        occupancy_date=occupancy_date if occupancy_count is not None else None,
        occupancy_count=occupancy_count,
        occupancy_capacity=occupancy_capacity if occupancy_count is not None else None,
        occupancy_others=occupancy_others,
        occupancy_remaining=occupancy_remaining,
        occupancy_capacity_basis=occupancy_capacity_basis,
    )


def get_reservation_summary(
    db: Session,
    reservation_id: UUID,
    *,
    company_id: UUID,
    room_id: UUID | None = None,
    occupancy_date: date_type | None = None,
) -> ReservationSummary:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    return _build_reservation_summary(
        db, reservation, room_id=room_id, occupancy_date=occupancy_date
    )


def get_room_reservations_for_window(
    db: Session,
    room_id: UUID,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
) -> RoomReservationsWindowResponse:
    """Every reservation touching this room within the given window (not
    all-time history) — for the grid's room-name click. Same half-open-
    interval/cancelled-excluded filtering as get_room_availability."""
    room = _get_room_or_404(db, room_id, company_id=company_id)
    reservations = (
        db.query(FacilityReservation)
        .join(
            FacilityReservationLine,
            FacilityReservationLine.reservation_id == FacilityReservation.id,
        )
        .filter(
            FacilityReservationLine.room_id == room_id,
            FacilityReservation.company_id == company_id,
            FacilityReservation.state != ReservationState.cancel,
            FacilityReservation.is_active.is_(True),
            FacilityReservationLine.check_in < date_to,
            FacilityReservationLine.check_out > date_from,
        )
        .order_by(FacilityReservationLine.check_in)
        .all()
    )
    return RoomReservationsWindowResponse(
        room_id=room.id,
        room_name=room.name,
        reservations=[
            _build_reservation_summary(
                db,
                reservation,
                room_id=room_id,
                occupancy_date=reservation.checkin_date,
            )
            for reservation in reservations
        ],
    )


def get_task_summary(db: Session, task_id: UUID, *, company_id: UUID) -> TaskSummary:
    task = _get_task_or_404(db, task_id, company_id=company_id)
    room = db.query(Room).filter(Room.id == task.room_id).first()
    reservation = (
        db.query(FacilityReservation)
        .filter(FacilityReservation.id == task.reservation_id)
        .first()
    )
    return TaskSummary(
        id=task.id,
        task_type_name=_task_type_names_by_id(db, {task.task_type_id}).get(
            task.task_type_id, ""
        ),
        room_name=room.name if room else "",
        reservation_no=reservation.reservation_no if reservation else "",
        scheduled_start=task.scheduled_start,
        scheduled_end=task.scheduled_end,
    )


# ---------------------------------------------------------------------------
# ERP-515 — daily/weekly hour caps now read from HR's Employee record
# (_employee_hour_caps_by_user_id, defined near _check_and_flag_hour_caps
# below) rather than a company-wide FacilityConfig singleton.
# ---------------------------------------------------------------------------


def _sum_clipped_hours(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    window_start: datetime,
    window_end: datetime,
) -> Decimal:
    """Sum of Calendar event durations for user_id overlapping the window,
    across all res_model sources (not just facility), clipped to the window
    boundary for events that only partially overlap it."""
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent, ShowAs

    events = (
        db.query(CalendarEvent)
        .join(CalendarAttendee, CalendarAttendee.event_id == CalendarEvent.id)
        .filter(
            CalendarEvent.company_id == company_id,
            CalendarAttendee.user_id == user_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.show_as == ShowAs.busy,
            CalendarEvent.start_at < window_end,
            CalendarEvent.end_at > window_start,
        )
        .all()
    )
    total = Decimal("0")
    for event in events:
        clipped_start = max(event.start_at, window_start)
        clipped_end = min(event.end_at, window_end)
        total += Decimal((clipped_end - clipped_start).total_seconds()) / Decimal(3600)
    return total


def get_daily_scheduled_hours(
    db: Session, *, company_id: UUID, user_id: UUID, date: date_type
) -> Decimal:
    window_start = datetime.combine(date, time.min, tzinfo=UTC)
    window_end = window_start + timedelta(days=1)
    return _sum_clipped_hours(
        db,
        company_id=company_id,
        user_id=user_id,
        window_start=window_start,
        window_end=window_end,
    )


def get_weekly_scheduled_hours(
    db: Session, *, company_id: UUID, user_id: UUID, week_start: date_type
) -> Decimal:
    monday = week_start - timedelta(days=week_start.weekday())
    window_start = datetime.combine(monday, time.min, tzinfo=UTC)
    window_end = window_start + timedelta(days=7)
    return _sum_clipped_hours(
        db,
        company_id=company_id,
        user_id=user_id,
        window_start=window_start,
        window_end=window_end,
    )


def _resolve_manager_user_id(
    db: Session, user_id: UUID, *, company_id: UUID
) -> UUID | None:
    """Two-hop lookup: user_id -> Employee -> Employee.manager_id -> manager
    Employee's own user_id. HR's Employee.manager_id points at another
    Employee row, not directly at a User, so there is no one-hop shortcut."""
    from api.v1.hr.models import Employee

    employee = (
        db.query(Employee)
        .filter(Employee.user_id == user_id, Employee.company_id == company_id)
        .first()
    )
    if employee is None or employee.manager_id is None:
        return None
    manager = db.query(Employee).filter(Employee.id == employee.manager_id).first()
    return manager.user_id if manager else None


def _facility_manager_user_ids(db: Session, company_id: UUID) -> set[UUID]:
    """Fallback recipients when an alert has no manager_user_id — every
    Facility Manager/Admin role holder in the company, per ERP-517's
    "logged, not silently dropped" fallback requirement."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    rows = (
        db.query(UserGroup.user_id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .join(User, User.id == UserGroup.user_id)
        .filter(
            SecurityGroup.app_name == "facility",
            SecurityGroup.name.in_(["Facility Manager", "Facility Admin"]),
            User.company_id == company_id,
        )
        .all()
    )
    return {r[0] for r in rows}


def notify_schedule_alert(
    db: Session, alert: FacilityEmployeeScheduleAlert, *, company_id: UUID
) -> None:
    """Dual-channel notification on alert creation, modeled directly on
    calendar/services/notifications.py's dispatch_alarm(): in-app via
    Synapse's publish_to_user, email via send_email_task.delay(), then a
    Chatter audit note (only when a triggering calendar_event_id exists —
    ERP-515's hour-cap check runs before any event exists for most Sprint 4
    call sites, so this is frequently skipped, which is expected)."""
    import logging

    from tasks.email import send_email_task

    from api.v1.chatter.models import Message, MessageType
    from api.v1.users.models import User
    from core.cache import publish_to_user
    from core.email_settings import FACILITY_SCHEDULE_ALERTS

    from .email_templates import schedule_alert_email

    recipient_ids = {alert.manager_user_id} if alert.manager_user_id else set()
    if not recipient_ids:
        recipient_ids = _facility_manager_user_ids(db, company_id)
        logging.getLogger(__name__).warning(
            "facility.schedule_alert no manager on record for user_id=%s "
            "(company_id=%s) — falling back to %d Facility Manager/Admin "
            "role holder(s)",
            alert.employee_user_id,
            company_id,
            len(recipient_ids),
        )

    employee_user = db.query(User).filter(User.id == alert.employee_user_id).first()
    employee_name = (
        employee_user.email if employee_user else str(alert.employee_user_id)
    )
    from api.v1.hr.models import Employee

    employee_record = (
        db.query(Employee)
        .filter(
            Employee.user_id == alert.employee_user_id,
            Employee.company_id == company_id,
        )
        .first()
    )
    if employee_record is not None:
        employee_name = f"{employee_record.first_name} {employee_record.last_name}"

    payload = {
        "alert_id": str(alert.id),
        "employee_user_id": str(alert.employee_user_id),
        "employee_name": employee_name,
        "alert_type": alert.alert_type.value,
        "scheduled_hours": float(alert.scheduled_hours),
        "max_hours": float(alert.max_hours),
    }
    email_body = schedule_alert_email(
        employee_name=employee_name,
        alert_type=alert.alert_type.value,
        scheduled_hours=alert.scheduled_hours,
        max_hours=alert.max_hours,
    )
    recipients = db.query(User).filter(User.id.in_(recipient_ids)).all()
    for recipient in recipients:
        publish_to_user(recipient.id, "facility_schedule_alert", payload)
        if recipient.email:
            send_email_task.delay(
                recipient.email,
                f"Over-scheduling alert: {employee_name}",
                email_body,
                category=FACILITY_SCHEDULE_ALERTS,
                company_id=str(company_id),
            )

    if alert.calendar_event_id is not None:
        db.add(
            Message(
                company_id=company_id,
                res_model="calendar_event",
                res_id=alert.calendar_event_id,
                author_id=None,
                message_type=MessageType.note,
                body=f"Over-scheduling alert created for {employee_name} ({alert.alert_type.value}).",
                is_internal=True,
            )
        )

    alert.state = AlertState.notified


def _flag_over_schedule(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    alert_type: str,
    scheduled_hours: Decimal,
    max_hours: Decimal,
    week_start_date: date_type,
) -> None:
    """Over-scheduling is tracked even when allow_overtime bypasses the 409 —
    creates a FacilityEmployeeScheduleAlert row and fires ERP-517's
    dual-channel notification, regardless of whether the caller ultimately
    proceeds with the assignment."""
    alert = FacilityEmployeeScheduleAlert(
        company_id=company_id,
        employee_user_id=user_id,
        manager_user_id=_resolve_manager_user_id(db, user_id, company_id=company_id),
        alert_type=AlertType(alert_type),
        scheduled_hours=scheduled_hours,
        max_hours=max_hours,
        week_start_date=week_start_date,
    )
    db.add(alert)
    db.flush()
    notify_schedule_alert(db, alert, company_id=company_id)


# ---------------------------------------------------------------------------
# ERP-516 — Employee Schedule Alerts: CRUD & State Transitions
# ---------------------------------------------------------------------------

_ALERT_VALID_TRANSITIONS = {
    AlertState.new: {AlertState.notified},
    AlertState.notified: {AlertState.acknowledged},
    AlertState.acknowledged: {AlertState.resolved},
}


def _get_alert_or_404(
    db: Session, alert_id: UUID, *, company_id: UUID
) -> FacilityEmployeeScheduleAlert:
    alert = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(
            FacilityEmployeeScheduleAlert.id == alert_id,
            FacilityEmployeeScheduleAlert.company_id == company_id,
        )
        .first()
    )
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Alert not found")
    return alert


def _employee_display_names_by_user_id(
    db: Session, user_ids: set[UUID], *, company_id: UUID
) -> dict[UUID, str]:
    """user_id -> display name, preferring HR's Employee first/last name —
    matching notify_schedule_alert's own convention — over _user_names_by_id's
    generic UserProfile.full_name-or-email fallback. An alert is always about
    someone's HR record, so that record's name is the more correct source
    whenever one exists; the generic fallback still covers a user with no
    Employee row (e.g. the manager-fallback path, which has none by design)."""
    if not user_ids:
        return {}
    names = _user_names_by_id(db, user_ids)
    from api.v1.hr.models import Employee

    for user_id, first_name, last_name in db.query(
        Employee.user_id, Employee.first_name, Employee.last_name
    ).filter(Employee.user_id.in_(user_ids), Employee.company_id == company_id):
        names[user_id] = f"{first_name} {last_name}"
    return names


def _build_alert_response(
    alert: FacilityEmployeeScheduleAlert, names: dict[UUID, str]
) -> AlertResponse:
    return AlertResponse(
        id=alert.id,
        employee_user_id=alert.employee_user_id,
        employee_name=names.get(alert.employee_user_id, str(alert.employee_user_id)),
        manager_user_id=alert.manager_user_id,
        manager_name=(
            names.get(alert.manager_user_id, str(alert.manager_user_id))
            if alert.manager_user_id
            else None
        ),
        calendar_event_id=alert.calendar_event_id,
        alert_type=alert.alert_type,
        scheduled_hours=alert.scheduled_hours,
        max_hours=alert.max_hours,
        week_start_date=alert.week_start_date,
        state=alert.state,
        created_at=alert.created_at,
    )


def list_alerts(
    db: Session,
    *,
    company_id: UUID,
    filter: AlertFilter,
    current_user_id: UUID,
) -> list[AlertResponse]:
    """A manager's alert inbox. Callers who don't hold the Facility
    Manager/Admin role only ever see alerts where they are manager_user_id,
    regardless of the manager_user_id query param — this is the enforcement
    point for ERP-516's "permission-gated to the alert's manager or Facility
    Manager/Admin" requirement on the list endpoint."""
    from .dependencies import _holds_facility_manager_role

    query = db.query(FacilityEmployeeScheduleAlert).filter(
        FacilityEmployeeScheduleAlert.company_id == company_id
    )
    if _holds_facility_manager_role(db, current_user_id):
        if filter.manager_user_id is not None:
            query = query.filter(
                FacilityEmployeeScheduleAlert.manager_user_id == filter.manager_user_id
            )
    else:
        query = query.filter(
            FacilityEmployeeScheduleAlert.manager_user_id == current_user_id
        )
    if filter.state is not None:
        query = query.filter(FacilityEmployeeScheduleAlert.state == filter.state)
    alerts = query.order_by(FacilityEmployeeScheduleAlert.created_at.desc()).all()

    names = _employee_display_names_by_user_id(
        db,
        {a.employee_user_id for a in alerts}
        | {a.manager_user_id for a in alerts if a.manager_user_id},
        company_id=company_id,
    )
    rows = [_build_alert_response(a, names) for a in alerts]
    # The names are resolved in Python (HR employee, else the user profile),
    # so the search runs here too — a plain substring test, which also means
    # "%" and "_" only ever match themselves (CB-15).
    needle = (filter.q or "").strip().casefold()
    if needle:
        rows = [
            row
            for row in rows
            if needle in row.employee_name.casefold()
            or needle in (row.manager_name or "").casefold()
        ]
    return rows


def get_alert(db: Session, alert_id: UUID, *, company_id: UUID) -> AlertResponse:
    alert = _get_alert_or_404(db, alert_id, company_id=company_id)
    names = _employee_display_names_by_user_id(
        db,
        {alert.employee_user_id}
        | ({alert.manager_user_id} if alert.manager_user_id else set()),
        company_id=company_id,
    )
    return _build_alert_response(alert, names)


def update_alert_state(
    db: Session, alert_id: UUID, new_state: AlertState, *, company_id: UUID
) -> AlertResponse:
    alert = _get_alert_or_404(db, alert_id, company_id=company_id)
    allowed = _ALERT_VALID_TRANSITIONS.get(alert.state, set())
    if new_state not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot move alert from {ALERT_STATE_LABELS[alert.state]} to "
                f"{ALERT_STATE_LABELS[new_state]}"
            ),
        )
    alert.state = new_state
    safe_commit(db)
    db.refresh(alert)
    names = _employee_display_names_by_user_id(
        db,
        {alert.employee_user_id}
        | ({alert.manager_user_id} if alert.manager_user_id else set()),
        company_id=company_id,
    )
    return _build_alert_response(alert, names)


# ---------------------------------------------------------------------------
# ERP-513 / ERP-514 — Schedule Details & Personnel Availability
# ---------------------------------------------------------------------------


def _check_leave_conflicts(
    db: Session,
    *,
    company_id: UUID,
    user_ids: list[UUID],
    start_at: datetime,
    end_at: datetime,
) -> None:
    from api.v1.hr.models import Employee
    from api.v1.hr.services import get_approved_leave_overlap

    leaves = get_approved_leave_overlap(
        db,
        company_id=company_id,
        employee_user_ids=user_ids,
        date_from=start_at.date(),
        date_to=end_at.date(),
    )
    if not leaves:
        return
    employees_by_id = {
        e.id: e
        for e in db.query(Employee).filter(
            Employee.id.in_({leave.employee_id for leave in leaves})
        )
    }
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "leave_conflict",
            "message": (
                "This time conflicts with approved leave for one or more assignees."
            ),
            "conflicts": [
                {
                    "user_id": (
                        str(employees_by_id[leave.employee_id].user_id)
                        if leave.employee_id in employees_by_id
                        and employees_by_id[leave.employee_id].user_id
                        else None
                    ),
                    # Same name the calendar_conflict rows carry, so the
                    # dialog can say *who* is on leave, not just that someone is.
                    "user_name": (
                        " ".join(
                            filter(
                                None,
                                [
                                    employees_by_id[leave.employee_id].preferred_name
                                    or employees_by_id[leave.employee_id].first_name,
                                    employees_by_id[leave.employee_id].last_name,
                                ],
                            )
                        )
                        if leave.employee_id in employees_by_id
                        else None
                    ),
                    "leave_id": str(leave.id),
                    "start_date": leave.start_date.isoformat(),
                    "end_date": leave.end_date.isoformat(),
                    "leave_type": leave.leave_type,
                }
                for leave in leaves
            ],
        },
    )


def _check_calendar_attendee_conflicts(
    db: Session,
    *,
    company_id: UUID,
    user_ids: list[UUID],
    start_at: datetime,
    end_at: datetime,
) -> None:
    """Calls Calendar's own check_attendee_conflicts() (never reimplemented) and
    formats the result to match Calendar's own 409 shape field-for-field, so the
    frontend's ConflictDialog.tsx can render either without new branching."""
    from api.v1.calendar.services.events import check_attendee_conflicts
    from api.v1.users.models import User

    conflicts = check_attendee_conflicts(
        db, company_id=company_id, user_ids=user_ids, start_at=start_at, end_at=end_at
    )
    if not conflicts:
        return
    users_by_id = {
        u.id: u
        for u in db.query(User).filter(User.id.in_({a.user_id for a, _ in conflicts}))
    }
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "calendar_conflict",
            "message": (
                "This time conflicts with an existing event for one or more attendees."
            ),
            "conflicts": [
                {
                    "user_id": str(a.user_id),
                    "user_email": (
                        users_by_id[a.user_id].email
                        if a.user_id in users_by_id
                        else None
                    ),
                    "user_name": (
                        _user_display_name(users_by_id[a.user_id])
                        if a.user_id in users_by_id
                        else None
                    ),
                    "event_id": str(e.id),
                    "event_title": e.title,
                    "start_at": e.start_at.isoformat(),
                    "end_at": e.end_at.isoformat(),
                }
                for a, e in conflicts
            ],
        },
    )


_DEFAULT_MAX_DAILY_HOURS = Decimal("8")
_DEFAULT_MAX_WEEKLY_HOURS = Decimal("40")


def _employee_hour_caps_by_user_id(
    db: Session, user_ids: set[UUID], *, company_id: UUID
) -> dict[UUID, tuple[Decimal, Decimal]]:
    """user_id -> (max_daily_hours, max_weekly_hours), read from HR's Employee
    record (default 8/40 — legacy parity with hr.employee.base). A user with
    no Employee row in this company (shouldn't normally happen for someone
    being scheduled, but Facility never assumes HR data exists) falls back to
    the same 8/40 default the Employee column itself carries."""
    from api.v1.hr.models import Employee

    rows = (
        db.query(Employee.user_id, Employee.max_daily_hours, Employee.max_weekly_hours)
        .filter(Employee.user_id.in_(user_ids), Employee.company_id == company_id)
        .all()
    )
    caps = {user_id: (daily, weekly) for user_id, daily, weekly in rows}
    return {
        user_id: caps.get(
            user_id, (_DEFAULT_MAX_DAILY_HOURS, _DEFAULT_MAX_WEEKLY_HOURS)
        )
        for user_id in user_ids
    }


def _check_and_flag_hour_caps(
    db: Session,
    *,
    company_id: UUID,
    user_ids: list[UUID],
    start_at: datetime,
    end_at: datetime,
    allow_overtime: bool,
) -> None:
    """Always evaluated (even when allow_overtime bypasses the leave/calendar
    checks) and always flags a breach via _flag_over_schedule — over-scheduling
    is tracked even when allowed. Only the 409 raise itself is bypassable.

    Note on persistence: the alert row is flushed (not committed) here, inside
    the same transaction as create_schedule_detail's eventual safe_commit. If
    this function goes on to raise 409 (allow_overtime=False), the whole
    request rolls back on session close and the alert never persists — which
    is correct, since no assignment actually happened to be "over-scheduled".
    Only the allow_overtime=True path, where the assignment is actually made,
    commits a real alert row."""
    caps = _employee_hour_caps_by_user_id(db, set(user_ids), company_id=company_id)
    duration_hours = Decimal((end_at - start_at).total_seconds()) / Decimal(3600)
    week_start = start_at.date() - timedelta(days=start_at.weekday())
    over_cap: list[dict] = []
    for user_id in user_ids:
        max_daily_hours, max_weekly_hours = caps[user_id]
        daily = (
            get_daily_scheduled_hours(
                db, company_id=company_id, user_id=user_id, date=start_at.date()
            )
            + duration_hours
        )
        weekly = (
            get_weekly_scheduled_hours(
                db, company_id=company_id, user_id=user_id, week_start=week_start
            )
            + duration_hours
        )
        if daily > max_daily_hours:
            _flag_over_schedule(
                db,
                company_id=company_id,
                user_id=user_id,
                alert_type="daily_exceeded",
                scheduled_hours=daily,
                max_hours=max_daily_hours,
                week_start_date=week_start,
            )
            over_cap.append(
                {
                    "user_id": str(user_id),
                    "cap": "daily",
                    "projected_hours": float(daily),
                    "max_hours": float(max_daily_hours),
                }
            )
        if weekly > max_weekly_hours:
            _flag_over_schedule(
                db,
                company_id=company_id,
                user_id=user_id,
                alert_type="weekly_exceeded",
                scheduled_hours=weekly,
                max_hours=max_weekly_hours,
                week_start_date=week_start,
            )
            over_cap.append(
                {
                    "user_id": str(user_id),
                    "cap": "weekly",
                    "projected_hours": float(weekly),
                    "max_hours": float(max_weekly_hours),
                }
            )
    if over_cap and not allow_overtime:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "hour_cap_exceeded",
                "message": (
                    "This assignment would push one or more assignees over their "
                    "daily or weekly scheduled-hours cap."
                ),
                "conflicts": over_cap,
            },
        )


def _user_display_name(user) -> str:
    """What to show for a user anywhere in this module — `UserProfile.full_name`
    is nullable, so someone who never filled one in falls back to their email,
    which in turn beats a bare UUID in any error message or conflict payload.
    Each module keeps its own copy of this rule rather than a cross-module
    import (see inventory/services.py's `user_display_name` and
    sop_tracker/report_contexts.py's `_user_name`, both identical)."""
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return full_name or user.email


def _user_names_by_id(db: Session, user_ids: set[UUID]) -> dict[UUID, str]:
    """Batched version of _user_display_name — one query regardless of how
    many distinct assignees a listing has to name (the kiosk dashboard's
    personnel_names, in particular, can span dozens of occurrences)."""
    from sqlalchemy.orm import joinedload

    from api.v1.users.models import User

    if not user_ids:
        return {}
    return {
        user.id: _user_display_name(user)
        for user in db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(user_ids))
        .all()
    }


def _assert_assignees_active(
    db: Session, user_ids: list[UUID], *, company_id: UUID
) -> None:
    """Shared "assignee must be active" validator (ERP-520) — replaces the ad
    hoc per-model archived-employee checks the legacy system scattered across
    multiple models with one used everywhere a user is assigned to facility
    work: ScheduleDetail personnel (ERP-513/514, via check_personnel_availability
    below), child tasks (ERP-520), and per-occurrence task-attendee
    assignment (ERP-534). Not bypassable by allow_overtime — an archived account can't
    be double-booked or over-scheduled into legitimacy."""
    from api.v1.users.models import User

    if not user_ids:
        return
    users_by_id = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids))}
    inactive_or_missing = [
        user_id
        for user_id in user_ids
        if user_id not in users_by_id or not users_by_id[user_id].active
    ]
    if inactive_or_missing:
        names = [
            _user_display_name(users_by_id[user_id])
            if user_id in users_by_id
            else str(user_id)
            for user_id in inactive_or_missing
        ]
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"One or more assignees are inactive: {', '.join(names)}",
        )


def check_personnel_availability(
    db: Session,
    *,
    company_id: UUID,
    user_ids: list[UUID],
    start_at: datetime,
    end_at: datetime,
    allow_overtime: bool = False,
) -> None:
    """Raise 409 if approved leave, a Calendar attendee conflict, or an
    hour-cap breach blocks any assignee; 422 if any assignee is inactive.
    allow_overtime skips the leave and calendar checks entirely (mirrors
    CalendarEvent.allow_overtime / Calendar's own _enforce_no_conflicts) but
    the hour-cap check always runs and always flags a breach — only its 409
    is bypassable. The active-assignee check is never bypassable. Does not
    write CalendarAttendee rows — it only validates a proposed assignment;
    assign_task_personnel() (ERP-534) does the real per-occurrence write, and
    calls straight back into this same gate."""
    if not user_ids:
        return

    _assert_assignees_active(db, user_ids, company_id=company_id)

    if not allow_overtime:
        _check_leave_conflicts(
            db,
            company_id=company_id,
            user_ids=user_ids,
            start_at=start_at,
            end_at=end_at,
        )
        _check_calendar_attendee_conflicts(
            db,
            company_id=company_id,
            user_ids=user_ids,
            start_at=start_at,
            end_at=end_at,
        )

    _check_and_flag_hour_caps(
        db,
        company_id=company_id,
        user_ids=user_ids,
        start_at=start_at,
        end_at=end_at,
        allow_overtime=allow_overtime,
    )


def check_task_competency(
    db: Session,
    *,
    company_id: UUID,
    user_ids: list[UUID],
    skill_id: UUID,
    species_id: UUID | None,
    is_non_skilled: bool,
) -> None:
    """Raise 409 `skill_mismatch` if any assignee has no approved hands-on
    competency for this task's skill × the reservation's species.

    A deliberate **sibling** of check_personnel_availability(), not a branch
    inside it. The two answer different questions with different inputs and,
    crucially, different bypass levers:

    * check_personnel_availability asks "is this person free then?" — a timing
      fact, overridable per assignment via allow_overtime/`force`.
    * this asks "is this person qualified at all?" — a property of the work,
      waived only by the task's own `is_non_skilled` flag, decided once when
      the task is defined. `force` must NEVER reach it: overriding a
      double-booking is a scheduling judgement, assigning an uncertified
      technician is a compliance breach.

    No-ops when the work is flagged non-skilled, when nobody is being
    assigned, or when the reservation carries no species: HandsOnRecord
    .species_id is NOT NULL, so there is no species-agnostic certification to
    match against and nothing this check could truthfully assert.
    """
    from api.v1.hr.services import get_missing_competencies

    if is_non_skilled or species_id is None or not user_ids:
        return

    missing = get_missing_competencies(
        db,
        company_id=company_id,
        employee_user_ids=user_ids,
        skill_id=skill_id,
        species_id=species_id,
    )
    if not missing:
        return

    from api.v1.hr.models import TrainingSkill
    from api.v1.users.models import User

    skill_name = (
        db.query(TrainingSkill.name).filter(TrainingSkill.id == skill_id).scalar() or ""
    )
    species_name = _species_name(db, species_id) or ""
    users_by_id = {u.id: u for u in db.query(User).filter(User.id.in_(missing))}
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "skill_mismatch",
            "message": (
                "One or more assignees have no approved competency for "
                f"'{skill_name}' with {species_name}. Assign someone "
                "certified, or mark the task as requiring no certification."
            ),
            "conflicts": [
                {
                    "user_id": str(user_id),
                    "user_email": (
                        users_by_id[user_id].email if user_id in users_by_id else None
                    ),
                    "user_name": (
                        _user_display_name(users_by_id[user_id])
                        if user_id in users_by_id
                        else None
                    ),
                    "skill_id": str(skill_id),
                    "skill_name": skill_name,
                    "species_id": str(species_id),
                    "species_name": species_name,
                }
                for user_id in missing
            ],
        },
    )


def list_competent_user_ids(
    db: Session, *, company_id: UUID, task_type_id: UUID, species_id: UUID
) -> list[UUID]:
    """Every user certified to perform `task_type_id`'s skill for
    `species_id` — the positive set check_task_competency's `skill_mismatch`
    gate checks each assignee against, exposed here so the Personnel picker
    can offer only certified staff up front instead of rejecting an
    uncertified pick after the fact. Callers still hit check_task_competency
    on submit regardless — this is a UX pre-filter, not a second gate."""
    from api.v1.hr.services import list_certified_user_ids

    task_type = _get_task_type_or_404(db, task_type_id, company_id=company_id)
    return list_certified_user_ids(
        db, company_id=company_id, skill_id=task_type.skill_id, species_id=species_id
    )


def _reservation_range_label(reservation: FacilityReservation) -> str:
    """`checkin – checkout`, for the 422s that have to name the valid window."""
    return (
        f"{reservation.checkin_date.isoformat()} to "
        f"{reservation.checkout_date.isoformat()}"
    )


def _schedule_detail_first_occurrence_window(
    db: Session,
    reservation: FacilityReservation,
    data: ScheduleDetailCreate,
    task_type: FacilityTaskType,
) -> tuple[datetime, datetime]:
    """Sprint 4 checks only the schedule pattern's first occurrence — full
    multi-occurrence checking arrives with ERP-521 (Sprint 6), the ticket that
    actually materializes repeated occurrences via Calendar's recurrence
    engine. `custom` uses the earliest of selected_dates; every other pattern
    uses the coordinator's explicit `start_date`.

    No schedule date may fall outside the reservation's own
    [checkin_date, checkout_date] window, for any pattern — that's checked here
    for `start_date` and for every entry in `custom`'s selected_dates, so a
    schedule can never materialize work on a day the rooms aren't booked."""
    if task_type.default_duration_minutes is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Task type '{_task_type_name(db, task_type)}' has no "
                "default_duration_minutes — set one before scheduling "
                "personnel against it"
            ),
        )
    if data.schedule_pattern == SchedulePattern.custom:
        if not data.selected_dates:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="custom schedule pattern requires at least one selected date",
            )
        out_of_range = sorted(
            d
            for d in data.selected_dates
            if not (reservation.checkin_date <= d <= reservation.checkout_date)
        )
        if out_of_range:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Every selected date must fall within the reservation's "
                    f"date range ({_reservation_range_label(reservation)}) — "
                    "outside it: "
                    f"{', '.join(d.isoformat() for d in out_of_range)}"
                ),
            )
        occurrence_date = min(data.selected_dates)
    else:
        if data.start_date is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_date is required for this schedule pattern",
            )
        if not (
            reservation.checkin_date <= data.start_date <= reservation.checkout_date
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"start_date {data.start_date.isoformat()} must fall within "
                    "the reservation's date range "
                    f"({_reservation_range_label(reservation)})"
                ),
            )
        occurrence_date = data.start_date
    start_at = datetime.combine(occurrence_date, data.start_time, tzinfo=UTC)
    end_at = start_at + timedelta(minutes=task_type.default_duration_minutes)
    return start_at, end_at


def _post_override_note(
    db: Session,
    reservation_id: UUID,
    *,
    company_id: UUID,
    user_ids: list[UUID],
    task_type_name: str,
    current_user_id: UUID,
) -> None:
    from api.v1.chatter.schemas import MessageCreate, MessageType
    from api.v1.chatter.services import post_message
    from api.v1.users.models import User

    users = db.query(User).filter(User.id.in_(user_ids)).all()
    names = ", ".join(u.email for u in users if u.email) or "the assignee(s)"
    post_message(
        db,
        res_model="facility.reservation",
        res_id=reservation_id,
        company_id=company_id,
        author_id=current_user_id,
        auto_follow=False,
        data=MessageCreate(
            body=(
                f"Availability conflict overridden assigning {names} to "
                f"{task_type_name}."
            ),
            message_type=MessageType.note,
            is_internal=True,
        ),
    )


def _get_schedule_detail_or_404(
    db: Session, schedule_detail_id: UUID, *, company_id: UUID
) -> FacilityScheduleDetail:
    schedule_detail = (
        db.query(FacilityScheduleDetail)
        .filter(
            FacilityScheduleDetail.id == schedule_detail_id,
            FacilityScheduleDetail.company_id == company_id,
        )
        .first()
    )
    if schedule_detail is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Schedule detail not found"
        )
    return schedule_detail


# ---------------------------------------------------------------------------
# ERP-521 — Recurring Task Generation via Calendar's Recurrence Engine
# ---------------------------------------------------------------------------


def generate_schedule_detail_calendar_events(
    db: Session,
    schedule_detail: FacilityScheduleDetail,
    data: ScheduleDetailCreate,
    reservation: FacilityReservation,
    task_type: FacilityTaskType,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> UUID:
    """Materializes the schedule pattern's occurrences by passing it through
    Calendar's own recurrence engine (CalendarRecurrence / generate_occurrence_starts)
    — never a second rrule implementation, per EPIC ERP-500 architectural
    decision #1. Every materialized event is tagged
    res_model="facility_schedule_detail"/res_id=schedule_detail.id, so all of
    a schedule detail's occurrences (recurring siblings via Calendar's own
    recurrence_id, or custom's several standalone events) are queryable
    without a facility-owned occurrence list. Returns the anchor/base event's
    id: `single` and the recurring patterns return the one event
    create_event() materializes as the base; `custom` returns the first (by
    date) of several standalone events it creates.

    `custom` is the one pattern that bypasses CalendarRecurrence entirely
    (Calendar's rrule engine has no arbitrary-date-list mode) — documented
    here per ERP-521's AC, not an oversight.

    Every materialized occurrence also gets its own FacilityTask row
    (`_materialize_schedule_detail_tasks` below), which is what makes
    schedule-pattern-driven work visible to ERP-534's open-tasks queue and
    ERP-535's scheduler. The schedule detail's personnel_links — already
    availability/competency-checked by create_schedule_detail before this is
    called — are attached as each occurrence's CalendarAttendee rows right
    here, at generation time: a schedule created with Personnel already
    picked starts staffed, rather than leaving every occurrence in "needs
    staffing" until someone repeats the same assignment by hand. ERP-534's
    assign endpoint is for what happens *after* — adding, replacing, or
    correcting personnel on one already-materialized occurrence
    (architectural decision #6: that endpoint writes real CalendarAttendee
    rows, never a facility-owned assignment column — unchanged by this).
    """
    from api.v1.calendar.models import RecurrenceFreq
    from api.v1.calendar.schemas import CalendarEventCreate, RecurrenceRule
    from api.v1.calendar.services.events import create_event

    room_id = _schedule_detail_room_id(db, reservation, company_id=company_id)
    room = db.query(Room).filter(Room.id == room_id).first()

    duration = timedelta(minutes=task_type.default_duration_minutes)
    title = f"{_task_type_name(db, task_type)} — {reservation.reservation_no}"
    description = _reservation_study_team_description(reservation)
    location = room.name if room else None
    attendee_user_ids = [link.user_id for link in data.personnel_links]

    if data.schedule_pattern == SchedulePattern.custom:
        first_event_id: UUID | None = None
        for occurrence_date in sorted(data.selected_dates):
            start_at = datetime.combine(occurrence_date, data.start_time, tzinfo=UTC)
            event = create_event(
                db,
                CalendarEventCreate(
                    title=title,
                    description=description,
                    location=location,
                    start_at=start_at,
                    end_at=start_at + duration,
                    res_model="facility_schedule_detail",
                    res_id=schedule_detail.id,
                    attendee_user_ids=attendee_user_ids,
                    allow_overtime=True,
                ),
                company_id=company_id,
                owner_id=current_user_id,
            )
            if first_event_id is None:
                first_event_id = event.id
        assert first_event_id is not None  # selected_dates required non-empty upstream
        _materialize_schedule_detail_tasks(
            db,
            schedule_detail,
            reservation,
            task_type,
            room_id=room_id,
            company_id=company_id,
        )
        return first_event_id

    # Guaranteed non-None for every non-custom pattern by
    # _schedule_detail_first_occurrence_window, which also proved it sits
    # inside [checkin_date, checkout_date] — so the recurrence below can never
    # start before the booking does.
    assert data.start_date is not None
    start_at = datetime.combine(data.start_date, data.start_time, tzinfo=UTC)
    until = datetime.combine(reservation.checkout_date, data.start_time, tzinfo=UTC)
    recurrence = None
    if data.schedule_pattern == SchedulePattern.every_day:
        recurrence = RecurrenceRule(freq=RecurrenceFreq.daily, until=until)
    elif data.schedule_pattern == SchedulePattern.weekdays_only:
        recurrence = RecurrenceRule(
            freq=RecurrenceFreq.weekly, weekdays="MO,TU,WE,TH,FR", until=until
        )
    # SchedulePattern.single leaves recurrence=None — a plain, non-recurring event.

    event = create_event(
        db,
        CalendarEventCreate(
            title=title,
            description=description,
            location=location,
            start_at=start_at,
            end_at=start_at + duration,
            res_model="facility_schedule_detail",
            res_id=schedule_detail.id,
            attendee_user_ids=attendee_user_ids,
            allow_overtime=True,
            recurrence=recurrence,
        ),
        company_id=company_id,
        owner_id=current_user_id,
    )
    _materialize_schedule_detail_tasks(
        db,
        schedule_detail,
        reservation,
        task_type,
        room_id=room_id,
        company_id=company_id,
    )
    return event.id


def _schedule_detail_room_id(
    db: Session, reservation: FacilityReservation, *, company_id: UUID
) -> UUID:
    """FacilityTask.room_id is NOT NULL, but a ScheduleDetail carries no room
    of its own — so an occurrence inherits the reservation's first booked room
    (ordered by check-in, then row age, so the choice is deterministic).

    Known simplification (ERP-521/534): a multi-room reservation's generated
    occurrences all land on that first room. Modelling per-occurrence rooms
    needs a room field on ScheduleDetail itself, which is a separate ticket."""
    line = (
        db.query(FacilityReservationLine)
        .filter(
            FacilityReservationLine.reservation_id == reservation.id,
            FacilityReservationLine.company_id == company_id,
        )
        .order_by(FacilityReservationLine.check_in, FacilityReservationLine.created_at)
        .first()
    )
    if line is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Reservation {reservation.reservation_no} has no room lines — "
                "add a room before scheduling personnel against it"
            ),
        )
    return line.room_id


def _materialize_schedule_detail_tasks(
    db: Session,
    schedule_detail: FacilityScheduleDetail,
    reservation: FacilityReservation,
    task_type: FacilityTaskType,
    *,
    room_id: UUID,
    company_id: UUID,
) -> list[FacilityTask]:
    """One FacilityTask per occurrence Calendar just materialized.

    The occurrence set is read back off Calendar rather than recomputed here
    — every occurrence of every pattern is tagged
    res_model="facility_schedule_detail"/res_id=schedule_detail.id, so this
    one query covers `single`, the two recurring patterns' pre-materialized
    siblings, and `custom`'s standalone events identically, with Calendar
    still the single source of truth for *when* an occurrence is.

    room_id is resolved once by the caller (generate_schedule_detail_calendar_events,
    via _schedule_detail_room_id) and passed in rather than re-resolved here,
    since the caller already needs it for the events' own location field.

    Called once, from generate_schedule_detail_calendar_events at creation
    time; reschedules re-sync existing rows instead
    (_sync_schedule_detail_task_times)."""
    from api.v1.calendar.models import CalendarEvent

    events = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.company_id == company_id,
            CalendarEvent.res_model == "facility_schedule_detail",
            CalendarEvent.res_id == schedule_detail.id,
        )
        .order_by(CalendarEvent.start_at)
        .all()
    )
    tasks = [
        FacilityTask(
            company_id=company_id,
            reservation_id=reservation.id,
            task_type_id=task_type.id,
            room_id=room_id,
            schedule_detail_id=schedule_detail.id,
            scheduled_start=event.start_at,
            scheduled_end=event.end_at,
            calendar_event_id=event.id,
            # Copied down, not read back through the FK at assignment time, so
            # a later edit to the template cannot silently re-gate occurrences
            # whose personnel were already cleared under the old flag.
            is_non_skilled=schedule_detail.is_non_skilled,
        )
        for event in events
    ]
    for task in tasks:
        db.add(task)
    db.flush()
    return tasks


def _sync_schedule_detail_task_times(
    db: Session, schedule_detail_id: UUID, *, company_id: UUID
) -> None:
    """Re-read each occurrence's times off its Calendar event and copy them
    onto the FacilityTask row, so scheduled_start/end never go stale after a
    reschedule.

    Deliberately not scoped by RecurrenceUpdateMode: Calendar's
    apply_recurrence_update() returns no record of which siblings it touched,
    and re-deriving that scope here would be a second implementation of
    Calendar's own semantics (including its is_exception skip rule). Syncing
    every linked occurrence from the events themselves is scope-agnostic and
    cannot drift from whatever Calendar actually did."""
    from api.v1.calendar.models import CalendarEvent

    rows = (
        db.query(FacilityTask, CalendarEvent)
        .join(CalendarEvent, FacilityTask.calendar_event_id == CalendarEvent.id)
        .filter(
            FacilityTask.schedule_detail_id == schedule_detail_id,
            FacilityTask.company_id == company_id,
        )
        .all()
    )
    for task, event in rows:
        task.scheduled_start = event.start_at
        task.scheduled_end = event.end_at


def reschedule_schedule_detail(
    db: Session,
    schedule_detail_id: UUID,
    data: ScheduleDetailRescheduleRequest,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> ScheduleDetailResponse:
    """The reusable service seam ERP-526's eventual editing UI calls into for
    changing a ScheduleDetail's occurrence time — Facility does not invent
    its own edit-scope concept, it passes recurrence_update straight through
    to Calendar's update_event(), which already implements
    this_event/this_and_following/all_events semantics correctly against the
    CalendarRecurrence rows generate_schedule_detail_calendar_events created."""
    from api.v1.calendar.models import CalendarEvent
    from api.v1.calendar.schemas import CalendarEventUpdate
    from api.v1.calendar.services.events import update_event

    schedule_detail = _get_schedule_detail_or_404(
        db, schedule_detail_id, company_id=company_id
    )
    if schedule_detail.calendar_event_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This schedule detail has no calendar event to reschedule",
        )
    task_type = _get_task_type_or_404(
        db, schedule_detail.task_type_id, company_id=company_id
    )
    event = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.id == schedule_detail.calendar_event_id,
            CalendarEvent.company_id == company_id,
        )
        .first()
    )
    if event is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Linked calendar event not found"
        )

    new_start_at = datetime.combine(
        event.start_at.date(), data.new_start_time, tzinfo=UTC
    )
    new_end_at = new_start_at + timedelta(minutes=task_type.default_duration_minutes)

    update_event(
        db,
        schedule_detail.calendar_event_id,
        CalendarEventUpdate(
            start_at=new_start_at,
            end_at=new_end_at,
            recurrence_update=data.recurrence_update,
        ),
        company_id=company_id,
        actor_user_id=current_user_id,
    )
    schedule_detail.start_time = data.new_start_time
    _sync_schedule_detail_task_times(db, schedule_detail.id, company_id=company_id)
    safe_commit(db)
    db.refresh(schedule_detail)
    return ScheduleDetailResponse.model_validate(schedule_detail)


def create_schedule_detail(
    db: Session,
    reservation_id: UUID,
    data: ScheduleDetailCreate,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> ScheduleDetailResponse:
    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)
    _assert_reservation_schedulable(reservation)
    if data.no_of_test_systems > reservation.no_of_test_systems:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Number of Test Systems ({data.no_of_test_systems}) cannot "
                f"exceed the reservation's total ({reservation.no_of_test_systems})"
            ),
        )
    task_type = _get_task_type_or_404(db, data.task_type_id, company_id=company_id)

    start_at, end_at = _schedule_detail_first_occurrence_window(
        db, reservation, data, task_type
    )
    user_ids = [link.user_id for link in data.personnel_links]
    check_personnel_availability(
        db,
        company_id=company_id,
        user_ids=user_ids,
        start_at=start_at,
        end_at=end_at,
        allow_overtime=data.allow_overtime,
    )
    # Deliberately after, and independent of, the availability gate above:
    # data.allow_overtime has no bearing on it (see check_task_competency).
    check_task_competency(
        db,
        company_id=company_id,
        user_ids=user_ids,
        skill_id=task_type.skill_id,
        species_id=reservation.species_id,
        is_non_skilled=data.is_non_skilled,
    )
    if data.allow_overtime:
        _post_override_note(
            db,
            reservation.id,
            company_id=company_id,
            user_ids=user_ids,
            task_type_name=_task_type_name(db, task_type),
            current_user_id=current_user_id,
        )

    schedule_detail = FacilityScheduleDetail(
        company_id=company_id,
        reservation_id=reservation.id,
        task_type_id=task_type.id,
        no_of_test_systems=data.no_of_test_systems,
        dosing_interval_minutes=data.dosing_interval_minutes,
        schedule_pattern=data.schedule_pattern,
        selected_dates=(
            [d.isoformat() for d in data.selected_dates]
            if data.selected_dates
            else None
        ),
        # Normalized to NULL for `custom`, whose anchor is min(selected_dates)
        # — persisting an unused date there would make the column lie about
        # where the pattern actually starts.
        start_date=(
            None if data.schedule_pattern == SchedulePattern.custom else data.start_date
        ),
        start_time=data.start_time,
        allow_overtime=data.allow_overtime,
        is_non_skilled=data.is_non_skilled,
    )
    schedule_detail.personnel_links = [
        FacilitySchedulePersonnelLink(
            company_id=company_id, user_id=link.user_id, is_primary=link.is_primary
        )
        for link in data.personnel_links
    ]
    db.add(schedule_detail)
    db.flush()

    schedule_detail.calendar_event_id = generate_schedule_detail_calendar_events(
        db,
        schedule_detail,
        data,
        reservation,
        task_type,
        company_id=company_id,
        current_user_id=current_user_id,
    )

    safe_commit(db)
    db.refresh(schedule_detail)
    return ScheduleDetailResponse.model_validate(schedule_detail)


def list_schedule_details_for_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> list[ScheduleDetailResponse]:
    _get_reservation_or_404(db, reservation_id, company_id=company_id)
    rows = (
        db.query(FacilityScheduleDetail)
        .filter(
            FacilityScheduleDetail.reservation_id == reservation_id,
            FacilityScheduleDetail.company_id == company_id,
        )
        .all()
    )
    return _with_occurrence_people(db, rows)


def get_schedule_detail(
    db: Session, schedule_detail_id: UUID, *, company_id: UUID
) -> ScheduleDetailResponse:
    return _with_occurrence_people(
        db, [_get_schedule_detail_or_404(db, schedule_detail_id, company_id=company_id)]
    )[0]


def _with_occurrence_people(
    db: Session, rows: list[FacilityScheduleDetail]
) -> list[ScheduleDetailResponse]:
    """The responses, with the people on a planner-made detail's occurrences:
    the study planner staffs each occurrence's calendar entry on its own and
    leaves personnel_links empty. Declined answers are left out."""
    from api.v1.calendar.models import AttendeeStatus, CalendarAttendee

    planned = [r.id for r in rows if r.plan_id is not None]
    counts: dict[UUID, dict[UUID, int]] = {}
    if planned:
        for detail_id, user_id in (
            db.query(FacilityTask.schedule_detail_id, CalendarAttendee.user_id)
            .join(
                CalendarAttendee,
                CalendarAttendee.event_id == FacilityTask.calendar_event_id,
            )
            .filter(
                FacilityTask.schedule_detail_id.in_(planned),
                CalendarAttendee.is_organizer.is_(False),
                CalendarAttendee.status != AttendeeStatus.declined,
            )
        ):
            per = counts.setdefault(detail_id, {})
            per[user_id] = per.get(user_id, 0) + 1
    names = _user_names_by_id(db, {u for per in counts.values() for u in per})
    out = []
    for r in rows:
        resp = ScheduleDetailResponse.model_validate(r)
        resp.occurrence_people = sorted(
            (
                ScheduleOccurrencePerson(
                    user_id=u, name=names.get(u, "Former user"), occurrences=n
                )
                for u, n in counts.get(r.id, {}).items()
            ),
            key=lambda p: (-p.occurrences, p.name.lower()),
        )
        out.append(resp)
    return out


def _schedule_detail_base_date(
    schedule_detail: FacilityScheduleDetail, reservation: FacilityReservation
) -> date_type:
    """The schedule pattern's anchor date — the same rule
    _schedule_detail_first_occurrence_window uses: custom's earliest
    selected_dates entry, otherwise the persisted start_date the coordinator
    chose.

    The reservation's checkin_date is only a fallback for rows written before
    `start_date` existed (it is NULL there); every row created since carries
    its own explicit, range-validated anchor."""
    if (
        schedule_detail.schedule_pattern == SchedulePattern.custom
        and schedule_detail.selected_dates
    ):
        return min(date_type.fromisoformat(d) for d in schedule_detail.selected_dates)
    if schedule_detail.start_date is not None:
        return schedule_detail.start_date
    return reservation.checkin_date


# ---------------------------------------------------------------------------
# ERP-519 — Dosing Interval Groups
# ---------------------------------------------------------------------------


def _get_schedule_group_or_404(
    db: Session, group_id: UUID, *, company_id: UUID
) -> FacilityScheduleGroup:
    group = (
        db.query(FacilityScheduleGroup)
        .filter(
            FacilityScheduleGroup.id == group_id,
            FacilityScheduleGroup.company_id == company_id,
        )
        .first()
    )
    if group is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Schedule group not found"
        )
    return group


def create_schedule_group(
    db: Session,
    schedule_detail_id: UUID,
    data: ScheduleGroupCreate,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> ScheduleGroupResponse:
    """A dosing group is a line item on the schedule detail's own event, not
    an event of its own — matching legacy Odoo, where every `schedule.groups`
    row points at ONE shared `calendar.event` (`groups_id`/`calendar_event_id`
    in `facility_reservation/models/calendar.py` and `models/groups.py`) whose
    `stop` is `dosing_interval × Σ(group.total_value)` across every group on
    it. Only `single`-pattern schedule details have exactly one concrete
    event to extend this way — `every_day`/`weekdays_only` materialize N
    linked-but-separate occurrence events and `custom` materializes N
    unlinked ones, so "the event's total duration" isn't well-defined there,
    same as legacy never combining dosing groups with a recurring schedule.
    """
    from api.v1.calendar.models import CalendarEvent
    from api.v1.calendar.schemas import CalendarEventUpdate
    from api.v1.calendar.services.events import update_event

    schedule_detail = _get_schedule_detail_or_404(
        db, schedule_detail_id, company_id=company_id
    )
    reservation = _get_reservation_or_404(
        db, schedule_detail.reservation_id, company_id=company_id
    )
    _assert_reservation_schedulable(reservation)
    if schedule_detail.schedule_pattern != SchedulePattern.single:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Dosing groups are only supported for a single-occurrence schedule"
            ),
        )
    if schedule_detail.dosing_interval_minutes is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "dosing_interval_minutes must be set on the schedule detail "
                "before creating dosing groups"
            ),
        )

    existing_groups = (
        db.query(FacilityScheduleGroup)
        .filter(FacilityScheduleGroup.schedule_detail_id == schedule_detail.id)
        .order_by(FacilityScheduleGroup.created_at)
        .all()
    )
    existing_total = sum(g.group_size for g in existing_groups)
    if existing_total + data.group_size > schedule_detail.no_of_test_systems:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Group size {data.group_size} would bring the total to "
                f"{existing_total + data.group_size}, exceeding "
                f"no_of_test_systems ({schedule_detail.no_of_test_systems})"
            ),
        )

    # Cumulative, not a fixed dosing_interval × position: this group starts
    # once every prior group's own duration has elapsed, so groups run
    # back-to-back and together fill exactly the event's total duration.
    offset_minutes = schedule_detail.dosing_interval_minutes * existing_total

    group = FacilityScheduleGroup(
        company_id=company_id,
        schedule_detail_id=schedule_detail.id,
        group_label=data.group_label,
        group_size=data.group_size,
        computed_start_offset_minutes=offset_minutes,
    )
    db.add(group)
    db.flush()

    if schedule_detail.calendar_event_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This schedule detail has no calendar event to extend",
        )
    event = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.id == schedule_detail.calendar_event_id,
            CalendarEvent.company_id == company_id,
        )
        .first()
    )
    if event is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Linked calendar event not found"
        )

    all_groups = [*existing_groups, group]
    total_size = existing_total + data.group_size
    new_end_at = event.start_at + timedelta(
        minutes=schedule_detail.dosing_interval_minutes * total_size
    )
    description_lines = [
        f"- {g.group_label}: {g.group_size} system(s), "
        f"starts +{g.computed_start_offset_minutes} min, "
        f"{schedule_detail.dosing_interval_minutes * g.group_size} min"
        for g in all_groups
    ]
    description = "Dosing groups:\n" + "\n".join(description_lines)

    update_event(
        db,
        schedule_detail.calendar_event_id,
        CalendarEventUpdate(end_at=new_end_at, description=description),
        company_id=company_id,
        actor_user_id=current_user_id,
    )
    _sync_schedule_detail_task_times(db, schedule_detail.id, company_id=company_id)

    safe_commit(db)
    db.refresh(group)
    return ScheduleGroupResponse.model_validate(group)


def list_schedule_groups_for_schedule_detail(
    db: Session, schedule_detail_id: UUID, *, company_id: UUID
) -> list[ScheduleGroupResponse]:
    _get_schedule_detail_or_404(db, schedule_detail_id, company_id=company_id)
    rows = (
        db.query(FacilityScheduleGroup)
        .filter(
            FacilityScheduleGroup.schedule_detail_id == schedule_detail_id,
            FacilityScheduleGroup.company_id == company_id,
        )
        .order_by(FacilityScheduleGroup.created_at)
        .all()
    )
    return [ScheduleGroupResponse.model_validate(r) for r in rows]


def get_schedule_group(
    db: Session, group_id: UUID, *, company_id: UUID
) -> ScheduleGroupResponse:
    return ScheduleGroupResponse.model_validate(
        _get_schedule_group_or_404(db, group_id, company_id=company_id)
    )


# ---------------------------------------------------------------------------
# ERP-520 — Child Task & Blood Collection Sub-Records
# ---------------------------------------------------------------------------


def _build_child_task_response(child_task: FacilityChildTask) -> ChildTaskResponse:
    return ChildTaskResponse(
        id=child_task.id,
        schedule_detail_id=child_task.schedule_detail_id,
        kind=child_task.kind,
        task_type_id=child_task.task_type_id,
        time_point_value=child_task.time_point_value,
        time_point_unit=child_task.time_point_unit,
        relative_to=child_task.relative_to,
        calendar_event_id=child_task.calendar_event_id,
        scheduled_start=child_task.scheduled_start,
        scheduled_end=child_task.scheduled_end,
        allow_overtime=child_task.allow_overtime,
        is_non_skilled=child_task.is_non_skilled,
        personnel_user_ids=[link.user_id for link in child_task.personnel_links],
        is_completed=child_task.is_completed,
        completed_at=child_task.completed_at,
    )


def _get_child_task_or_404(
    db: Session, child_task_id: UUID, *, company_id: UUID
) -> FacilityChildTask:
    child_task = (
        db.query(FacilityChildTask)
        .filter(
            FacilityChildTask.id == child_task_id,
            FacilityChildTask.company_id == company_id,
        )
        .first()
    )
    if child_task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Child task not found")
    return child_task


def create_child_task(
    db: Session,
    schedule_detail_id: UUID,
    data: ChildTaskCreate,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> ChildTaskResponse:
    from api.v1.calendar.services.events import create_event_for_record

    schedule_detail = _get_schedule_detail_or_404(
        db, schedule_detail_id, company_id=company_id
    )
    reservation = _get_reservation_or_404(
        db, schedule_detail.reservation_id, company_id=company_id
    )
    _assert_reservation_schedulable(reservation)
    task_type = _get_task_type_or_404(db, data.task_type_id, company_id=company_id)
    if task_type.default_duration_minutes is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Task type '{_task_type_name(db, task_type)}' has no "
                "default_duration_minutes — set one before creating a child "
                "task against it"
            ),
        )
    if data.kind == ChildTaskKind.blood_collection:
        base_date = _schedule_detail_base_date(schedule_detail, reservation)
        base_start = datetime.combine(base_date, schedule_detail.start_time, tzinfo=UTC)
        offset = timedelta(**{data.time_point_unit.value: data.time_point_value})
        start_at = (
            base_start - offset
            if data.relative_to == RelativeTo.before_dose
            else base_start + offset
        )
    else:
        # general — the coordinator's own choice, not derived from the parent
        # (ChildTaskCreate's validator guarantees both fields are set here).
        if (
            data.start_date < reservation.checkin_date
            or data.start_date > reservation.checkout_date
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "start_date must fall within the reservation "
                    f"({reservation.checkin_date} to {reservation.checkout_date})"
                ),
            )
        start_at = datetime.combine(data.start_date, data.start_time, tzinfo=UTC)
    end_at = start_at + timedelta(minutes=task_type.default_duration_minutes)

    # Same gate pair, same order, as create_schedule_detail: availability
    # (bypassable via allow_overtime) first, then competency (never
    # bypassable) — this used to be the one creation path in the module that
    # skipped the availability half entirely. check_personnel_availability
    # also covers the "assignee must be active" check internally, so there is
    # no separate _assert_assignees_active call here (create_schedule_detail
    # has none either, for the same reason).
    check_personnel_availability(
        db,
        company_id=company_id,
        user_ids=data.personnel_user_ids,
        start_at=start_at,
        end_at=end_at,
        allow_overtime=data.allow_overtime,
    )
    # Waived by the child task's own "No certification required" or by its
    # parent schedule detail's — either is enough (legacy parity: the waiver
    # was per event, so one blood collection can be waived on its own).
    check_task_competency(
        db,
        company_id=company_id,
        user_ids=data.personnel_user_ids,
        skill_id=task_type.skill_id,
        species_id=reservation.species_id,
        is_non_skilled=data.is_non_skilled or schedule_detail.is_non_skilled,
    )

    child_task = FacilityChildTask(
        company_id=company_id,
        schedule_detail_id=schedule_detail.id,
        kind=data.kind,
        task_type_id=task_type.id,
        time_point_value=data.time_point_value,
        time_point_unit=data.time_point_unit,
        relative_to=data.relative_to,
        scheduled_start=start_at,
        scheduled_end=end_at,
        allow_overtime=data.allow_overtime,
        is_non_skilled=data.is_non_skilled,
    )
    child_task.personnel_links = [
        FacilityChildTaskPersonnelLink(company_id=company_id, user_id=user_id)
        for user_id in data.personnel_user_ids
    ]
    db.add(child_task)
    db.flush()

    kind_label = (
        "Blood Collection"
        if data.kind == ChildTaskKind.blood_collection
        else "Child Task"
    )
    event = create_event_for_record(
        db,
        company_id=company_id,
        res_model="facility_child_task",
        res_id=child_task.id,
        title=f"{kind_label}: {_task_type_name(db, task_type)} — {reservation.reservation_no}",
        start_at=start_at,
        end_at=end_at,
        attendee_user_ids=[],
        owner_id=current_user_id,
        all_day=False,
        allow_overtime=True,
    )
    child_task.calendar_event_id = event.id

    safe_commit(db)
    db.refresh(child_task)
    return _build_child_task_response(child_task)


def list_child_tasks_for_schedule_detail(
    db: Session, schedule_detail_id: UUID, *, company_id: UUID
) -> list[ChildTaskResponse]:
    _get_schedule_detail_or_404(db, schedule_detail_id, company_id=company_id)
    rows = (
        db.query(FacilityChildTask)
        .filter(
            FacilityChildTask.schedule_detail_id == schedule_detail_id,
            FacilityChildTask.company_id == company_id,
        )
        .all()
    )
    return [_build_child_task_response(r) for r in rows]


def get_child_task(
    db: Session, child_task_id: UUID, *, company_id: UUID
) -> ChildTaskResponse:
    return _build_child_task_response(
        _get_child_task_or_404(db, child_task_id, company_id=company_id)
    )


def get_child_task_summary(
    db: Session, child_task_id: UUID, *, company_id: UUID
) -> ChildTaskSummary:
    child_task = _get_child_task_or_404(db, child_task_id, company_id=company_id)
    schedule_detail = _get_schedule_detail_or_404(
        db, child_task.schedule_detail_id, company_id=company_id
    )
    reservation = _get_reservation_or_404(
        db, schedule_detail.reservation_id, company_id=company_id
    )
    return ChildTaskSummary(
        kind=child_task.kind,
        task_type_name=_task_type_names_by_id(db, {child_task.task_type_id}).get(
            child_task.task_type_id, ""
        ),
        reservation_id=reservation.id,
        reservation_no=reservation.reservation_no,
        scheduled_start=child_task.scheduled_start,
        scheduled_end=child_task.scheduled_end,
    )


def get_reservation_personnel_user_ids(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> list[UUID]:
    """All user_ids assigned to a reservation via its ScheduleDetails —
    used by ERP-518's reminder to notify assigned personnel. Personnel are
    linked at the ScheduleDetail level (see architectural decision #6 in the
    EPIC), not directly on FacilityReservation."""
    rows = (
        db.query(FacilitySchedulePersonnelLink.user_id)
        .join(
            FacilityScheduleDetail,
            FacilitySchedulePersonnelLink.schedule_detail_id
            == FacilityScheduleDetail.id,
        )
        .filter(
            FacilityScheduleDetail.reservation_id == reservation_id,
            FacilityScheduleDetail.company_id == company_id,
        )
        .distinct()
        .all()
    )
    return [r[0] for r in rows]


# ---------------------------------------------------------------------------
# ERP-534 — Task Attendee Assignment & Open-Tasks Queue (Sprint 8)
# ---------------------------------------------------------------------------


def _assigned_user_ids_by_event(
    db: Session, event_ids: set[UUID]
) -> dict[UUID, list[UUID]]:
    """Assigned personnel per calendar event, batched — one IN() query, never
    one per task.

    Organizer rows are excluded on purpose: Calendar's create_event() always
    inserts the event's owner as its organizer-attendee, so every
    facility-created task event starts with exactly one attendee (the
    coordinator who created it) that nobody assigned. Counting it would make
    every task look fully staffed and empty the open-tasks queue.

    Consequence worth knowing: a coordinator cannot appear as assigned
    personnel on a task whose event they own, because CalendarAttendee has no
    way to distinguish "owner, auto-added" from "owner, deliberately
    assigned". Assigning a *different* user works normally."""
    from api.v1.calendar.models import CalendarAttendee

    if not event_ids:
        return {}
    rows = (
        db.query(CalendarAttendee.event_id, CalendarAttendee.user_id)
        .filter(
            CalendarAttendee.event_id.in_(event_ids),
            CalendarAttendee.is_organizer.is_(False),
        )
        .order_by(CalendarAttendee.created_at)
        .all()
    )
    by_event: dict[UUID, list[UUID]] = {}
    for event_id, user_id in rows:
        by_event.setdefault(event_id, []).append(user_id)
    return by_event


def _get_task_attendee_user_ids(db: Session, task: FacilityTask) -> list[UUID]:
    """The users actually assigned to this occurrence (see
    _assigned_user_ids_by_event for why the organizer is excluded)."""
    if task.calendar_event_id is None:
        return []
    return _assigned_user_ids_by_event(db, {task.calendar_event_id}).get(
        task.calendar_event_id, []
    )


def _build_task_response(db: Session, task: FacilityTask) -> TaskResponse:
    response = TaskResponse.model_validate(task)
    response.attendee_user_ids = _get_task_attendee_user_ids(db, task)
    return response


def _get_linked_calendar_event(
    db: Session, calendar_event_id: UUID | None, *, company_id: UUID, subject: str
):
    """The occurrence's Calendar event, which is the time source of truth for
    every assignment path — FacilityChildTask has no scheduled_start/end
    columns at all, and FacilityTask's are a synced copy of its event's."""
    from api.v1.calendar.models import CalendarEvent

    if calendar_event_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"This {subject} has no calendar event to assign personnel to",
        )
    event = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.id == calendar_event_id,
            CalendarEvent.company_id == company_id,
        )
        .first()
    )
    if event is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Linked calendar event not found"
        )
    return event


def _get_task_calendar_event(db: Session, task: FacilityTask, *, company_id: UUID):
    return _get_linked_calendar_event(
        db, task.calendar_event_id, company_id=company_id, subject="task"
    )


def _get_child_task_calendar_event(
    db: Session, child_task: FacilityChildTask, *, company_id: UUID
):
    return _get_linked_calendar_event(
        db, child_task.calendar_event_id, company_id=company_id, subject="child task"
    )


def _replace_task_event_attendees(
    db: Session,
    event,
    attendee_user_ids: list[UUID],
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> None:
    """Calendar exposes no add/remove-one-attendee call — only update_event(),
    which replaces the whole CalendarAttendee set from attendee_user_ids. So
    assignment is always read-splice-write of the full list.

    recurrence_update is pinned to this_event: assigning someone to Tuesday's
    dosing must not silently add them to every other occurrence in the series
    (Calendar's default happens to match, but relying on a default here would
    be a landmine). One consequence: Calendar marks the touched occurrence
    is_exception=True, so a later series-wide reschedule skips it — correct,
    since the occurrence genuinely differs from its siblings now.

    enforce_ownership=False because facility task events are owned by whoever
    created the task, and any Facility Coordinator with facility.update may
    staff any task — the module permission on the endpoint is the real gate
    (see the calling controller). Calendar's own routes keep the default."""
    from api.v1.calendar.schemas import CalendarEventUpdate, RecurrenceUpdateMode
    from api.v1.calendar.services.events import update_event

    update_event(
        db,
        event.id,
        CalendarEventUpdate(
            attendee_user_ids=attendee_user_ids,
            recurrence_update=RecurrenceUpdateMode.this_event,
        ),
        company_id=company_id,
        actor_user_id=current_user_id,
        enforce_ownership=False,
    )


def assign_task_personnel(
    db: Session,
    task_id: UUID,
    data: TaskAssignRequest,
    *,
    company_id: UUID,
    current_user_id: UUID,
    force: bool = False,
) -> TaskResponse:
    """Assign one user to one task occurrence, gated by
    check_personnel_availability() — the same leave/calendar/hour-cap gate
    ScheduleDetail creation uses. `force` maps to allow_overtime, bypassing
    the 409 and posting a Chatter override note on the parent reservation.
    Idempotent: re-assigning an already-assigned user is a no-op.

    check_task_competency() runs *unconditionally*, `force` or not: a
    `skill_mismatch` is not a timing conflict a coordinator may knowingly
    accept (see that function's own note). The task-type and reservation reads
    it needs therefore sit above the `if force:` block that once owned them."""
    task = _get_task_or_404(db, task_id, company_id=company_id)
    event = _get_task_calendar_event(db, task, company_id=company_id)

    current_attendee_ids = [a.user_id for a in event.attendees]
    if data.user_id in _get_task_attendee_user_ids(db, task):
        return _build_task_response(db, task)

    task_type = _get_task_type_or_404(db, task.task_type_id, company_id=company_id)
    reservation = _get_reservation_or_404(
        db, task.reservation_id, company_id=company_id
    )

    check_personnel_availability(
        db,
        company_id=company_id,
        user_ids=[data.user_id],
        start_at=task.scheduled_start,
        end_at=task.scheduled_end,
        allow_overtime=force,
    )
    check_task_competency(
        db,
        company_id=company_id,
        user_ids=[data.user_id],
        skill_id=task_type.skill_id,
        species_id=reservation.species_id,
        is_non_skilled=task.is_non_skilled,
    )
    if force:
        _post_override_note(
            db,
            task.reservation_id,
            company_id=company_id,
            user_ids=[data.user_id],
            task_type_name=_task_type_name(db, task_type),
            current_user_id=current_user_id,
        )

    _replace_task_event_attendees(
        db,
        event,
        [*current_attendee_ids, data.user_id],
        company_id=company_id,
        current_user_id=current_user_id,
    )
    safe_commit(db)
    db.refresh(task)
    return _build_task_response(db, task)


def unassign_task_personnel(
    db: Session,
    task_id: UUID,
    user_id: UUID,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> TaskResponse:
    task = _get_task_or_404(db, task_id, company_id=company_id)
    event = _get_task_calendar_event(db, task, company_id=company_id)

    if user_id not in _get_task_attendee_user_ids(db, task):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="That user is not assigned to this task"
        )
    remaining = [a.user_id for a in event.attendees if a.user_id != user_id]
    _replace_task_event_attendees(
        db,
        event,
        remaining,
        company_id=company_id,
        current_user_id=current_user_id,
    )
    safe_commit(db)
    db.refresh(task)
    return _build_task_response(db, task)


def assign_child_task_personnel(
    db: Session,
    child_task_id: UUID,
    data: TaskAssignRequest,
    *,
    company_id: UUID,
    current_user_id: UUID,
    force: bool = False,
) -> ChildTaskResponse:
    """The FacilityChildTask mirror of assign_task_personnel(), so a child task
    in the open-tasks queue is as actionable as a regular task occurrence.

    It differs in exactly one respect: a child task's personnel are
    FacilityChildTaskPersonnelLink rows, not CalendarAttendee rows on its event
    (the Sprint 6 / ERP-520 design — the join table exists precisely because a
    child task's assignment is a facility-owned fact, unlike a FacilityTask
    occurrence's). The conflict window still comes off the linked calendar
    event, since FacilityChildTask carries no scheduled_start/end of its own.

    Everything else matches the task version: the same
    check_personnel_availability() leave/calendar/hour-cap gate, `force`
    mapping to allow_overtime plus a Chatter override note on the parent
    reservation, and idempotent re-assignment of an already-assigned user.

    Known consequence of the link-table design, not an oversight: an
    assignment writes no CalendarAttendee row, so Calendar-derived checks
    cannot see it — the same person can be assigned to two simultaneous child
    tasks without a calendar_conflict 409, and child-task work does not count
    toward the daily/weekly hour caps (_sum_clipped_hours reads
    CalendarAttendee). Closing that would mean mirroring assignments into
    CalendarAttendee, which is a schema decision beyond this ticket.
    """
    child_task = _get_child_task_or_404(db, child_task_id, company_id=company_id)
    event = _get_child_task_calendar_event(db, child_task, company_id=company_id)

    if any(link.user_id == data.user_id for link in child_task.personnel_links):
        return _build_child_task_response(child_task)

    # Applied explicitly (not only via check_personnel_availability, which also
    # enforces it) so a child task's assignees are validated on exactly the
    # same terms as create_child_task's — never bypassable by `force`.
    _assert_assignees_active(db, [data.user_id], company_id=company_id)

    # Read above the `if force:` block that once owned them, because the
    # competency gate below needs them on every path — it is not bypassable by
    # `force` (see check_task_competency).
    task_type = _get_task_type_or_404(
        db, child_task.task_type_id, company_id=company_id
    )
    schedule_detail = _get_schedule_detail_or_404(
        db, child_task.schedule_detail_id, company_id=company_id
    )
    reservation = _get_reservation_or_404(
        db, schedule_detail.reservation_id, company_id=company_id
    )

    check_personnel_availability(
        db,
        company_id=company_id,
        user_ids=[data.user_id],
        start_at=event.start_at,
        end_at=event.end_at,
        allow_overtime=force,
    )
    check_task_competency(
        db,
        company_id=company_id,
        user_ids=[data.user_id],
        skill_id=task_type.skill_id,
        species_id=reservation.species_id,
        # Same rule as at creation: the child task's own waiver or its
        # parent schedule detail's.
        is_non_skilled=child_task.is_non_skilled or schedule_detail.is_non_skilled,
    )
    if force:
        _post_override_note(
            db,
            schedule_detail.reservation_id,
            company_id=company_id,
            user_ids=[data.user_id],
            task_type_name=_task_type_name(db, task_type),
            current_user_id=current_user_id,
        )

    child_task.personnel_links.append(
        FacilityChildTaskPersonnelLink(company_id=company_id, user_id=data.user_id)
    )
    safe_commit(db)
    db.refresh(child_task)
    return _build_child_task_response(child_task)


def unassign_child_task_personnel(
    db: Session,
    child_task_id: UUID,
    user_id: UUID,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> ChildTaskResponse:
    """Drop one personnel link. Like unassign_task_personnel, 404s when the
    user isn't assigned and does not defend a minimum headcount — an
    understaffed child task simply reappears in the open-tasks queue.

    current_user_id is accepted for signature parity with the task version
    (whose Calendar write needs an actor); removing a link row needs none.
    """
    child_task = _get_child_task_or_404(db, child_task_id, company_id=company_id)
    link = next(
        (link for link in child_task.personnel_links if link.user_id == user_id), None
    )
    if link is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="That user is not assigned to this child task",
        )
    # delete-orphan on FacilityChildTask.personnel_links deletes the row.
    child_task.personnel_links.remove(link)
    safe_commit(db)
    db.refresh(child_task)
    return _build_child_task_response(child_task)


def reschedule_task(
    db: Session,
    task_id: UUID,
    data: TaskRescheduleRequest,
    *,
    company_id: UUID,
    current_user_id: UUID,
) -> TaskResponse:
    """Move a **single occurrence** — distinct from
    reschedule_schedule_detail(), which edits the schedule *template* and
    cascades per RecurrenceUpdateMode. This is what ERP-535's drag-to-another-
    day gesture calls, so it pins recurrence_update=this_event and keeps the
    FacilityTask columns in step with the event it just moved."""
    from api.v1.calendar.schemas import CalendarEventUpdate, RecurrenceUpdateMode
    from api.v1.calendar.services.events import update_event

    task = _get_task_or_404(db, task_id, company_id=company_id)
    event = _get_task_calendar_event(db, task, company_id=company_id)

    update_event(
        db,
        event.id,
        CalendarEventUpdate(
            start_at=data.new_start_at,
            end_at=data.new_end_at,
            recurrence_update=RecurrenceUpdateMode.this_event,
        ),
        company_id=company_id,
        actor_user_id=current_user_id,
        enforce_ownership=False,
    )
    task.scheduled_start = data.new_start_at
    task.scheduled_end = data.new_end_at
    safe_commit(db)
    db.refresh(task)
    return _build_task_response(db, task)


def check_personnel_availability_dry_run(
    db: Session, data: PersonnelAvailabilityCheckRequest, *, company_id: UUID
) -> None:
    """Pre-submit availability probe (ERP-526's debounced form check).

    Rolls back unconditionally: _check_and_flag_hour_caps() writes
    FacilityEmployeeScheduleAlert rows with a bare db.flush(), documented as
    relying on the caller's eventual commit-or-rollback. A dry run has no
    caller that commits, so it must discard that work itself — otherwise a
    probe of an over-cap slot could leave a phantom alert behind.

    When the caller supplies task_type_id, the competency gate is probed too,
    inside the same rollback: `skill_mismatch` is the one conflict the form
    can offer no override for, so surfacing it before submit is the difference
    between a fixable warning and a dead-end 409."""
    try:
        check_personnel_availability(
            db,
            company_id=company_id,
            user_ids=data.user_ids,
            start_at=data.start_at,
            end_at=data.end_at,
            allow_overtime=False,
        )
        if data.task_type_id is not None:
            task_type = _get_task_type_or_404(
                db, data.task_type_id, company_id=company_id
            )
            check_task_competency(
                db,
                company_id=company_id,
                user_ids=data.user_ids,
                skill_id=task_type.skill_id,
                species_id=data.species_id,
                is_non_skilled=data.is_non_skilled,
            )
    finally:
        db.rollback()


def _personnel_link_counts(
    db: Session, schedule_detail_ids: set[UUID]
) -> dict[UUID, int]:
    """Expected headcount per schedule detail — its template personnel list."""
    from sqlalchemy import func

    if not schedule_detail_ids:
        return {}
    rows = (
        db.query(
            FacilitySchedulePersonnelLink.schedule_detail_id,
            func.count(FacilitySchedulePersonnelLink.id),
        )
        .filter(
            FacilitySchedulePersonnelLink.schedule_detail_id.in_(schedule_detail_ids)
        )
        .group_by(FacilitySchedulePersonnelLink.schedule_detail_id)
        .all()
    )
    return {schedule_detail_id: count for schedule_detail_id, count in rows}


def _child_task_personnel_user_ids(
    db: Session, child_task_ids: set[UUID]
) -> dict[UUID, list[UUID]]:
    """Assigned personnel per child task, batched — one IN() query, never one
    per child task. FacilityChildTaskPersonnelLink is a child task's
    assignment table (ERP-520), the counterpart to the CalendarAttendee rows
    _assigned_user_ids_by_event reads for a FacilityTask occurrence, so no
    organizer row has to be filtered out here."""
    if not child_task_ids:
        return {}
    rows = (
        db.query(
            FacilityChildTaskPersonnelLink.child_task_id,
            FacilityChildTaskPersonnelLink.user_id,
        )
        .filter(FacilityChildTaskPersonnelLink.child_task_id.in_(child_task_ids))
        .order_by(FacilityChildTaskPersonnelLink.created_at)
        .all()
    )
    by_child_task: dict[UUID, list[UUID]] = {}
    for child_task_id, user_id in rows:
        by_child_task.setdefault(child_task_id, []).append(user_id)
    return by_child_task


def _names_by_id(db: Session, model, ids: set[UUID], field: str) -> dict[UUID, str]:
    if not ids:
        return {}
    column = getattr(model, field)
    return {
        row_id: name
        for row_id, name in db.query(model.id, column).filter(model.id.in_(ids)).all()
    }


def _day_window(date_from: date_type, date_to: date_type) -> tuple[datetime, datetime]:
    """[date_from 00:00, date_to+1d 00:00) in UTC — date_to is inclusive."""
    return (
        datetime.combine(date_from, time.min, tzinfo=UTC),
        datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC),
    )


def list_open_tasks(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
    task_type_id: UUID | None = None,
) -> list[OpenTaskItem]:
    """Understaffed occurrences in a date range — the queue ERP-535's
    scheduler and ERP-536's employee widget pull from.

    Unions the two occurrence shapes: FacilityTask (which since ERP-521 covers
    both standalone tasks and every schedule-pattern-generated occurrence) and
    FacilityChildTask, whose times live only on its calendar event. Every
    display name and attendee count is batch-loaded — the whole listing is a
    fixed number of queries regardless of how many occurrences it returns,
    mirroring get_reservation_summary's batching rule."""
    from api.v1.calendar.models import CalendarEvent

    window_start, window_end = _day_window(date_from, date_to)

    task_query = db.query(FacilityTask).filter(
        FacilityTask.company_id == company_id,
        FacilityTask.scheduled_start >= window_start,
        FacilityTask.scheduled_start < window_end,
    )
    if task_type_id is not None:
        task_query = task_query.filter(FacilityTask.task_type_id == task_type_id)
    tasks = task_query.all()

    child_query = (
        db.query(FacilityChildTask, CalendarEvent)
        .join(CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id)
        .filter(
            FacilityChildTask.company_id == company_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.start_at >= window_start,
            CalendarEvent.start_at < window_end,
        )
    )
    if task_type_id is not None:
        child_query = child_query.filter(FacilityChildTask.task_type_id == task_type_id)
    child_rows = child_query.all()

    child_schedule_detail_ids = {c.schedule_detail_id for c, _ in child_rows}
    schedule_details_by_id = (
        {
            sd.id: sd
            for sd in db.query(FacilityScheduleDetail).filter(
                FacilityScheduleDetail.id.in_(child_schedule_detail_ids)
            )
        }
        if child_schedule_detail_ids
        else {}
    )

    # Only FacilityTask occurrences take their assignments from CalendarAttendee;
    # a child task's live in its own link table (see _child_task_personnel_user_ids).
    assigned_by_event = _assigned_user_ids_by_event(
        db, {t.calendar_event_id for t in tasks if t.calendar_event_id}
    )
    assigned_by_child_task = _child_task_personnel_user_ids(
        db, {c.id for c, _ in child_rows}
    )
    expected_by_schedule_detail = _personnel_link_counts(
        db,
        {t.schedule_detail_id for t in tasks if t.schedule_detail_id}
        | child_schedule_detail_ids,
    )

    task_type_names = _task_type_names_by_id(
        db,
        {t.task_type_id for t in tasks} | {c.task_type_id for c, _ in child_rows},
    )
    room_names = _names_by_id(db, Room, {t.room_id for t in tasks}, "name")
    reservation_ids = {t.reservation_id for t in tasks} | {
        schedule_details_by_id[sd_id].reservation_id
        for sd_id in child_schedule_detail_ids
        if sd_id in schedule_details_by_id
    }
    reservation_nos = _names_by_id(
        db, FacilityReservation, reservation_ids, "reservation_no"
    )
    study_colors = _study_colors_by_reservation(
        db, company_id=company_id, reservation_ids=reservation_ids
    )

    items: list[OpenTaskItem] = []
    for task in tasks:
        assigned = assigned_by_event.get(task.calendar_event_id, [])
        expected = (
            max(1, expected_by_schedule_detail.get(task.schedule_detail_id, 0))
            if task.schedule_detail_id
            else 1
        )
        if len(assigned) >= expected:
            continue
        items.append(
            OpenTaskItem(
                id=task.id,
                kind="task",
                task_type_id=task.task_type_id,
                task_type_name=task_type_names.get(task.task_type_id, ""),
                room_id=task.room_id,
                room_name=room_names.get(task.room_id),
                reservation_id=task.reservation_id,
                reservation_no=reservation_nos.get(task.reservation_id, ""),
                scheduled_start=task.scheduled_start,
                scheduled_end=task.scheduled_end,
                calendar_event_id=task.calendar_event_id,
                assigned_count=len(assigned),
                assigned_user_ids=assigned,
                expected_count=expected,
                study_color=study_colors.get(task.reservation_id),
            )
        )

    for child_task, event in child_rows:
        schedule_detail = schedule_details_by_id.get(child_task.schedule_detail_id)
        if schedule_detail is None:
            continue
        # A child task's headcount is its own personnel links vs. the parent
        # schedule detail's template list — the same "expected vs. actual"
        # split the FacilityTask rows above use, just with the link table
        # standing in for CalendarAttendee. Reading `expected` off the child
        # task's own links (as this once did) made every child task look both
        # fully staffed and permanently understaffed at the same time,
        # depending on which side you read.
        assigned = assigned_by_child_task.get(child_task.id, [])
        expected = max(
            1, expected_by_schedule_detail.get(child_task.schedule_detail_id, 0)
        )
        if len(assigned) >= expected:
            continue
        items.append(
            OpenTaskItem(
                id=child_task.id,
                kind="child_task",
                task_type_id=child_task.task_type_id,
                task_type_name=task_type_names.get(child_task.task_type_id, ""),
                # A child task hangs off a schedule detail, which carries no
                # room of its own — the queue renders these without a room.
                room_id=None,
                room_name=None,
                reservation_id=schedule_detail.reservation_id,
                reservation_no=reservation_nos.get(schedule_detail.reservation_id, ""),
                scheduled_start=event.start_at,
                scheduled_end=event.end_at,
                calendar_event_id=event.id,
                assigned_count=len(assigned),
                assigned_user_ids=assigned,
                expected_count=expected,
                study_color=study_colors.get(schedule_detail.reservation_id),
            )
        )

    items.sort(key=lambda item: item.scheduled_start)
    return items


def list_tasks_for_reservation(
    db: Session, reservation_id: UUID, *, company_id: UUID
) -> list[OpenTaskItem]:
    """Every occurrence (task or child task) belonging to one reservation,
    staffed or not — the reservation-first counterpart to `list_open_tasks`,
    which only ever surfaces understaffed work. Used by the "pick a
    reservation, then pick one of its events" assignment flow, where the
    caller needs to see who is already on an event before adding someone."""
    from api.v1.calendar.models import CalendarEvent

    reservation = _get_reservation_or_404(db, reservation_id, company_id=company_id)

    tasks = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.company_id == company_id,
            FacilityTask.reservation_id == reservation_id,
        )
        .all()
    )

    child_rows = (
        db.query(FacilityChildTask, CalendarEvent)
        .join(CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id)
        .join(
            FacilityScheduleDetail,
            FacilityChildTask.schedule_detail_id == FacilityScheduleDetail.id,
        )
        .filter(
            FacilityChildTask.company_id == company_id,
            CalendarEvent.is_cancelled.is_(False),
            FacilityScheduleDetail.reservation_id == reservation_id,
        )
        .all()
    )

    child_schedule_detail_ids = {c.schedule_detail_id for c, _ in child_rows}
    schedule_details_by_id = (
        {
            sd.id: sd
            for sd in db.query(FacilityScheduleDetail).filter(
                FacilityScheduleDetail.id.in_(child_schedule_detail_ids)
            )
        }
        if child_schedule_detail_ids
        else {}
    )

    assigned_by_event = _assigned_user_ids_by_event(
        db, {t.calendar_event_id for t in tasks if t.calendar_event_id}
    )
    assigned_by_child_task = _child_task_personnel_user_ids(
        db, {c.id for c, _ in child_rows}
    )
    expected_by_schedule_detail = _personnel_link_counts(
        db,
        {t.schedule_detail_id for t in tasks if t.schedule_detail_id}
        | child_schedule_detail_ids,
    )

    task_type_names = _task_type_names_by_id(
        db,
        {t.task_type_id for t in tasks} | {c.task_type_id for c, _ in child_rows},
    )
    room_names = _names_by_id(db, Room, {t.room_id for t in tasks}, "name")
    study_colors = _study_colors_by_reservation(
        db, company_id=company_id, reservation_ids={reservation_id}
    )

    items: list[OpenTaskItem] = []
    for task in tasks:
        assigned = assigned_by_event.get(task.calendar_event_id, [])
        expected = (
            max(1, expected_by_schedule_detail.get(task.schedule_detail_id, 0))
            if task.schedule_detail_id
            else 1
        )
        items.append(
            OpenTaskItem(
                id=task.id,
                kind="task",
                task_type_id=task.task_type_id,
                task_type_name=task_type_names.get(task.task_type_id, ""),
                room_id=task.room_id,
                room_name=room_names.get(task.room_id),
                reservation_id=task.reservation_id,
                reservation_no=reservation.reservation_no,
                scheduled_start=task.scheduled_start,
                scheduled_end=task.scheduled_end,
                calendar_event_id=task.calendar_event_id,
                assigned_count=len(assigned),
                assigned_user_ids=assigned,
                expected_count=expected,
                study_color=study_colors.get(reservation_id),
            )
        )

    for child_task, event in child_rows:
        schedule_detail = schedule_details_by_id.get(child_task.schedule_detail_id)
        if schedule_detail is None:
            continue
        assigned = assigned_by_child_task.get(child_task.id, [])
        expected = max(
            1, expected_by_schedule_detail.get(child_task.schedule_detail_id, 0)
        )
        items.append(
            OpenTaskItem(
                id=child_task.id,
                kind="child_task",
                task_type_id=child_task.task_type_id,
                task_type_name=task_type_names.get(child_task.task_type_id, ""),
                room_id=None,
                room_name=None,
                reservation_id=reservation_id,
                reservation_no=reservation.reservation_no,
                scheduled_start=event.start_at,
                scheduled_end=event.end_at,
                calendar_event_id=event.id,
                assigned_count=len(assigned),
                assigned_user_ids=assigned,
                expected_count=expected,
                study_color=study_colors.get(reservation_id),
            )
        )

    items.sort(key=lambda item: item.scheduled_start)
    return items


def get_personnel_schedule(
    db: Session,
    user_id: UUID,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
) -> list[PersonnelScheduleItem]:
    """Every occurrence `user_id` is assigned to in the range — the read behind
    ERP-536's HR-profile Facility Schedule tab.

    Both occurrence shapes are unioned, because "assigned" means two different
    things depending on the shape (the ERP-520/ERP-534 split): a FacilityTask
    assignment is a non-organizer CalendarAttendee row on its event, a
    FacilityChildTask assignment is a FacilityChildTaskPersonnelLink row.
    Reading only the first — as this did when it shipped with ERP-534 — showed
    an empty schedule for anyone whose work is child tasks."""
    window_start, window_end = _day_window(date_from, date_to)

    tasks, child_rows = _assigned_occurrences_in_window(
        db,
        user_id,
        company_id=company_id,
        window_start=window_start,
        window_end=window_end,
    )
    names = _occurrence_display_names(db, tasks, child_rows)
    study_colors = _study_colors_by_reservation(
        db,
        company_id=company_id,
        reservation_ids={t.reservation_id for t in tasks}
        | set(names.reservation_id_by_schedule_detail.values()),
    )

    items = [
        PersonnelScheduleItem(
            id=task.id,
            kind="task",
            task_type_id=task.task_type_id,
            task_type_name=names.task_type_names.get(task.task_type_id, ""),
            room_name=names.room_names.get(task.room_id, ""),
            reservation_id=task.reservation_id,
            reservation_no=names.reservation_nos.get(task.reservation_id, ""),
            scheduled_start=task.scheduled_start,
            scheduled_end=task.scheduled_end,
            calendar_event_id=task.calendar_event_id,
            study_color=study_colors.get(task.reservation_id),
        )
        for task in tasks
    ]
    for child_task, event in child_rows:
        reservation_id = names.reservation_id_by_schedule_detail.get(
            child_task.schedule_detail_id
        )
        if reservation_id is None:
            continue
        items.append(
            PersonnelScheduleItem(
                id=child_task.id,
                kind="child_task",
                task_type_id=child_task.task_type_id,
                task_type_name=names.task_type_names.get(child_task.task_type_id, ""),
                # A child task hangs off a schedule detail, which carries no
                # room of its own (same concession OpenTaskItem makes).
                room_name=None,
                reservation_id=reservation_id,
                reservation_no=names.reservation_nos.get(reservation_id, ""),
                scheduled_start=event.start_at,
                scheduled_end=event.end_at,
                calendar_event_id=event.id,
                study_color=study_colors.get(reservation_id),
            )
        )
    items.sort(key=lambda item: item.scheduled_start)
    return items


# ---------------------------------------------------------------------------
# ERP-527 — Today's Tasks & Mark Complete (Sprint 8)
# ---------------------------------------------------------------------------


def _assigned_occurrences_in_window(
    db: Session,
    user_id: UUID,
    *,
    company_id: UUID,
    window_start: datetime,
    window_end: datetime,
) -> tuple[list[FacilityTask], list[tuple[FacilityChildTask, object]]]:
    """Both occurrence shapes a user is assigned to in [window_start,
    window_end) — the shared read behind get_personnel_schedule() and
    list_my_today_tasks(), which differ only in window and response shape.

    The two halves join through different tables on purpose: a FacilityTask's
    assignment is a non-organizer CalendarAttendee row on its event (ERP-534),
    a child task's is a FacilityChildTaskPersonnelLink row (ERP-520). A child
    task also has no time columns of its own, so its window filter reads its
    calendar event, which is returned alongside it."""
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    tasks = (
        db.query(FacilityTask)
        .join(
            CalendarAttendee,
            CalendarAttendee.event_id == FacilityTask.calendar_event_id,
        )
        .filter(
            FacilityTask.company_id == company_id,
            CalendarAttendee.user_id == user_id,
            CalendarAttendee.is_organizer.is_(False),
            FacilityTask.scheduled_start >= window_start,
            FacilityTask.scheduled_start < window_end,
        )
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    child_rows = (
        db.query(FacilityChildTask, CalendarEvent)
        .join(CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id)
        .join(
            FacilityChildTaskPersonnelLink,
            FacilityChildTaskPersonnelLink.child_task_id == FacilityChildTask.id,
        )
        .filter(
            FacilityChildTask.company_id == company_id,
            FacilityChildTaskPersonnelLink.user_id == user_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.start_at >= window_start,
            CalendarEvent.start_at < window_end,
        )
        .order_by(CalendarEvent.start_at)
        .all()
    )
    return tasks, child_rows


def _organized_occurrences_in_window(
    db: Session,
    user_id: UUID,
    *,
    company_id: UUID,
    window_start: datetime,
    window_end: datetime,
) -> tuple[list[FacilityTask], list[tuple[FacilityChildTask, object]]]:
    """Both occurrence shapes whose calendar event this user owns — i.e. the
    activities they created. _assigned_occurrences_in_window deliberately
    leaves organizers out (it answers "who was assigned", which staffing and
    hour caps depend on); My Tasks adds these back so a creator sees the work
    they set up, labelled as organized rather than assigned."""
    from api.v1.calendar.models import CalendarEvent

    tasks = (
        db.query(FacilityTask)
        .join(CalendarEvent, CalendarEvent.id == FacilityTask.calendar_event_id)
        .filter(
            FacilityTask.company_id == company_id,
            CalendarEvent.owner_id == user_id,
            CalendarEvent.is_cancelled.is_(False),
            FacilityTask.scheduled_start >= window_start,
            FacilityTask.scheduled_start < window_end,
        )
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    child_rows = (
        db.query(FacilityChildTask, CalendarEvent)
        .join(CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id)
        .filter(
            FacilityChildTask.company_id == company_id,
            CalendarEvent.owner_id == user_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.start_at >= window_start,
            CalendarEvent.start_at < window_end,
        )
        .order_by(CalendarEvent.start_at)
        .all()
    )
    return tasks, child_rows


class _OccurrenceNames(NamedTuple):
    """Batch-loaded display names for a mixed task/child-task listing — one
    query per lookup table regardless of how many occurrences are rendered."""

    task_type_names: dict[UUID, str]
    room_names: dict[UUID, str]
    reservation_nos: dict[UUID, str]
    reservation_id_by_schedule_detail: dict[UUID, UUID]


def _occurrence_display_names(
    db: Session,
    tasks: list[FacilityTask],
    child_rows: list[tuple[FacilityChildTask, object]],
) -> _OccurrenceNames:
    schedule_detail_ids = {c.schedule_detail_id for c, _ in child_rows}
    reservation_id_by_schedule_detail: dict[UUID, UUID] = (
        {
            sd_id: reservation_id
            for sd_id, reservation_id in db.query(
                FacilityScheduleDetail.id, FacilityScheduleDetail.reservation_id
            ).filter(FacilityScheduleDetail.id.in_(schedule_detail_ids))
        }
        if schedule_detail_ids
        else {}
    )
    return _OccurrenceNames(
        task_type_names=_task_type_names_by_id(
            db,
            {t.task_type_id for t in tasks} | {c.task_type_id for c, _ in child_rows},
        ),
        room_names=_names_by_id(db, Room, {t.room_id for t in tasks}, "name"),
        reservation_nos=_names_by_id(
            db,
            FacilityReservation,
            {t.reservation_id for t in tasks}
            | set(reservation_id_by_schedule_detail.values()),
            "reservation_no",
        ),
        reservation_id_by_schedule_detail=reservation_id_by_schedule_detail,
    )


def _add_plan_task_state(db: Session, items, tasks, user_id: UUID) -> None:
    """Study planner tasks (phase 4): the caller's answer and how the work stands,
    so My Tasks can offer accept / decline and Started / Done / Couldn't do."""
    from api.v1.calendar.models import CalendarAttendee

    from .planner.progress import task_state

    planned = {t.id: t for t in tasks if t.plan_key is not None}
    if not planned:
        return
    answers = {
        event_id: getattr(st, "value", st)
        for event_id, st in db.query(
            CalendarAttendee.event_id, CalendarAttendee.status
        ).filter(
            CalendarAttendee.event_id.in_(
                [t.calendar_event_id for t in planned.values() if t.calendar_event_id]
            ),
            CalendarAttendee.user_id == user_id,
        )
    }
    for item in items:
        t = planned.get(item.id) if item.kind == "task" else None
        if t is None:
            continue
        item.is_plan_task = True
        item.my_response = answers.get(t.calendar_event_id)
        item.plan_state = task_state(t)


def list_my_today_tasks(
    db: Session, *, company_id: UUID, user_id: UUID, today: date_type
) -> list[TodayTaskItem]:
    """The signed-in user's work for one day — what they are assigned to and
    what they organized (created) — both occurrence shapes,
    completed ones included (they render struck through rather than
    disappearing — a technician needs to see what they already ticked off).

    `today` is a parameter rather than read from the clock here so the caller
    owns the date: the endpoint defaults it to the server's UTC date, and
    tests pin it."""
    window_start, window_end = _day_window(today, today)

    tasks, child_rows = _assigned_occurrences_in_window(
        db,
        user_id,
        company_id=company_id,
        window_start=window_start,
        window_end=window_end,
    )
    # Work the user created shows up too — a creator expects to see the
    # activities they set up — tagged so it reads as organized, not assigned.
    organized_tasks, organized_child_rows = _organized_occurrences_in_window(
        db,
        user_id,
        company_id=company_id,
        window_start=window_start,
        window_end=window_end,
    )
    assigned_task_ids = {t.id for t in tasks}
    assigned_child_ids = {c.id for c, _ in child_rows}
    organized_task_ids = {t.id for t in organized_tasks}
    organized_child_ids = {c.id for c, _ in organized_child_rows}
    tasks += [t for t in organized_tasks if t.id not in assigned_task_ids]
    child_rows += [
        (c, e) for c, e in organized_child_rows if c.id not in assigned_child_ids
    ]
    names = _occurrence_display_names(db, tasks, child_rows)

    def _my_roles(occurrence_id: UUID, assigned: set[UUID], organized: set[UUID]):
        roles = []
        if occurrence_id in assigned:
            roles.append("assigned")
        if occurrence_id in organized:
            roles.append("organizer")
        return roles

    items = [
        TodayTaskItem(
            id=task.id,
            kind="task",
            task_type_name=names.task_type_names.get(task.task_type_id, ""),
            room_name=names.room_names.get(task.room_id),
            reservation_no=names.reservation_nos.get(task.reservation_id, ""),
            scheduled_start=task.scheduled_start,
            scheduled_end=task.scheduled_end,
            is_completed=task.is_completed,
            completed_at=task.completed_at,
            my_roles=_my_roles(task.id, assigned_task_ids, organized_task_ids),
        )
        for task in tasks
    ]
    for child_task, event in child_rows:
        reservation_id = names.reservation_id_by_schedule_detail.get(
            child_task.schedule_detail_id
        )
        items.append(
            TodayTaskItem(
                id=child_task.id,
                kind="child_task",
                task_type_name=names.task_type_names.get(child_task.task_type_id, ""),
                room_name=None,
                reservation_no=(
                    names.reservation_nos.get(reservation_id, "")
                    if reservation_id
                    else ""
                ),
                scheduled_start=event.start_at,
                scheduled_end=event.end_at,
                is_completed=child_task.is_completed,
                completed_at=child_task.completed_at,
                my_roles=_my_roles(
                    child_task.id, assigned_child_ids, organized_child_ids
                ),
            )
        )
    activities = {
        (a.kind, a.id): a
        for a in _build_activity_items(
            db, company_id=company_id, tasks=tasks, child_rows=child_rows
        )
    }
    for item in items:
        item.activity = activities.get((item.kind, item.id))
        if item.activity is not None:
            item.completed_by_name = item.activity.completed_by_name
    _add_plan_task_state(db, items, tasks, user_id)
    items.sort(key=lambda item: item.scheduled_start)
    return items


def get_today_activity_dashboard(
    db: Session, *, company_id: UUID, today: date_type
) -> TodayActivityDashboard:
    """Every occurrence company-wide for one day — the wall-mounted "what's
    happening today" kiosk view (legacy parity: the Events Dashboard client
    action). Unlike list_my_today_tasks, this is unfiltered by assignee and
    carries the display data a passerby needs: personnel names and the
    reservation's study colour, resolved the same way the scheduler colours
    its task blocks (_study_colors_by_reservation).

    Deliberately its own query rather than a call into report_contexts.py's
    _calendar_print_rows: that helper lives in the PDF-report module and
    returns plain dicts shaped for Jinja2, not this module's response schema,
    and importing from report_contexts.py into services.py would invert the
    dependency direction report_contexts.py already has on services.py."""
    from api.v1.calendar.models import CalendarEvent

    window_start, window_end = _day_window(today, today)

    tasks = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.company_id == company_id,
            FacilityTask.scheduled_start < window_end,
            FacilityTask.scheduled_end >= window_start,
        )
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    child_rows: list[tuple[FacilityChildTask, CalendarEvent]] = (
        db.query(FacilityChildTask, CalendarEvent)
        .join(CalendarEvent, FacilityChildTask.calendar_event_id == CalendarEvent.id)
        .filter(
            FacilityChildTask.company_id == company_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.start_at < window_end,
            CalendarEvent.end_at >= window_start,
        )
        .order_by(CalendarEvent.start_at)
        .all()
    )

    return TodayActivityDashboard(
        date=today,
        items=_build_activity_items(
            db, company_id=company_id, tasks=tasks, child_rows=child_rows
        ),
    )


def _build_activity_items(
    db: Session,
    *,
    company_id: UUID,
    tasks: list[FacilityTask],
    child_rows: list[tuple[FacilityChildTask, object]],
) -> list[TodayActivityItem]:
    """The detailed activity card for each occurrence — task type, room,
    study, reservation window, sponsor, test systems, colour, and everyone
    involved with their role. Shared by the Today's Activity kiosk and the
    My Tasks card view, so both show the same card. Batched: one query per
    lookup table regardless of how many occurrences are passed in."""
    from api.v1.calendar.models import CalendarEvent

    if not tasks and not child_rows:
        return []

    schedule_detail_ids = {c.schedule_detail_id for c, _ in child_rows}
    reservation_id_by_detail: dict[UUID, UUID] = (
        dict(
            db.query(
                FacilityScheduleDetail.id, FacilityScheduleDetail.reservation_id
            ).filter(FacilityScheduleDetail.id.in_(schedule_detail_ids))
        )
        if schedule_detail_ids
        else {}
    )
    reservation_ids = {t.reservation_id for t in tasks} | set(
        reservation_id_by_detail.values()
    )

    task_type_names = _task_type_names_by_id(
        db, {t.task_type_id for t in tasks} | {c.task_type_id for c, _ in child_rows}
    )
    room_names = _names_by_id(db, Room, {t.room_id for t in tasks}, "name")
    reservations_by_id = {
        r.id: r
        for r in db.query(FacilityReservation).filter(
            FacilityReservation.id.in_(reservation_ids)
        )
    }
    study_colors = _study_colors_by_reservation(
        db, company_id=company_id, reservation_ids=reservation_ids
    )

    assigned_by_event = _assigned_user_ids_by_event(
        db, {t.calendar_event_id for t in tasks if t.calendar_event_id}
    )
    assigned_by_child_task = _child_task_personnel_user_ids(
        db, {c.id for c, _ in child_rows}
    )
    # The creator of an activity owns its calendar event and is already on it
    # as the organizer attendee — but _assigned_user_ids_by_event leaves
    # organizers out (it answers "who was assigned", for staffing). The card
    # lists everyone involved, so the organizer is read back in here, labelled
    # as such rather than counted as assigned staff.
    task_event_ids = {t.calendar_event_id for t in tasks if t.calendar_event_id}
    owner_by_event: dict[UUID, UUID] = (
        {
            event_id: owner_id
            for event_id, owner_id in db.query(
                CalendarEvent.id, CalendarEvent.owner_id
            ).filter(CalendarEvent.id.in_(task_event_ids))
            if owner_id is not None
        }
        if task_event_ids
        else {}
    )
    for _, event in child_rows:
        if event.owner_id is not None:
            owner_by_event[event.id] = event.owner_id
    user_names = _user_names_by_id(
        db,
        {uid for uids in assigned_by_event.values() for uid in uids}
        | {uid for uids in assigned_by_child_task.values() for uid in uids}
        | set(owner_by_event.values())
        | {t.completed_by_id for t in tasks if t.completed_by_id}
        | {c.completed_by_id for c, _ in child_rows if c.completed_by_id},
    )

    def _people(
        organizer_id: UUID | None,
        assignee_ids: list[UUID],
        reservation: FacilityReservation | None,
    ) -> list[TodayActivityPerson]:
        roles_by_name: dict[str, list[str]] = {}

        def add(name: str | None, role: str) -> None:
            name = (name or "").strip()
            if name and role not in roles_by_name.setdefault(name, []):
                roles_by_name[name].append(role)

        if organizer_id is not None:
            add(user_names.get(organizer_id), "Organizer (created this activity)")
        for uid in assignee_ids:
            add(user_names.get(uid, str(uid)), "Assigned to perform the task")
        if reservation is not None:
            add(reservation.study_director, "Study Director")
            add(reservation.coordinator, "Study Coordinator")
            add(reservation.lead_technician, "Lead Technician")
        return [
            TodayActivityPerson(name=name, roles=roles)
            for name, roles in roles_by_name.items()
        ]

    # Display context, batched: one query per lookup table, never per card.
    from api.v1.hr.models import Species
    from api.v1.study_radar.models import Study

    room_info = _room_info_by_id(db, {t.room_id for t in tasks})
    # A child task has no room column; it happens in its reservation's rooms
    # (the same rooms its parent schedule detail's occurrences use).
    reservation_room_names: dict[UUID, list[str]] = {}
    for reservation_id, room_name in (
        db.query(FacilityReservationLine.reservation_id, Room.name)
        .join(Room, Room.id == FacilityReservationLine.room_id)
        .filter(FacilityReservationLine.reservation_id.in_(reservation_ids))
        .order_by(FacilityReservationLine.check_in, Room.name)
    ):
        names = reservation_room_names.setdefault(reservation_id, [])
        if room_name not in names:
            names.append(room_name)
    partner_names = _partner_names_by_id(
        db, {r.partner_id for r in reservations_by_id.values() if r.partner_id}
    )
    species_ids = {r.species_id for r in reservations_by_id.values() if r.species_id}
    species_names: dict[UUID, str] = (
        dict(db.query(Species.id, Species.name).filter(Species.id.in_(species_ids)))
        if species_ids
        else {}
    )
    study_ids = {
        r.study_reference_id
        for r in reservations_by_id.values()
        if r.study_reference_id
    }
    study_titles: dict[UUID, str] = (
        dict(db.query(Study.id, Study.title).filter(Study.id.in_(study_ids)))
        if study_ids
        else {}
    )
    detail_ids = {t.schedule_detail_id for t in tasks if t.schedule_detail_id} | (
        schedule_detail_ids
    )
    detail_counts: dict[UUID, int] = (
        dict(
            db.query(
                FacilityScheduleDetail.id, FacilityScheduleDetail.no_of_test_systems
            ).filter(FacilityScheduleDetail.id.in_(detail_ids))
        )
        if detail_ids
        else {}
    )

    def _context(
        reservation: FacilityReservation | None, schedule_detail_id: UUID | None
    ) -> dict:
        if reservation is None:
            return {}
        count = detail_counts.get(schedule_detail_id) if schedule_detail_id else None
        return {
            "study_title": study_titles.get(reservation.study_reference_id)
            if reservation.study_reference_id
            else None,
            "sponsor_name": partner_names.get(reservation.partner_id)
            if reservation.partner_id
            else None,
            "species_name": species_names.get(reservation.species_id)
            if reservation.species_id
            else None,
            "test_system_count": count
            if count is not None
            else reservation.no_of_test_systems or None,
            "checkin_date": reservation.checkin_date,
            "checkout_date": reservation.checkout_date,
        }

    items: list[TodayActivityItem] = []
    for task in tasks:
        reservation = reservations_by_id.get(task.reservation_id)
        assignees = assigned_by_event.get(task.calendar_event_id, [])
        items.append(
            TodayActivityItem(
                id=task.id,
                kind="task",
                task_type_name=task_type_names.get(task.task_type_id, ""),
                room_name=room_names.get(task.room_id),
                reservation_no=reservation.reservation_no if reservation else "",
                study_number=reservation.study_number if reservation else None,
                color=study_colors.get(task.reservation_id),
                scheduled_start=task.scheduled_start,
                scheduled_end=task.scheduled_end,
                personnel_names=[user_names.get(uid, str(uid)) for uid in assignees],
                people=_people(
                    owner_by_event.get(task.calendar_event_id)
                    if task.calendar_event_id
                    else None,
                    assignees,
                    reservation,
                ),
                is_completed=task.is_completed,
                completed_at=task.completed_at,
                completed_by_name=user_names.get(task.completed_by_id)
                if task.completed_by_id
                else None,
                room_type_name=room_info.get(task.room_id, ("", None, None))[2],
                **_context(reservation, task.schedule_detail_id),
            )
        )
    for child_task, event in child_rows:
        reservation_id = reservation_id_by_detail.get(child_task.schedule_detail_id)
        reservation = reservations_by_id.get(reservation_id) if reservation_id else None
        assignees = assigned_by_child_task.get(child_task.id, [])
        items.append(
            TodayActivityItem(
                id=child_task.id,
                kind="child_task",
                task_type_name=task_type_names.get(child_task.task_type_id, ""),
                room_name=", ".join(reservation_room_names.get(reservation_id, []))
                or None
                if reservation_id
                else None,
                reservation_no=reservation.reservation_no if reservation else "",
                study_number=reservation.study_number if reservation else None,
                color=study_colors.get(reservation_id) if reservation_id else None,
                scheduled_start=event.start_at,
                scheduled_end=event.end_at,
                personnel_names=[user_names.get(uid, str(uid)) for uid in assignees],
                people=_people(owner_by_event.get(event.id), assignees, reservation),
                is_completed=child_task.is_completed,
                completed_at=child_task.completed_at,
                completed_by_name=user_names.get(child_task.completed_by_id)
                if child_task.completed_by_id
                else None,
                child_task_kind=child_task.kind.value if child_task.kind else None,
                **_context(reservation, child_task.schedule_detail_id),
            )
        )
    items.sort(key=lambda item: item.scheduled_start)
    return items


def _post_completion_note(
    db: Session,
    reservation_id: UUID,
    *,
    company_id: UUID,
    task_type_name: str,
    current_user_id: UUID,
) -> None:
    """Completion audit trail, posted on the parent reservation — the only
    Chatter-registered model in this module (see _post_override_note, which
    resolves its target the same way)."""
    from api.v1.chatter.schemas import MessageCreate, MessageType
    from api.v1.chatter.services import post_message

    post_message(
        db,
        res_model="facility.reservation",
        res_id=reservation_id,
        company_id=company_id,
        author_id=current_user_id,
        auto_follow=False,
        data=MessageCreate(
            body=f"{task_type_name} marked complete.",
            message_type=MessageType.note,
            is_internal=True,
        ),
    )


def _mark_complete(occurrence, *, current_user_id: UUID, subject: str) -> None:
    if occurrence.is_completed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"This {subject} is already marked complete",
        )
    occurrence.is_completed = True
    occurrence.completed_at = datetime.now(UTC)
    occurrence.completed_by_id = current_user_id


def complete_task(
    db: Session, task_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> TaskResponse:
    task = _get_task_or_404(db, task_id, company_id=company_id)
    _mark_complete(task, current_user_id=current_user_id, subject="task")
    task_type = _get_task_type_or_404(db, task.task_type_id, company_id=company_id)
    _post_completion_note(
        db,
        task.reservation_id,
        company_id=company_id,
        task_type_name=_task_type_name(db, task_type),
        current_user_id=current_user_id,
    )
    safe_commit(db)
    db.refresh(task)
    return _build_task_response(db, task)


def complete_child_task(
    db: Session, child_task_id: UUID, *, company_id: UUID, current_user_id: UUID
) -> ChildTaskResponse:
    child_task = _get_child_task_or_404(db, child_task_id, company_id=company_id)
    _mark_complete(child_task, current_user_id=current_user_id, subject="child task")
    task_type = _get_task_type_or_404(
        db, child_task.task_type_id, company_id=company_id
    )
    # A child task has no reservation_id of its own — it reaches one through
    # its schedule detail, the same hop assign_child_task_personnel makes.
    schedule_detail = _get_schedule_detail_or_404(
        db, child_task.schedule_detail_id, company_id=company_id
    )
    _post_completion_note(
        db,
        schedule_detail.reservation_id,
        company_id=company_id,
        task_type_name=_task_type_name(db, task_type),
        current_user_id=current_user_id,
    )
    safe_commit(db)
    db.refresh(child_task)
    return _build_child_task_response(child_task)


# ---------------------------------------------------------------------------
# ERP-528 — Suggested Time Slots (Sprint 8)
# ---------------------------------------------------------------------------

# No FacilityConfig field carries business hours today, and inventing one for
# this read would mean a migration plus an admin surface nobody asked for. The
# window is a keyword argument with an 08:00–18:00 default instead, so a real
# config field can back it later without changing a caller. Flagged in the
# ticket as an open question; this is the resolution.
DEFAULT_WORK_START = time(8, 0)
DEFAULT_WORK_END = time(18, 0)


def _busy_intervals(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[datetime, datetime]]:
    """The user's busy calendar time overlapping the window, clipped to it and
    merged. Same query shape as _sum_clipped_hours (which measures the same
    events rather than laying them out), so "busy" means exactly what the
    hour-cap arithmetic means by it: not cancelled, show_as=busy, any
    res_model — a suggestion must respect non-facility commitments too."""
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent, ShowAs

    events = (
        db.query(CalendarEvent.start_at, CalendarEvent.end_at)
        .join(CalendarAttendee, CalendarAttendee.event_id == CalendarEvent.id)
        .filter(
            CalendarEvent.company_id == company_id,
            CalendarAttendee.user_id == user_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.show_as == ShowAs.busy,
            CalendarEvent.start_at < window_end,
            CalendarEvent.end_at > window_start,
        )
        .all()
    )
    clipped = sorted(
        (max(start, window_start), min(end, window_end)) for start, end in events
    )
    merged: list[tuple[datetime, datetime]] = []
    for start, end in clipped:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def suggest_available_slots(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    duration_minutes: int,
    date_range_start: date_type,
    days_to_scan: int = 3,
    max_suggestions: int = 5,
    work_start: time = DEFAULT_WORK_START,
    work_end: time = DEFAULT_WORK_END,
    other_user_ids: Sequence[UUID] = (),
    not_before: datetime | None = None,
) -> list[SuggestedSlot]:
    """Free windows of `duration_minutes` for one person, chronologically, for
    ERP-528's "when could they do it instead?" affordance on a conflict.

    `other_user_ids` are the rest of the work's assignees: a slot is only
    offered when *everyone* is free for it (busy time is the union of their
    calendars, and a leave day or cap breach for any of them skips the day) —
    otherwise picking a suggestion just trades one person's clash for another's.
    `not_before` drops slots that start in the past (the endpoint passes now).

    Strictly a read: it writes nothing and calls no Calendar mutation, so a
    suggestion commits nobody to anything. In particular it calls
    get_daily/get_weekly_scheduled_hours directly rather than
    check_personnel_availability(), whose hour-cap branch flushes an alert row
    — a suggestion that quietly logged an over-schedule alert would be a bug.

    A day is skipped wholesale when approved leave covers it, and again when
    one more assignment of this length would breach the daily or weekly cap:
    that projection is identical for every candidate within a day (fixed
    duration, fixed existing total), so it is evaluated once per day rather
    than once per gap."""
    from api.v1.hr.services import get_approved_leave_overlap

    user_ids = list(dict.fromkeys([user_id, *other_user_ids]))
    caps_by_user = _employee_hour_caps_by_user_id(
        db, set(user_ids), company_id=company_id
    )
    duration = timedelta(minutes=duration_minutes)
    duration_hours = Decimal(duration.total_seconds()) / Decimal(3600)

    def _over_cap(uid: UUID, day: date_type) -> bool:
        max_daily_hours, max_weekly_hours = caps_by_user[uid]
        daily = (
            get_daily_scheduled_hours(db, company_id=company_id, user_id=uid, date=day)
            + duration_hours
        )
        weekly = (
            get_weekly_scheduled_hours(
                db, company_id=company_id, user_id=uid, week_start=day
            )
            + duration_hours
        )
        return daily > max_daily_hours or weekly > max_weekly_hours

    suggestions: list[SuggestedSlot] = []
    for offset in range(days_to_scan):
        if len(suggestions) >= max_suggestions:
            break
        day = date_range_start + timedelta(days=offset)

        if get_approved_leave_overlap(
            db,
            company_id=company_id,
            employee_user_ids=user_ids,
            date_from=day,
            date_to=day,
        ):
            continue

        if any(_over_cap(uid, day) for uid in user_ids):
            continue

        day_start = datetime.combine(day, work_start, tzinfo=UTC)
        day_end = datetime.combine(day, work_end, tzinfo=UTC)
        if not_before is not None and not_before > day_start:
            # Round up to the next quarter hour so a suggestion reads as a
            # time someone would actually pick, not 10:07:31.
            bumped = not_before.replace(second=0, microsecond=0)
            if bumped < not_before or bumped.minute % 15:
                bumped += timedelta(minutes=15 - bumped.minute % 15)
            day_start = bumped
        if day_end - day_start < duration:
            continue

        busy: list[tuple[datetime, datetime]] = []
        for uid in user_ids:
            busy.extend(
                _busy_intervals(
                    db,
                    company_id=company_id,
                    user_id=uid,
                    window_start=day_start,
                    window_end=day_end,
                )
            )

        cursor = day_start
        for busy_start, busy_end in sorted(busy):
            if busy_start - cursor >= duration:
                suggestions.append(
                    SuggestedSlot(start_at=cursor, end_at=cursor + duration)
                )
                if len(suggestions) >= max_suggestions:
                    break
            cursor = max(cursor, busy_end)
        if len(suggestions) >= max_suggestions:
            break
        if day_end - cursor >= duration:
            suggestions.append(SuggestedSlot(start_at=cursor, end_at=cursor + duration))

    return suggestions[:max_suggestions]
