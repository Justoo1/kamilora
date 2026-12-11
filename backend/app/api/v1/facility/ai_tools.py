"""Facility tools for the AI assistant — availability/reservation lookups,
plus the two mutating tools behind the confirm-before-write flow.

Owned by the facility module and auto-discovered by
``api.v1.ai_assistant.tools.discovery`` (every ``api/v1/<module>/ai_tools.py``
is imported before the first registry build). The dependency runs one way:
this file imports the assistant's ``@tool`` decorator; the assistant imports
nothing from here by name.

A mutating tool here has two halves: a PREVIEWER that renders the approval
card's text from validated arguments (and refuses actions that cannot succeed,
so the user is never asked to bless something doomed), and a HANDLER that runs
only after the user approves — with the frozen stored arguments and a fresh
permission check (see ai_assistant/tasks.resolve_pending_action).
"""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools.entities import EntityOp, RequiredIf, ai_entity
from api.v1.ai_assistant.tools.registry import tool
from api.v1.facility import services as facility_services
from api.v1.facility.filters import ReservationFilter
from api.v1.facility.models import (
    FacilityReservation,
    ReservationState,
    Room,
    StudyType,
)
from api.v1.facility.schemas import (
    ReservationCreate,
    ReservationLineCreate,
    ReservationUpdate,
)
from core.search import ilike_any

# Shown to the model by list_apps; matched against the user's message by the
# keyword warm-start (see ai_assistant/tools/registry.py).
AI_APP_LABEL = "Facility"
AI_APP_DESCRIPTION = (
    "Check which rooms are free, list and inspect facility reservations, and "
    "propose new reservations or state changes (confirm, cancel) for approval."
)
AI_APP_ALIASES = [
    "room",
    "rooms",
    "reservation",
    "reservations",
    "booking",
    "book",
    "availability",
    "available",
    "occupancy",
    "vivarium",
]
AI_APP_PROMPTS = [
    "Which rooms are free next week?",
    "List this month's confirmed reservations",
]

DEFAULT_LIMIT = 20
MAX_LIMIT = 50


class CheckRoomAvailabilityParams(BaseModel):
    date_from: date = Field(description="First day of the stay, YYYY-MM-DD.")
    date_to: date = Field(description="Last day of the stay, YYYY-MM-DD.")


@tool(
    name="check_room_availability",
    description=(
        "Which facility rooms are free for a date range. Returns every active "
        "room with its capacity and an available flag."
    ),
    required_permission=("facility", ["read"]),
)
def check_room_availability(
    db: Session, params: CheckRoomAvailabilityParams, *, ctx: ToolContext
):
    if params.date_to < params.date_from:
        raise ValueError("date_to must be on or after date_from")
    items = facility_services.get_room_availability_status(
        db,
        company_id=ctx.company_id,
        date_from=params.date_from,
        date_to=params.date_to,
    )
    return [item.model_dump() for item in items]


class ListReservationsParams(BaseModel):
    state: ReservationState | None = Field(
        default=None, description="draft | tentative | confirm | done | cancel."
    )
    partner_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    room_id: UUID | None = None
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


@tool(
    name="list_reservations",
    description="List facility reservations, filterable by state, partner, room and dates.",
    required_permission=("facility", ["read"]),
)
def list_reservations(db: Session, params: ListReservationsParams, *, ctx: ToolContext):
    rows = facility_services.list_reservations(
        db,
        company_id=ctx.company_id,
        filter=ReservationFilter(
            state=params.state,
            partner_id=params.partner_id,
            date_from=params.date_from,
            date_to=params.date_to,
            room_id=params.room_id,
        ),
    )
    return {
        "total_matching": len(rows),
        "returned": min(len(rows), params.limit),
        "reservations": [r.model_dump() for r in rows[: params.limit]],
    }


class GetReservationParams(BaseModel):
    reservation_id: UUID | None = Field(
        default=None, description="Reservation UUID, if you already have it."
    )
    reservation_no: str | None = Field(
        default=None,
        max_length=32,
        description=(
            "The human reservation number the user quotes, e.g. 'R/00007'. "
            "Use this when the user gives a number instead of a UUID."
        ),
    )


def _resolve_reservation_id(
    db: Session, params: GetReservationParams, ctx: ToolContext
) -> UUID:
    if params.reservation_id is not None:
        return params.reservation_id
    if not params.reservation_no:
        raise ValueError("give either reservation_id or reservation_no")
    number = params.reservation_no.strip()
    row = (
        db.query(FacilityReservation.id)
        .filter(
            FacilityReservation.company_id == ctx.company_id,
            func.lower(FacilityReservation.reservation_no) == number.lower(),
        )
        .first()
    )
    if row is None:
        raise ValueError(
            f"no reservation numbered '{number}' — check the number with the "
            "user or use list_reservations to browse"
        )
    return row[0]


@tool(
    name="get_reservation",
    description=(
        "One facility reservation in full: state, dates, rooms (lines), "
        "services, invoice and calendar-event linkage. Look it up by its "
        "reservation number (e.g. 'R/00007') or by UUID. This — not "
        "search_accounting — is how to find a reservation the user names."
    ),
    required_permission=("facility", ["read"]),
)
def get_reservation(db: Session, params: GetReservationParams, *, ctx: ToolContext):
    reservation_id = _resolve_reservation_id(db, params, ctx)
    reservation = facility_services.get_reservation(
        db, reservation_id, company_id=ctx.company_id
    )
    return reservation.model_dump()


# ── Mutating: create reservation (confirm-before-write) ─────────────────────


class ReservationLineParams(BaseModel):
    room_id: UUID = Field(description="Room UUID from check_room_availability.")
    check_in: date
    check_out: date


class CreateReservationParams(BaseModel):
    checkin_date: date
    checkout_date: date
    lines: list[ReservationLineParams] = Field(
        min_length=1, description="One entry per room being reserved."
    )
    partner_id: UUID | None = Field(
        default=None, description="Sponsor UUID. Required when is_study_related."
    )
    is_study_related: bool = True
    study_number: str | None = Field(
        default=None, max_length=64, description="Required when is_study_related."
    )
    study_type: StudyType | None = Field(
        default=None, description="in_life or histo. Required when is_study_related."
    )
    none_study_number: str | None = Field(
        default=None, max_length=64, description="Required when NOT study-related."
    )
    no_of_test_systems: int = Field(
        gt=0, description="Required, at least 1 — ask the user how many animals."
    )
    species_id: UUID = Field(
        description="Species UUID — required. Resolve it from GET /facility/species."
    )
    notes: str | None = None


def _load_rooms(
    db: Session, ctx: ToolContext, room_ids: list[UUID]
) -> dict[UUID, Room]:
    rooms = (
        db.query(Room)
        .filter(
            Room.id.in_(room_ids),
            Room.company_id == ctx.company_id,
            Room.is_active.is_(True),
        )
        .all()
    )
    return {room.id: room for room in rooms}


def _validate_create(db: Session, params: CreateReservationParams, ctx: ToolContext):
    """Mirror of facility's _validate_study_related_requirements plus room
    existence — enforced BEFORE the preview so approval cannot 422 later."""
    if params.checkout_date < params.checkin_date:
        raise ValueError("checkout_date must be on or after checkin_date")
    if params.is_study_related:
        missing = [
            field
            for field, value in (
                ("partner_id", params.partner_id),
                ("study_number", params.study_number),
                ("study_type", params.study_type),
            )
            if value is None
        ]
        if missing:
            raise ValueError(
                f"a study-related reservation needs {', '.join(missing)} "
                "(or set is_study_related=false with a none_study_number)"
            )
    elif not params.none_study_number:
        raise ValueError(
            "a non-study reservation needs none_study_number "
            "(or set is_study_related=true with study details)"
        )
    rooms = _load_rooms(db, ctx, [line.room_id for line in params.lines])
    unknown = [str(line.room_id) for line in params.lines if line.room_id not in rooms]
    if unknown:
        raise ValueError(
            f"unknown or inactive room id(s): {', '.join(unknown)} — "
            "use check_room_availability to get valid room ids"
        )
    return rooms


def preview_create_reservation(
    db: Session, params: CreateReservationParams, *, ctx: ToolContext
) -> str:
    from api.v1.partners.models import Partner

    rooms = _validate_create(db, params, ctx)
    partner_name = None
    if params.partner_id:
        partner = (
            db.query(Partner)
            .filter(
                Partner.id == params.partner_id, Partner.company_id == ctx.company_id
            )
            .first()
        )
        if partner is None:
            raise ValueError("unknown partner_id — resolve it with search_accounting")
        partner_name = partner.name

    availability = {
        item.room_id: item.available
        for item in facility_services.get_room_availability_status(
            db,
            company_id=ctx.company_id,
            date_from=params.checkin_date,
            date_to=params.checkout_date,
        )
    }
    line_texts = []
    for line in params.lines:
        room = rooms[line.room_id]
        conflict = (
            ""
            if availability.get(line.room_id, True)
            else " ⚠ has bookings in this window"
        )
        line_texts.append(
            f"• {room.name}: {line.check_in} → {line.check_out}{conflict}"
        )

    subject = (
        f"study {params.study_number} ({params.study_type.value})"
        if params.is_study_related and params.study_type
        else f"non-study ref {params.none_study_number}"
    )
    lines_block = "\n".join(line_texts)
    sponsor = f"\nSponsor: {partner_name}" if partner_name else ""
    systems = (
        f"\nTest systems: {params.no_of_test_systems}"
        if params.no_of_test_systems
        else ""
    )
    return (
        f"Create reservation (starts in DRAFT) for {subject}, "
        f"{params.checkin_date} → {params.checkout_date}:{sponsor}{systems}\n"
        f"{lines_block}\n"
        "No rooms are blocked until the reservation is confirmed."
    )


# Retired as a bespoke @tool (2026-10-10): reservation creation now goes
# through the GENERIC surface — get_model_schema → create_record — backed by
# the ai_entity descriptor at the bottom of this file. Same params, same
# previewer, same service call; only the tool name the model sees changed.
def _create_reservation(
    db: Session, params: CreateReservationParams, *, ctx: ToolContext
):
    _validate_create(db, params, ctx)  # the world may have moved since approval
    response = facility_services.create_reservation(
        db,
        ReservationCreate(
            partner_id=params.partner_id,
            checkin_date=params.checkin_date,
            checkout_date=params.checkout_date,
            no_of_test_systems=params.no_of_test_systems,
            species_id=params.species_id,
            is_study_related=params.is_study_related,
            study_number=params.study_number,
            none_study_number=params.none_study_number,
            study_type=params.study_type,
            notes=params.notes,
            lines=[
                ReservationLineCreate(
                    room_id=line.room_id,
                    check_in=line.check_in,
                    check_out=line.check_out,
                )
                for line in params.lines
            ],
        ),
        company_id=ctx.company_id,
    )
    return {
        "reservation_id": response.id,
        "reservation_no": response.reservation_no,
        "state": response.state,
    }


# ── Mutating: reservation state transitions ──────────────────────────────────

TransitionAction = Literal[
    "set_tentative", "confirm", "cancel", "complete", "set_draft"
]

_TRANSITION_REQUIRES: dict[str, ReservationState | None] = {
    "set_tentative": ReservationState.draft,
    "confirm": ReservationState.tentative,
    "complete": ReservationState.confirm,
    "set_draft": ReservationState.tentative,
    "cancel": None,  # any non-cancelled state
}

_TRANSITION_EFFECT = {
    "set_tentative": "Rooms are soft-held and conflicts are checked.",
    "confirm": (
        "Rooms become OCCUPIED and the reservation's calendar event is "
        "created automatically."
    ),
    "cancel": "Rooms are released and every linked calendar event is cancelled.",
    "complete": "Rooms and remaining occupancy are released.",
    "set_draft": "The soft hold is dropped; the reservation returns to draft.",
}


class TransitionReservationParams(BaseModel):
    reservation_id: UUID
    action: TransitionAction


def preview_transition_reservation(
    db: Session, params: TransitionReservationParams, *, ctx: ToolContext
) -> str:
    reservation = facility_services.get_reservation(
        db, params.reservation_id, company_id=ctx.company_id
    )
    required = _TRANSITION_REQUIRES[params.action]
    if required is None:  # cancel — allowed from any non-cancelled state
        if reservation.state == ReservationState.cancel:
            raise ValueError(f"{reservation.reservation_no} is already cancelled")
    elif reservation.state != required:
        raise ValueError(
            f"'{params.action}' needs state '{required.value}', but "
            f"{reservation.reservation_no} is '{reservation.state.value}'"
        )
    return (
        f"{params.action.replace('_', ' ').capitalize()} reservation "
        f"{reservation.reservation_no} ({reservation.checkin_date} → "
        f"{reservation.checkout_date}). {_TRANSITION_EFFECT[params.action]}"
    )


@tool(
    name="transition_reservation",
    description=(
        "Propose a reservation state change (user approval required): "
        "set_tentative (draft→tentative, conflict-checked), confirm "
        "(tentative→confirm — occupies rooms and creates the calendar event), "
        "cancel, complete (confirm→done), set_draft (tentative→draft)."
    ),
    required_permission=("facility", ["update"]),
    mutating=True,
    previewer=preview_transition_reservation,
)
def transition_reservation(
    db: Session, params: TransitionReservationParams, *, ctx: ToolContext
):
    if params.action == "set_tentative":
        response = facility_services.set_tentative_reservation(
            db, params.reservation_id, company_id=ctx.company_id
        )
    elif params.action == "confirm":
        # current_user_id attributes the auto-created calendar event correctly.
        response = facility_services.confirm_reservation(
            db,
            params.reservation_id,
            company_id=ctx.company_id,
            current_user_id=ctx.user_id,
        )
    elif params.action == "cancel":
        response = facility_services.cancel_reservation(
            db,
            params.reservation_id,
            company_id=ctx.company_id,
            current_user_id=ctx.user_id,
        )
    elif params.action == "complete":
        response = facility_services.complete_reservation(
            db, params.reservation_id, company_id=ctx.company_id
        )
    else:  # set_draft
        response = facility_services.set_draft_reservation(
            db, params.reservation_id, company_id=ctx.company_id
        )
    return {
        "reservation_no": response.reservation_no,
        "state": response.state,
        "calendar_event_id": response.calendar_event_id,
    }


# ── Entity descriptor: generic create_record / update_record backend ─────────


class UpdateReservationAIParams(BaseModel):
    """PATCH mirror of facility's ReservationUpdate, trimmed for the model:
    no `lines` (occupancy side effects), no study_reference_id / route counts
    (niche; no resolver tools). Only fields the model SETS are applied."""

    partner_id: UUID | None = Field(
        default=None,
        description="Sponsor UUID (resolve the name via search_accounting).",
    )
    checkin_date: date | None = None
    checkout_date: date | None = None
    no_of_test_systems: int | None = Field(default=None, gt=0)
    species_id: UUID | None = Field(
        default=None, description="Change the species; it cannot be cleared."
    )
    is_study_related: bool | None = None
    study_number: str | None = Field(default=None, max_length=64)
    none_study_number: str | None = Field(default=None, max_length=64)
    study_type: StudyType | None = None
    study_director: str | None = Field(default=None, max_length=255)
    coordinator: str | None = Field(default=None, max_length=255)
    lead_technician: str | None = Field(default=None, max_length=255)
    notes: str | None = None


_EDITABLE_STATES = (ReservationState.draft, ReservationState.tentative)
_STUDY_FIELDS = (
    "is_study_related",
    "partner_id",
    "study_number",
    "study_type",
    "none_study_number",
)


def _format_value(value) -> str:
    if value is None or value == "":
        return "(empty)"
    if isinstance(value, StudyType):
        return value.value
    return str(value)


def preview_update_reservation(
    db: Session, record_id: UUID, params: UpdateReservationAIParams, *, ctx: ToolContext
) -> str:
    """Honest field-by-field old → new diff, after mirroring the service's own
    guards (editable state; MERGED study-conditional validation) so the user
    is never asked to approve a patch the service would 409/422."""
    from fastapi import HTTPException

    try:
        current = facility_services.get_reservation(
            db, record_id, company_id=ctx.company_id
        )
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from exc
    if current.state not in _EDITABLE_STATES:
        raise ValueError(
            f"{current.reservation_no} is '{current.state.value}' — only draft "
            "or tentative reservations can be edited (use transition_reservation "
            "for state changes)"
        )

    changed = {name: getattr(params, name) for name in params.model_fields_set}
    if not changed:
        raise ValueError("no fields to change")

    if set(changed) & set(_STUDY_FIELDS):
        # Validate the MERGED final state, exactly as the update service does.
        def merged(name: str):
            return changed[name] if name in changed else getattr(current, name)

        if merged("is_study_related"):
            missing = [
                name
                for name in ("partner_id", "study_number", "study_type")
                if merged(name) is None
            ]
            if missing:
                raise ValueError(
                    f"after this change the reservation is study-related and "
                    f"still missing {', '.join(missing)}"
                )
        elif not merged("none_study_number"):
            raise ValueError(
                "after this change the reservation is non-study and needs "
                "none_study_number"
            )

    diff_lines = []
    for name in sorted(changed):
        old = _format_value(getattr(current, name))
        new = _format_value(changed[name])
        if name == "partner_id" and changed[name] is not None:
            from api.v1.partners.models import Partner

            partner = (
                db.query(Partner)
                .filter(
                    Partner.id == changed[name],
                    Partner.company_id == ctx.company_id,
                )
                .first()
            )
            if partner is None:
                raise ValueError(
                    "unknown partner_id — resolve it with search_accounting"
                )
            new = f"{partner.name} ({changed[name]})"
        diff_lines.append(f"• {name}: {old} → {new}")

    return (
        f"Update reservation {current.reservation_no} "
        f"({current.state.value}):\n" + "\n".join(diff_lines) + "\n"
        "No other fields change. Rooms and occupancy are not affected until "
        "confirmation."
    )


def _update_reservation(
    db: Session, record_id: UUID, params: UpdateReservationAIParams, *, ctx: ToolContext
):
    changed = {name: getattr(params, name) for name in params.model_fields_set}
    response = facility_services.update_reservation(
        db,
        record_id,
        ReservationUpdate(**changed),
        company_id=ctx.company_id,
    )
    return {
        "reservation_no": response.reservation_no,
        "state": response.state,
        "updated_fields": sorted(changed),
    }


def _resolve_reservation_reference(db: Session, text: str, ctx: ToolContext) -> UUID:
    """update_record's reference lookup: 'R/00007' → the reservation's
    UUID (tenant-scoped, case-insensitive)."""
    return _resolve_reservation_id(db, GetReservationParams(reservation_no=text), ctx)


ai_entity(
    module="facility",
    entity="reservation",
    label="Facility reservation",
    description=(
        "Room booking for a study or non-study stay; created in DRAFT after "
        "approval, editable until confirmed."
    ),
    create=EntityOp(
        params=CreateReservationParams,
        permission=("facility", ["create"]),
        handler=_create_reservation,
        previewer=preview_create_reservation,
    ),
    update=EntityOp(
        params=UpdateReservationAIParams,
        permission=("facility", ["update"]),
        handler=_update_reservation,
        previewer=preview_update_reservation,
    ),
    required_if=(
        RequiredIf(
            "study_number",
            {"is_study_related": True},
            "ask the user for the study number",
        ),
        RequiredIf(
            "study_type",
            {"is_study_related": True},
            "in_life or histo — ask the user",
        ),
        RequiredIf(
            "partner_id",
            {"is_study_related": True},
            "resolve the sponsor's name via search_accounting",
        ),
        RequiredIf(
            "none_study_number",
            {"is_study_related": False},
            "ask the user for the non-study reference number",
        ),
    ),
    fk_hints={
        "partner_id": "search_accounting(q=<sponsor name>) → the partner result's id",
        "lines[].room_id": (
            "check_room_availability(date_from, date_to) → a free room's room_id"
        ),
        "species_id": (
            "required — ask the user which species, then GET /facility/species"
            "?q=<species name> → that species' id"
        ),
    },
    resolve_reference=_resolve_reservation_reference,
    example={
        "checkin_date": "2026-11-02",
        "checkout_date": "2026-11-05",
        "is_study_related": False,
        "none_study_number": "NS-TEST",
        "species_id": "00000000-0000-0000-0000-000000000002",
        "no_of_test_systems": 10,
        "lines": [
            {
                "room_id": "00000000-0000-0000-0000-000000000001",
                "check_in": "2026-11-02",
                "check_out": "2026-11-05",
            }
        ],
    },
)


def _generic_search(db: Session, *, company_id: UUID, q: str, limit: int):
    """The generic ``search_records`` surface (ai_assistant/tools/core.py):
    reservations by number / study reference, rooms by name — each row carries
    the id its detail tool (get_reservation, check_room_availability) needs."""
    # ilike_any escapes % and _ so they match literally (CB-15); a blank
    # query matches everything, as before.
    reservation_match = ilike_any(
        q,
        FacilityReservation.reservation_no,
        FacilityReservation.study_number,
        FacilityReservation.none_study_number,
    )
    reservation_query = db.query(FacilityReservation).filter(
        FacilityReservation.company_id == company_id
    )
    if reservation_match is not None:
        reservation_query = reservation_query.filter(reservation_match)
    reservations = (
        reservation_query.order_by(FacilityReservation.created_at.desc())
        .limit(limit)
        .all()
    )
    room_match = ilike_any(q, Room.name)
    room_query = db.query(Room).filter(Room.company_id == company_id)
    if room_match is not None:
        room_query = room_query.filter(room_match)
    rooms = room_query.order_by(Room.name).limit(limit).all()
    rows = [
        {
            "category": "reservation",
            "id": r.id,
            "label": r.reservation_no,
            "sublabel": f"{r.study_number or r.none_study_number or ''} "
            f"({r.state.value if hasattr(r.state, 'value') else r.state}, "
            f"{r.checkin_date} → {r.checkout_date})",
        }
        for r in reservations
    ]
    rows += [
        {"category": "room", "id": room.id, "label": room.name, "sublabel": "room"}
        for room in rooms
    ]
    return rows[:limit]


AI_APP_SEARCH = _generic_search
