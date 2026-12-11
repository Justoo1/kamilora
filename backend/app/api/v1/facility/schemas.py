from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.v1.calendar.schemas import RecurrenceUpdateMode

# HR owns the skill/species catalogs facility now reads from; reuse its
# lightweight {id, name} reference shape rather than defining a duplicate.
from api.v1.hr.schemas import TrainingCatalogRef
from core.validators import (
    FieldValueError,
    check_date_order,
    clean_text,
    normalize_name,
)

from .models import (
    AlertState,
    AlertType,
    ChildTaskKind,
    ConnectionType,
    LineState,
    NecropsyGroup,
    NecropsySex,
    RelativeTo,
    ReservationState,
    RoomStatus,
    SchedulePattern,
    StudyType,
    TimeUnit,
)

# Upper bounds for every numeric input. Without them an over-large value
# (QA used 99999999999999) sailed through validation and came back as a raw
# Postgres integer-overflow error instead of a field message. The ceilings are
# business-plausible rather than the column's technical max, and are mirrored
# in frontend/lib/facility.ts (FACILITY_LIMITS) for the forms' inline checks.
MAX_COUNT = 100_000  # animals, capacities, quantities, group sizes
MAX_MINUTES = 7 * 24 * 60  # a task duration or dosing interval: one week
MAX_TIME_POINT = 10_000  # a child task's time point, in its own unit
MAX_SEQUENCE = 1_000_000
MAX_MONEY = Decimal("9999999999.99")  # Numeric(12, 2)
MAX_LAYOUT = Decimal("99999999.99")  # Numeric(10, 2)


def _required_name(value: str | None) -> str:
    """Trim, collapse inner spaces; whitespace-only is a missing name (CB-13)."""
    normalized = normalize_name(value)
    if normalized is None:
        raise ValueError("Name is required.")
    return normalized


def _before_name(value):
    """Normalise a sent name; a blank one is refused. An omitted name on a
    PATCH never reaches this validator, so it stays untouched."""
    return _required_name(value) if isinstance(value, str) else value


def _clean_text(value: str | None) -> str | None:
    """Trim free text on save; whitespace-only is stored as empty (None)."""
    return clean_text(value)


# ---------------------------------------------------------------------------
# ERP-505 — Reservation CRUD
# ---------------------------------------------------------------------------


class ReservationLineCreate(BaseModel):
    room_id: UUID
    check_in: date
    check_out: date

    @model_validator(mode="after")
    def _check_out_not_before_check_in(self) -> "ReservationLineCreate":
        check_date_order(
            self.check_in,
            self.check_out,
            start_label="Check-in",
            end_label="Check-out",
            end_field="check_out",
        )
        return self


class ReservationLineResponse(BaseModel):
    id: UUID
    room_id: UUID
    room_name: str
    room_type_id: UUID | None
    room_type_name: str | None
    check_in: date
    check_out: date
    line_state: LineState

    model_config = ConfigDict(from_attributes=True)


# The {id, name} shape facility's read-only HR-catalog dropdown endpoints
# (`GET /facility/skills`, `GET /facility/species`) return. Aliased from HR's
# own reference schema so the two modules cannot drift apart.
CatalogRef = TrainingCatalogRef


class ReservationServiceLinkCreate(BaseModel):
    service_id: UUID
    quantity: int = Field(default=1, ge=1, le=MAX_COUNT)


class ReservationServiceLinkResponse(BaseModel):
    id: UUID
    service_id: UUID
    quantity: int

    model_config = ConfigDict(from_attributes=True)


class ColorSchemeCreate(BaseModel):
    """One study-number → color mapping, authored against a reservation.

    `study_number` is optional and defaults to the reservation's own (the
    form pre-fills it), but is accepted explicitly so a coordinator can colour
    a related study number without opening that study's reservation — the
    lookup is by text, company-wide (see FacilityReservationColorScheme).
    """

    study_number: str | None = Field(default=None, max_length=64)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class ColorSchemeResponse(BaseModel):
    id: UUID
    reservation_id: UUID
    study_number: str
    color: str

    model_config = ConfigDict(from_attributes=True)


class ReservationCreate(BaseModel):
    # partner_id / study_number / study_type are only *conditionally* required
    # (when is_study_related is true), and none_study_number only when it is
    # false. A schema-level validator cannot express that for the PATCH sibling
    # below — `exclude_unset=True` hides the record's other stored values — so
    # both are enforced in one place instead:
    # services._validate_study_related_requirements().
    partner_id: UUID | None = None
    checkin_date: date
    checkout_date: date
    # Required, and at least one: it seeds every line's occupancy and caps
    # what schedule details may book against the reservation.
    no_of_test_systems: int = Field(gt=0, le=MAX_COUNT)
    # Required: capacity (RoomSpeciesCapacity) and the skill × species
    # competency gate both key off it, so a reservation without one silently
    # skips both.
    species_id: UUID
    study_reference_id: UUID | None = None
    is_study_related: bool = True
    study_number: str | None = Field(default=None, max_length=64)
    none_study_number: str | None = Field(default=None, max_length=64)
    study_type: StudyType | None = None
    # Free-text snapshots, not references — see FacilityReservation's own note.
    study_director: str | None = Field(default=None, max_length=255)
    coordinator: str | None = Field(default=None, max_length=255)
    lead_technician: str | None = Field(default=None, max_length=255)
    route_sc_count: int = Field(default=0, ge=0, le=MAX_COUNT)
    route_iv_count: int = Field(default=0, ge=0, le=MAX_COUNT)
    route_po_count: int = Field(default=0, ge=0, le=MAX_COUNT)
    notes: str | None = None
    lines: list[ReservationLineCreate] = Field(min_length=1)

    clean_text_fields = field_validator(
        "study_number",
        "none_study_number",
        "study_director",
        "coordinator",
        "lead_technician",
        "notes",
    )(_clean_text)

    @model_validator(mode="after")
    def _checkout_not_before_checkin(self) -> "ReservationCreate":
        check_date_order(
            self.checkin_date,
            self.checkout_date,
            start_label="Check-in",
            end_label="Check-out",
            end_field="checkout_date",
        )
        return self


class ReservationUpdate(BaseModel):
    partner_id: UUID | None = None
    checkin_date: date | None = None
    checkout_date: date | None = None
    no_of_test_systems: int | None = Field(default=None, gt=0, le=MAX_COUNT)
    species_id: UUID | None = None
    study_reference_id: UUID | None = None
    is_study_related: bool | None = None
    study_number: str | None = Field(default=None, max_length=64)
    none_study_number: str | None = Field(default=None, max_length=64)
    study_type: StudyType | None = None
    study_director: str | None = Field(default=None, max_length=255)
    coordinator: str | None = Field(default=None, max_length=255)
    lead_technician: str | None = Field(default=None, max_length=255)
    route_sc_count: int | None = Field(default=None, ge=0, le=MAX_COUNT)
    route_iv_count: int | None = Field(default=None, ge=0, le=MAX_COUNT)
    route_po_count: int | None = Field(default=None, ge=0, le=MAX_COUNT)
    notes: str | None = None
    # The full set of rooms the reservation should hold. Rooms not listed are
    # removed and new ones added over the header window; only accepted while
    # the reservation is still draft or tentative (like every other edit).
    room_ids: list[UUID] | None = Field(default=None, min_length=1)

    clean_text_fields = field_validator(
        "study_number",
        "none_study_number",
        "study_director",
        "coordinator",
        "lead_technician",
        "notes",
    )(_clean_text)

    @model_validator(mode="after")
    def _species_cannot_be_cleared(self) -> "ReservationUpdate":
        # Omitting species_id leaves it alone; sending null would clear a
        # field every reservation must carry.
        if "species_id" in self.model_fields_set and self.species_id is None:
            raise FieldValueError("species_id", "Species is required.")
        if (
            "no_of_test_systems" in self.model_fields_set
            and self.no_of_test_systems is None
        ):
            raise FieldValueError(
                "no_of_test_systems", "Number of Test Systems is required."
            )
        return self


class ReservationListItem(BaseModel):
    id: UUID
    reservation_no: str
    state: ReservationState
    # Null on a non-study-related reservation booked without a sponsor;
    # partner_name is then the empty string, not None (see list_reservations).
    partner_id: UUID | None
    partner_name: str
    checkin_date: date
    checkout_date: date
    is_active: bool
    study_number: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ReservationBulkDeleteRequest(BaseModel):
    reservation_ids: list[UUID] = Field(min_length=1)


class BulkDeleteFailure(BaseModel):
    id: UUID
    reason: str


class BulkDeleteResult(BaseModel):
    deleted_ids: list[UUID]
    failed: list[BulkDeleteFailure]


class ReservationResponse(BaseModel):
    id: UUID
    reservation_no: str
    state: ReservationState
    partner_id: UUID | None
    checkin_date: date
    checkout_date: date
    no_of_test_systems: int
    species_id: UUID | None
    # Denormalized for display — batch-resolved from HR's hr_species, never a
    # facility-owned column (same convention as invoice_number below).
    species_name: str | None = None
    study_reference_id: UUID | None
    # Denormalized for display — batch-resolved from Study Radar's sr_study,
    # same convention as species_name above.
    study_title: str | None = None
    is_study_related: bool
    study_number: str | None
    none_study_number: str | None
    study_type: StudyType | None
    study_director: str | None
    coordinator: str | None
    lead_technician: str | None
    route_sc_count: int
    route_iv_count: int
    route_po_count: int
    notes: str | None
    is_active: bool
    invoice_id: UUID | None
    invoice_number: str | None = None
    invoice_status: str | None = None
    calendar_event_id: UUID | None
    # Inherited from BaseModel — the read-only "Reservation Entered" display.
    created_at: datetime | None = None
    lines: list[ReservationLineResponse]
    service_links: list[ReservationServiceLinkResponse]
    color_schemes: list[ColorSchemeResponse] = []

    model_config = ConfigDict(from_attributes=True)


class StudyLookupItem(BaseModel):
    """A minimal, facility-owned view of a Study Radar study, for the
    reservation form's study picker. Deliberately not Study Radar's own
    response schemas — those carry fields (financials, status ladder, ...)
    this module has no business depending on.

    The id+name pairs below let the reservation form auto-populate its own
    Sponsor/Partner, Study Director, Coordinator and Lead Technician fields
    from the selected study — a convenience default, not a lock: the form
    fields stay freely editable afterward. `sponsor_name`/`client_name` are
    `None` when the study has no sponsor/client, so the form can fall back to
    manual partner selection rather than forcing an empty value."""

    id: UUID
    study_number: str | None
    title: str
    sponsor_id: UUID | None = None
    sponsor_name: str | None = None
    client_id: UUID | None = None
    client_name: str | None = None
    study_director_id: UUID | None = None
    study_director_name: str | None = None
    study_coordinator_id: UUID | None = None
    study_coordinator_name: str | None = None
    lead_technician_id: UUID | None = None
    lead_technician_name: str | None = None
    # The study's species as Study Radar names it (its own reference list),
    # and the matching HR species the reservation stores — matched by name.
    # species_id is None when the study has no species or HR has no species
    # of that name, so the form leaves the field for manual selection.
    study_species_name: str | None = None
    species_id: UUID | None = None
    species_name: str | None = None


# ---------------------------------------------------------------------------
# ERP-507 — Reservation → Invoice
# ---------------------------------------------------------------------------


class ReservationInvoiceCreate(BaseModel):
    journal_id: UUID
    account_id: UUID
    invoice_date: date
    due_date: date | None = None

    @model_validator(mode="after")
    def due_date_not_before_invoice_date(self) -> "ReservationInvoiceCreate":
        check_date_order(
            self.invoice_date,
            self.due_date,
            start_label="Invoice date",
            end_label="Due date",
            end_field="due_date",
        )
        return self


# ---------------------------------------------------------------------------
# ERP-508 — Room & Floor Admin CRUD
# ---------------------------------------------------------------------------


class FloorCreate(BaseModel):
    name: str = Field(max_length=255)
    sequence: int = Field(default=10, ge=0, le=MAX_SEQUENCE)

    clean_name = field_validator("name", mode="before")(_before_name)


class FloorUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    sequence: int | None = Field(default=None, ge=0, le=MAX_SEQUENCE)

    clean_name = field_validator("name", mode="before")(_before_name)


class FloorResponse(BaseModel):
    id: UUID
    name: str
    sequence: int
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class RoomTypeCreate(BaseModel):
    name: str = Field(max_length=255)
    description: str | None = None
    default_rate: Decimal | None = Field(
        default=None, ge=0, le=MAX_MONEY, decimal_places=2
    )

    clean_name = field_validator("name", mode="before")(_before_name)
    clean_description = field_validator("description")(_clean_text)


class RoomTypeUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    description: str | None = None
    default_rate: Decimal | None = Field(
        default=None, ge=0, le=MAX_MONEY, decimal_places=2
    )

    clean_name = field_validator("name", mode="before")(_before_name)
    clean_description = field_validator("description")(_clean_text)


class RoomTypeResponse(BaseModel):
    id: UUID
    name: str
    description: str | None
    default_rate: Decimal | None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class AmenityCreate(BaseModel):
    name: str = Field(max_length=255)
    description: str | None = None

    clean_name = field_validator("name", mode="before")(_before_name)
    clean_description = field_validator("description")(_clean_text)


class AmenityUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    description: str | None = None

    clean_name = field_validator("name", mode="before")(_before_name)
    clean_description = field_validator("description")(_clean_text)


class AmenityResponse(BaseModel):
    id: UUID
    name: str
    description: str | None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class ServiceCreate(BaseModel):
    name: str = Field(max_length=255)
    description: str | None = None
    price: Decimal | None = Field(default=None, ge=0, le=MAX_MONEY, decimal_places=2)
    unit: str | None = Field(default=None, max_length=32)

    clean_name = field_validator("name", mode="before")(_before_name)
    clean_description = field_validator("description")(_clean_text)
    clean_unit = field_validator("unit")(_clean_text)


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    description: str | None = None
    price: Decimal | None = Field(default=None, ge=0, le=MAX_MONEY, decimal_places=2)
    unit: str | None = Field(default=None, max_length=32)

    clean_name = field_validator("name", mode="before")(_before_name)
    clean_description = field_validator("description")(_clean_text)
    clean_unit = field_validator("unit")(_clean_text)


class ServiceResponse(BaseModel):
    id: UUID
    name: str
    description: str | None
    price: Decimal | None
    unit: str | None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class RoomCreate(BaseModel):
    name: str = Field(max_length=255)
    floor_id: UUID
    room_type_id: UUID | None = None
    capacity: int = Field(gt=0, le=MAX_COUNT)
    amenity_ids: list[UUID] = Field(default_factory=list)

    clean_name = field_validator("name", mode="before")(_before_name)


class RoomUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    floor_id: UUID | None = None
    room_type_id: UUID | None = None
    capacity: int | None = Field(default=None, gt=0, le=MAX_COUNT)
    amenity_ids: list[UUID] | None = None
    # available/occupied are otherwise system-managed by the reservation state
    # machine (ERP-506) — this lets Facility Managers manually flag a room
    # under maintenance, the one status update_room() doesn't happen on its
    # own. update_room()'s generic setattr loop needs no changes for this.
    status: RoomStatus | None = None

    clean_name = field_validator("name", mode="before")(_before_name)


class RoomResponse(BaseModel):
    id: UUID
    name: str
    floor_id: UUID
    room_type_id: UUID | None
    capacity: int
    status: RoomStatus
    is_active: bool
    amenity_ids: list[UUID]

    model_config = ConfigDict(from_attributes=True)


class RoomAvailabilityItem(BaseModel):
    """A room's spare capacity over the requested window. Rooms are shared:
    `available` stays true while any space is left (and, when the caller
    passed test_systems, while that many still fit) — only a full room is
    unavailable. All figures are for the window's tightest day."""

    room_id: UUID
    room_name: str
    # The room's own default capacity.
    capacity: int
    # The capacity that applies with the species housed there (and the
    # requested species), e.g. 60 for dogs in a 100-place room.
    effective_capacity: int
    booked: int
    remaining_capacity: int
    available: bool


class RoomGridReservationItem(BaseModel):
    reservation_id: UUID
    reservation_no: str
    partner_name: str
    state: ReservationState
    check_in: date
    check_out: date


class RoomGridRow(BaseModel):
    room_id: UUID
    room_name: str
    reservations: list[RoomGridReservationItem]


class LineOccupancyEntry(BaseModel):
    date: date
    test_system_count: int = Field(ge=0, le=MAX_COUNT)


class LineOccupancyItem(BaseModel):
    date: date
    test_system_count: int

    model_config = ConfigDict(from_attributes=True)


class LineOccupancyUpdate(BaseModel):
    entries: list[LineOccupancyEntry] = Field(min_length=1)


class NecropsyCreate(BaseModel):
    """One removal event against a reservation. Recording this is the
    mechanism that frees up capacity -- see record_necropsy in services.py."""

    date: date
    group: NecropsyGroup
    sex: NecropsySex
    count_removed: int = Field(gt=0, le=MAX_COUNT)


class NecropsyResponse(BaseModel):
    id: UUID
    reservation_id: UUID
    date: date
    group: NecropsyGroup
    sex: NecropsySex
    count_removed: int
    recorded_by_user_id: UUID | None
    recorded_by_name: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RoomSpeciesCapacityCreate(BaseModel):
    species_id: UUID
    capacity: int = Field(gt=0, le=MAX_COUNT)


class RoomSpeciesCapacityUpdate(BaseModel):
    capacity: int = Field(gt=0, le=MAX_COUNT)


class RoomSpeciesCapacityResponse(BaseModel):
    id: UUID
    room_id: UUID
    species_id: UUID
    # Denormalized from hr_species for display — batch-loaded, same
    # convention as ReservationResponse.species_name.
    species_name: str
    capacity: int

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# ERP-510 — Facility Tasks
# ---------------------------------------------------------------------------


class TaskTypeCreate(BaseModel):
    """A task type is an overlay on an HR training skill — it carries no name
    of its own, only the duration HR's catalog has no column for."""

    skill_id: UUID
    default_duration_minutes: int | None = Field(default=None, gt=0, le=MAX_MINUTES)


class TaskTypeUpdate(BaseModel):
    """`skill_id` can only change while the task type is unused: once any
    task, schedule or child task references it, re-pointing it would rename
    every historical task, calendar event title and Chatter note that resolves
    its display name through this row, so the service refuses it with a 409
    (TaskTypeResponse.in_use tells the form up front)."""

    skill_id: UUID | None = None
    default_duration_minutes: int | None = Field(default=None, gt=0, le=MAX_MINUTES)
    is_active: bool | None = None


class TaskTypeResponse(BaseModel):
    id: UUID
    skill_id: UUID
    # Denormalized from hr_training_skills for display; batch-loaded.
    skill_name: str
    default_duration_minutes: int | None
    # True once any task / schedule detail / child task references this row —
    # its skill is then locked (see TaskTypeUpdate).
    in_use: bool = False
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class TaskCreate(BaseModel):
    reservation_id: UUID
    task_type_id: UUID
    room_id: UUID
    scheduled_start: datetime
    scheduled_end: datetime
    # Waives the skill/competency gate for whoever is later assigned to this
    # task. No competency check runs at creation — a standalone task has no
    # personnel yet; the flag is consumed by assign_task_personnel().
    is_non_skilled: bool = False

    @model_validator(mode="after")
    def end_after_start(self) -> "TaskCreate":
        check_date_order(
            self.scheduled_start,
            self.scheduled_end,
            start_label="Start",
            end_label="End",
            end_field="scheduled_end",
        )
        return self


class TaskResponse(BaseModel):
    id: UUID
    reservation_id: UUID
    task_type_id: UUID
    room_id: UUID
    schedule_detail_id: UUID | None = None
    scheduled_start: datetime
    scheduled_end: datetime
    calendar_event_id: UUID | None
    # Populated from the task event's CalendarAttendee rows, never a facility
    # column (ERP-534) — see _get_task_attendee_user_ids.
    attendee_user_ids: list[UUID] = []
    # Read-only display of the competency waiver — set at creation (standalone)
    # or inherited from the parent schedule detail (materialized occurrence).
    is_non_skilled: bool = False
    # ERP-527 — mark-complete state; unlike attendance these are real columns.
    is_completed: bool = False
    completed_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# ERP-511 — Facility Summary Endpoints
# ---------------------------------------------------------------------------


class ReservationSummary(BaseModel):
    """A fast, single-purpose read for the calendar popover/modal. Study
    linkage is this reservation's own single `study_reference_id` — never a
    historical list of every study ever booked in the room. The
    `occupancy_*` fields are populated only when the caller identifies one
    specific room + date (the calendar always does); otherwise they're None,
    since "occupancy" is meaningless without a room and a date."""

    id: UUID
    reservation_no: str
    partner_name: str
    room_names: list[str]
    study_number: str | None
    state: ReservationState
    checkin_date: date
    checkout_date: date
    species_id: UUID | None = None
    species_name: str | None = None
    study_reference_id: UUID | None = None
    study_title: str | None = None
    no_of_test_systems: int
    study_director: str | None = None
    coordinator: str | None = None
    lead_technician: str | None = None
    occupancy_date: date | None = None
    # This reservation's own test systems in the room on occupancy_date.
    occupancy_count: int | None = None
    # The room's capacity that day (species-specific when one applies).
    occupancy_capacity: int | None = None
    # Test systems other reservations hold in the same room that day.
    occupancy_others: int | None = None
    # Places still free in the room that day, after every booking.
    occupancy_remaining: int | None = None
    # What set occupancy_capacity: "Dog capacity" or "room default".
    occupancy_capacity_basis: str | None = None


class RoomReservationsWindowResponse(BaseModel):
    room_id: UUID
    room_name: str
    reservations: list[ReservationSummary]


class TaskSummary(BaseModel):
    id: UUID
    task_type_name: str
    room_name: str
    reservation_no: str
    scheduled_start: datetime
    scheduled_end: datetime


# ---------------------------------------------------------------------------
# ERP-513 / ERP-514 / ERP-515 — Schedule Details & Facility Config (Sprint 4)
# ---------------------------------------------------------------------------


class ScheduleDetailPersonnelLinkCreate(BaseModel):
    user_id: UUID
    is_primary: bool = False


class ScheduleDetailPersonnelLinkResponse(BaseModel):
    id: UUID
    user_id: UUID
    is_primary: bool

    model_config = ConfigDict(from_attributes=True)


class ScheduleDetailCreate(BaseModel):
    task_type_id: UUID
    # Must cover at least one test system and cannot exceed the reservation's
    # own total — the upper bound is cross-record (needs the reservation),
    # so it's enforced in create_schedule_detail(), not here.
    no_of_test_systems: int = Field(default=1, gt=0, le=MAX_COUNT)
    dosing_interval_minutes: int | None = Field(default=None, ge=0, le=MAX_MINUTES)
    schedule_pattern: SchedulePattern = SchedulePattern.single
    selected_dates: list[date] | None = None
    # The pattern's first occurrence. Required for single/every_day/
    # weekdays_only and must fall inside the reservation's
    # [checkin_date, checkout_date] window; ignored for `custom`, whose anchor
    # is the earliest of selected_dates. Enforced in
    # _schedule_detail_first_occurrence_window(), not here: the valid range is
    # cross-record (it needs the reservation).
    start_date: date | None = None
    start_time: time
    allow_overtime: bool = False
    # Legacy's "Non-Skilled Task?" — waives the skill/competency gate for this
    # schedule detail's personnel, every occurrence materialized from it, and
    # every child task under it. Structurally distinct from allow_overtime:
    # that bypasses a *timing* conflict and is re-offered per assignment,
    # this asserts the work needs no certification at all.
    is_non_skilled: bool = False
    personnel_links: list[ScheduleDetailPersonnelLinkCreate] = Field(min_length=1)


class ScheduleOccurrencePerson(BaseModel):
    user_id: UUID
    name: str
    occurrences: int


class ScheduleDetailResponse(BaseModel):
    id: UUID
    reservation_id: UUID
    task_type_id: UUID
    no_of_test_systems: int
    dosing_interval_minutes: int | None
    schedule_pattern: SchedulePattern
    selected_dates: list[date] | None
    start_date: date | None
    start_time: time
    allow_overtime: bool
    is_non_skilled: bool
    calendar_event_id: UUID | None
    personnel_links: list[ScheduleDetailPersonnelLinkResponse]
    # Written by the study planner: its people are on each occurrence's
    # calendar entry (a different person on different days), not in
    # personnel_links, so the people come from those entries.
    plan_id: UUID | None = None
    occurrence_people: list[ScheduleOccurrencePerson] = []

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# ERP-516 — Employee Schedule Alerts (Sprint 5)
# ---------------------------------------------------------------------------
#
# Daily/weekly hour caps (ERP-515) live on HR's Employee record now — see
# models.py's note by the old FacilityConfig class for why.


class AlertStateUpdate(BaseModel):
    state: AlertState


class AlertResponse(BaseModel):
    id: UUID
    employee_user_id: UUID
    # Denormalized display names, resolved in services.py rather than left to
    # the frontend — this is a manager's inbox, so it must be readable
    # without a second round trip per row.
    employee_name: str
    manager_user_id: UUID | None
    manager_name: str | None
    calendar_event_id: UUID | None
    alert_type: AlertType
    scheduled_hours: Decimal
    max_hours: Decimal
    week_start_date: date
    state: AlertState
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# ERP-519 — Dosing Interval Groups (Sprint 6)
# ---------------------------------------------------------------------------


class ScheduleGroupCreate(BaseModel):
    group_label: str = Field(max_length=64)
    group_size: int = Field(gt=0, le=MAX_COUNT)


class ScheduleGroupResponse(BaseModel):
    id: UUID
    schedule_detail_id: UUID
    group_label: str
    group_size: int
    computed_start_offset_minutes: int

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# ERP-520 — Child Task & Blood Collection Sub-Records (Sprint 6)
# ---------------------------------------------------------------------------


class ChildTaskCreate(BaseModel):
    kind: ChildTaskKind = ChildTaskKind.general
    task_type_id: UUID
    personnel_user_ids: list[UUID] = Field(min_length=1)
    time_point_value: int | None = Field(default=None, gt=0, le=MAX_TIME_POINT)
    time_point_unit: TimeUnit | None = None
    relative_to: RelativeTo | None = None
    # general only — required there (a coordinator must say when it runs
    # rather than it silently defaulting to the parent's start), rejected for
    # blood_collection (offset-only, see time_point_fields below).
    start_date: date | None = None
    start_time: time | None = None
    # Mirrors ScheduleDetailCreate.allow_overtime exactly: skips the leave/
    # calendar half of check_personnel_availability for both kinds; the
    # hour-cap check always runs regardless and is never bypassable here.
    allow_overtime: bool = False
    # "No certification required" — waives the competency check for this
    # child task's assignees. The parent schedule detail's own flag also
    # waives it; either is enough.
    is_non_skilled: bool = False

    @model_validator(mode="after")
    def _kind_specific_fields(self) -> "ChildTaskCreate":
        time_point_fields = (
            self.time_point_value,
            self.time_point_unit,
            self.relative_to,
        )
        if self.kind == ChildTaskKind.blood_collection:
            if any(f is None for f in time_point_fields):
                raise ValueError(
                    "blood_collection tasks require time_point_value, "
                    "time_point_unit, and relative_to"
                )
            if self.start_date is not None or self.start_time is not None:
                raise ValueError(
                    "start_date/start_time are not valid for blood_collection "
                    "tasks — use the time-point offset instead"
                )
        else:
            if any(f is not None for f in time_point_fields):
                raise ValueError(
                    "time_point_value/time_point_unit/relative_to are only "
                    "valid for blood_collection tasks"
                )
            if self.start_date is None or self.start_time is None:
                raise ValueError(
                    "general child tasks require start_date and start_time"
                )
        return self


class ChildTaskResponse(BaseModel):
    id: UUID
    schedule_detail_id: UUID
    kind: ChildTaskKind
    task_type_id: UUID
    time_point_value: int | None
    time_point_unit: TimeUnit | None
    relative_to: RelativeTo | None
    calendar_event_id: UUID | None
    scheduled_start: datetime
    scheduled_end: datetime
    allow_overtime: bool
    is_non_skilled: bool = False
    personnel_user_ids: list[UUID]
    # ERP-527 — mark-complete state, mirroring TaskResponse's.
    is_completed: bool = False
    completed_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class ChildTaskSummary(BaseModel):
    kind: ChildTaskKind
    task_type_name: str
    reservation_id: UUID
    reservation_no: str
    scheduled_start: datetime
    scheduled_end: datetime


# ---------------------------------------------------------------------------
# ERP-521 — Recurring Task Generation (Sprint 6)
# ---------------------------------------------------------------------------


class ScheduleDetailRescheduleRequest(BaseModel):
    new_start_time: time
    recurrence_update: RecurrenceUpdateMode = RecurrenceUpdateMode.this_event


# ---------------------------------------------------------------------------
# ERP-534 — Task Attendee Assignment & Open-Tasks Queue (Sprint 8)
# ---------------------------------------------------------------------------


class TaskAssignRequest(BaseModel):
    user_id: UUID


class PersonnelAvailabilityCheckRequest(BaseModel):
    """Dry-run body for POST /facility/schedule-details/check-availability —
    the pre-submit check ERP-526's form debounces against, so a coordinator
    sees a conflict before committing to a schedule detail."""

    user_ids: list[UUID] = Field(min_length=1)
    start_at: datetime
    end_at: datetime
    # Optional competency probe. Supplying task_type_id (and, from the
    # reservation, species_id) makes the dry run also surface a
    # `skill_mismatch` — the one conflict kind the form cannot offer an
    # override for, so it is worth catching before submit. Omitted, the probe
    # behaves exactly as it did before (timing conflicts only).
    task_type_id: UUID | None = None
    species_id: UUID | None = None
    is_non_skilled: bool = False

    @model_validator(mode="after")
    def _end_after_start(self) -> "PersonnelAvailabilityCheckRequest":
        check_date_order(
            self.start_at,
            self.end_at,
            start_label="Start",
            end_label="End",
            end_field="end_at",
            strict=True,
        )
        return self


class OpenTaskItem(BaseModel):
    """One understaffed occurrence in the open-tasks queue. `kind`
    distinguishes a FacilityTask occurrence from a FacilityChildTask, which
    has no room or time columns of its own (its times come from its calendar
    event) — hence the nullable room fields."""

    id: UUID
    kind: Literal["task", "child_task"]
    task_type_id: UUID
    task_type_name: str
    room_id: UUID | None
    room_name: str | None
    reservation_id: UUID
    reservation_no: str
    scheduled_start: datetime
    scheduled_end: datetime
    calendar_event_id: UUID | None
    assigned_count: int
    assigned_user_ids: list[UUID]
    expected_count: int
    # Denormalized tint for the scheduler's task blocks — resolved from the
    # occurrence's reservation's study number through the company-wide colour
    # scheme table, batch-loaded (see _study_colors_by_reservation). Null when
    # the study has no colour, or the reservation no study number.
    study_color: str | None = None


class PersonnelScheduleItem(BaseModel):
    """One occurrence a person is assigned to. `kind` and the nullable
    room_name were added with ERP-527: the schedule read originally returned
    only FacilityTask rows and so silently under-reported anyone whose work is
    child tasks, which hang off a schedule detail and therefore have no room
    of their own (the same pair of concessions OpenTaskItem already makes)."""

    id: UUID
    kind: Literal["task", "child_task"] = "task"
    task_type_id: UUID
    task_type_name: str
    room_name: str | None
    reservation_id: UUID
    reservation_no: str
    scheduled_start: datetime
    scheduled_end: datetime
    calendar_event_id: UUID
    # Same denormalized tint as OpenTaskItem's: SchedulerGrid.tsx renders its
    # blocks from *both* reads (the Unassigned row from /tasks/open, each
    # person's row from this one), so a colour on only one would leave half
    # the grid untinted.
    study_color: str | None = None


class TaskRescheduleRequest(BaseModel):
    new_start_at: datetime
    new_end_at: datetime

    @model_validator(mode="after")
    def _end_after_start(self) -> "TaskRescheduleRequest":
        check_date_order(
            self.new_start_at,
            self.new_end_at,
            start_label="New start",
            end_label="New end",
            end_field="new_end_at",
            strict=True,
        )
        return self


# ---------------------------------------------------------------------------
# ERP-527 — Today's Facility Tasks & Mark Complete (Sprint 8)
# ---------------------------------------------------------------------------


class TodayTaskItem(BaseModel):
    """One occurrence on the signed-in technician's day. Deliberately flatter
    than OpenTaskItem — this list is read by the person doing the work, not by
    a coordinator staffing it, so it carries display names and completion
    state rather than headcounts. room_name is null for a child task, which
    hangs off a schedule detail and has no room column (see OpenTaskItem)."""

    id: UUID
    kind: Literal["task", "child_task"]
    task_type_name: str
    room_name: str | None
    reservation_no: str
    scheduled_start: datetime
    scheduled_end: datetime
    is_completed: bool
    completed_at: datetime | None
    # Why this is on the caller's list: "assigned" (they do the work),
    # "organizer" (they created it), or both.
    my_roles: list[Literal["assigned", "organizer"]] = []
    # Completion is one shared fact per occurrence: whoever marks it done
    # completes it for everyone on it, so the list says who that was.
    completed_by_name: str | None = None
    # The same detailed card the Today's Activity kiosk shows (room, study,
    # reservation window, sponsor, test systems, people, colour) — what the
    # My Tasks card view renders. Forward ref: TodayActivityItem is below.
    activity: "TodayActivityItem | None" = None
    # Study planner (phase 4): a task written by the study planner can be
    # accepted or declined and marked Started / Done / Couldn't do.
    is_plan_task: bool = False
    # The caller's calendar answer: needs_action | accepted | declined | tentative.
    my_response: str | None = None
    # planned | started | done | not_done | missed
    plan_state: str | None = None


# ---------------------------------------------------------------------------
# Today's Activity Dashboard — a company-wide, unauthenticated-adjacent kiosk
# view for a wall-mounted "what's happening today" screen (legacy parity: the
# `facility_reservation` module's Events Dashboard client action). Unlike
# TodayTaskItem (one technician's own day, read by the person doing the
# work), this lists every occurrence in the company and carries the display
# data a passerby needs — personnel names and the study's colour tag.
# ---------------------------------------------------------------------------


class TodayActivityPerson(BaseModel):
    """Someone involved in an activity, with why they are on it — the card
    lists everyone, so each name carries its role(s)."""

    name: str
    roles: list[str]


class TodayActivityItem(BaseModel):
    id: UUID
    kind: Literal["task", "child_task"]
    task_type_name: str
    room_name: str | None
    reservation_no: str
    study_number: str | None
    color: str | None
    scheduled_start: datetime
    scheduled_end: datetime
    personnel_names: list[str]
    people: list[TodayActivityPerson] = []
    is_completed: bool
    completed_at: datetime | None = None
    completed_by_name: str | None = None
    # Context so a passer-by can tell what the activity is and where — the
    # kiosk card labels each of these rather than showing bare codes.
    # A child task's own kind ("general" / "blood_collection"); None for tasks.
    child_task_kind: str | None = None
    room_type_name: str | None = None
    study_title: str | None = None
    sponsor_name: str | None = None
    species_name: str | None = None
    # Test systems this activity covers: its schedule detail's count when it
    # has one, else the reservation's total.
    test_system_count: int | None = None
    checkin_date: date | None = None
    checkout_date: date | None = None


class TodayActivityDashboard(BaseModel):
    date: date
    items: list[TodayActivityItem]


# ---------------------------------------------------------------------------
# ERP-528 — Suggested Time Slots (Sprint 8)
# ---------------------------------------------------------------------------


class SuggestedSlot(BaseModel):
    start_at: datetime
    end_at: datetime


# ---------------------------------------------------------------------------
# ERP-529 — Structured Floor Layout (Sprint 9)
# ---------------------------------------------------------------------------


class RoomLayoutUpdate(BaseModel):
    """PATCH body for the floor-plan editor's debounced drag/resize save. Every
    field is optional so a drag (top/left) doesn't have to resend the size, and
    `model_dump(exclude_unset=True)` in the service means an omitted field is
    left alone while an explicit `null` clears the coordinate."""

    layout_top: Decimal | None = Field(
        default=None, ge=-MAX_LAYOUT, le=MAX_LAYOUT, decimal_places=2
    )
    layout_left: Decimal | None = Field(
        default=None, ge=-MAX_LAYOUT, le=MAX_LAYOUT, decimal_places=2
    )
    layout_width: Decimal | None = Field(
        default=None, ge=0, le=MAX_LAYOUT, decimal_places=2
    )
    layout_height: Decimal | None = Field(
        default=None, ge=0, le=MAX_LAYOUT, decimal_places=2
    )


class RoomLayoutResponse(BaseModel):
    id: UUID
    layout_top: Decimal | None
    layout_left: Decimal | None
    layout_width: Decimal | None
    layout_height: Decimal | None

    model_config = ConfigDict(from_attributes=True)


class FloorLayoutRoom(RoomLayoutResponse):
    """A room as the floor-plan canvas needs it: identity + placement, without
    RoomResponse's amenity_ids (which costs a lazy load per room)."""

    name: str
    room_type_id: UUID | None
    capacity: int
    status: RoomStatus


class RoomConnectionCreate(BaseModel):
    room_a_id: UUID
    room_b_id: UUID
    connection_type: ConnectionType = ConnectionType.door

    @model_validator(mode="after")
    def _distinct_rooms(self) -> "RoomConnectionCreate":
        if self.room_a_id == self.room_b_id:
            raise ValueError("A room cannot be connected to itself")
        return self


class RoomConnectionResponse(BaseModel):
    id: UUID
    room_a_id: UUID
    room_b_id: UUID
    connection_type: ConnectionType

    model_config = ConfigDict(from_attributes=True)


class FloorLayoutResponse(BaseModel):
    """The whole floor plan in one payload — ERP-529's explicit N+1-avoidance
    requirement for the editor."""

    floor_id: UUID
    floor_name: str
    rooms: list[FloorLayoutRoom]
    connections: list[RoomConnectionResponse]


# ---------------------------------------------------------------------------
# ERP-532 — Reservation Activity Analytics (Sprint 10)
# ---------------------------------------------------------------------------


ActivityGroupBy = Literal["study", "sponsor", "study_type", "room", "week", "month"]


class ActivityAnalyticsRow(BaseModel):
    """One bucket. `group_key` is the raw grouping value (a study number, a
    partner id, an enum value, or an ISO period start) and is null for the
    "unspecified" bucket; `group_label` is what the UI renders."""

    group_key: str | None
    group_label: str
    activity_count: int
    duration_hours: Decimal


class ActivityAnalyticsResponse(BaseModel):
    group_by: ActivityGroupBy
    date_from: date
    date_to: date
    total_activity_count: int
    total_duration_hours: Decimal
    rows: list[ActivityAnalyticsRow]


class ActivityDetailRow(BaseModel):
    """One individual scheduled activity — the drill-down level beneath an
    ActivityAnalyticsRow bucket (legacy parity: the row level of
    `reservation.activity.analytics`' tree view, e.g. "Dose - SC" or "Blood
    Collection - Direct Jugular Stick" listed one row per occurrence under a
    study number). Carries every field a client needs to re-bucket this row
    under whichever ActivityGroupBy tab is active without a second round
    trip: `sponsor_id`/`room_id` are the same raw keys the aggregate groups
    by (not just their display names), and `reservation_checkin` is what
    week/month bucketing keys off, not this row's own activity_date."""

    id: UUID
    reservation_id: UUID
    reservation_no: str
    study_number: str | None
    sponsor_id: UUID | None
    sponsor_name: str | None
    study_type: str | None
    room_id: UUID
    room_name: str | None
    reservation_checkin: date
    reservation_checkout: date
    activity_name: str
    activity_date: date
    day_of_week: str
    start_time: datetime
    end_time: datetime
    duration_hours: Decimal


class ActivityDetailResponse(BaseModel):
    date_from: date
    date_to: date
    total_activity_count: int
    rows: list[ActivityDetailRow]


TodayTaskItem.model_rebuild()
