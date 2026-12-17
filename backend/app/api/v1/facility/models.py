import enum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

# ---------------------------------------------------------------------------
# ERP-501 — Rooms, Floors, Room Types, Amenities, Services
# ---------------------------------------------------------------------------


class RoomStatus(str, enum.Enum):
    available = "available"
    occupied = "occupied"
    maintenance = "maintenance"


class Floor(BaseModel):
    __tablename__ = "facility_floors"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False, default=10)
    is_active = Column(Boolean, nullable=False, default=True)

    rooms = relationship("Room", back_populates="floor", passive_deletes=True)

    __table_args__ = (
        Index("ix_facility_floors_company_active", "company_id", "is_active"),
    )


class RoomType(BaseModel):
    __tablename__ = "facility_room_types"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    default_rate = Column(Numeric(12, 2), nullable=True)

    rooms = relationship("Room", back_populates="room_type", passive_deletes=True)

    __table_args__ = (
        Index("ix_facility_room_types_company_active", "company_id", "is_active"),
    )


class Amenity(BaseModel):
    __tablename__ = "facility_amenities"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    rooms = relationship(
        "Room",
        secondary="facility_room_amenity_links",
        back_populates="amenities",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_facility_amenities_company_active", "company_id", "is_active"),
    )


class Service(BaseModel):
    __tablename__ = "facility_services"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    price = Column(Numeric(12, 2), nullable=True)
    unit = Column(String(32), nullable=True)

    __table_args__ = (
        Index("ix_facility_services_company_active", "company_id", "is_active"),
    )


class Room(BaseModel):
    __tablename__ = "facility_rooms"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    floor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_floors.id", ondelete="RESTRICT"),
        nullable=False,
    )
    room_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_room_types.id", ondelete="SET NULL"),
        nullable=True,
    )
    capacity = Column(Integer, nullable=False)
    status = Column(
        Enum(RoomStatus, name="room_status", native_enum=True),
        nullable=False,
        default=RoomStatus.available,
    )
    is_active = Column(Boolean, nullable=False, default=True)

    # ERP-529 — floor-plan position/size, in the editor canvas's own arbitrary
    # units (the frontend decides whether that is px, %, or grid cells; the
    # backend only persists the numbers). All four are nullable: a room that
    # has never been placed on a floor plan simply has no coordinates.
    layout_top = Column(Numeric(10, 2), nullable=True)
    layout_left = Column(Numeric(10, 2), nullable=True)
    layout_width = Column(Numeric(10, 2), nullable=True)
    layout_height = Column(Numeric(10, 2), nullable=True)

    floor = relationship("Floor", back_populates="rooms")
    room_type = relationship("RoomType", back_populates="rooms")
    amenities = relationship(
        "Amenity",
        secondary="facility_room_amenity_links",
        back_populates="rooms",
        passive_deletes=True,
    )
    reservation_lines = relationship(
        "FacilityReservationLine", back_populates="room", passive_deletes=True
    )
    species_capacities = relationship(
        "RoomSpeciesCapacity", back_populates="room", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint("capacity > 0", name="ck_facility_rooms_capacity_positive"),
        Index("ix_facility_rooms_company_floor", "company_id", "floor_id"),
        Index("ix_facility_rooms_company_status", "company_id", "status"),
    )


class RoomAmenityLink(BaseModel):
    __tablename__ = "facility_room_amenity_links"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    amenity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_amenities.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("room_id", "amenity_id", name="uq_facility_room_amenity"),
    )


class RoomSpeciesCapacity(BaseModel):
    """This room holds up to `capacity` of `species_id`. The true occupancy
    denominator when a reservation's species matches one of these rows;
    Room.capacity is the fallback when no species-specific row exists."""

    __tablename__ = "facility_room_species_capacities"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    # HR owns hr_species. No ORM relationship() across the module boundary,
    # per this module's established convention (see FacilityReservation.
    # species_id) -- reads go through a direct company-scoped query in
    # services.py. RESTRICT (not SET NULL, unlike the reservation's own
    # optional species_id): a capacity row with no species would be
    # meaningless, so deleting a referenced HR species must fail loudly.
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="RESTRICT"),
        nullable=False,
    )
    capacity = Column(Integer, nullable=False)

    room = relationship("Room", back_populates="species_capacities")

    __table_args__ = (
        CheckConstraint(
            "capacity > 0", name="ck_facility_room_species_capacities_positive"
        ),
        UniqueConstraint(
            "room_id", "species_id", name="uq_facility_room_species_capacity"
        ),
    )


class ConnectionType(str, enum.Enum):
    door = "door"
    hallway = "hallway"
    adjacent = "adjacent"


class RoomConnection(BaseModel):
    """An edge between two rooms on a floor plan (ERP-529).

    The pair is undirected — "A connects to B" and "B connects to A" are the
    same fact — but Postgres has no unordered-pair unique index. Rather than a
    functional index on LEAST/GREATEST (which would have to cast UUIDs to text
    and would still let the application write either order), the pair is
    *normalized in the service layer*: create_room_connection always stores the
    lexicographically smaller UUID as room_a_id. That makes the plain
    UniqueConstraint below a real unordered-pair constraint, and keeps the
    stored orientation stable for the editor's read path.
    """

    __tablename__ = "facility_room_connections"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    room_a_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    room_b_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    connection_type = Column(
        Enum(ConnectionType, name="facility_connection_type", native_enum=True),
        nullable=False,
        default=ConnectionType.door,
    )

    __table_args__ = (
        CheckConstraint(
            "room_a_id <> room_b_id",
            name="ck_facility_room_connections_distinct_rooms",
        ),
        UniqueConstraint(
            "room_a_id", "room_b_id", name="uq_facility_room_connection_pair"
        ),
        Index("ix_facility_room_connections_company_room_a", "company_id", "room_a_id"),
        Index("ix_facility_room_connections_company_room_b", "company_id", "room_b_id"),
    )


# ---------------------------------------------------------------------------
# ERP-502 — Facility Reservations & Reservation Lines
# ---------------------------------------------------------------------------


class ReservationState(str, enum.Enum):
    draft = "draft"
    tentative = "tentative"
    confirm = "confirm"
    done = "done"
    cancel = "cancel"


class StudyType(str, enum.Enum):
    in_life = "in_life"
    histo = "histo"


class LineState(str, enum.Enum):
    unassigned = "unassigned"
    tentative = "tentative"
    assigned = "assigned"


class NecropsyGroup(str, enum.Enum):
    main = "main"
    recovery = "recovery"


class NecropsySex(str, enum.Enum):
    male = "male"
    female = "female"
    both = "both"


class FacilitySequence(BaseModel):
    """Persistent per-company reservation-number counter — row-locked on allocation."""

    __tablename__ = "facility_sequences"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence_code = Column(String(8), nullable=False, default="RES")
    sequence_number = Column(Integer, nullable=False, default=0)

    __table_args__ = (Index("ix_facility_sequences_company_id", "company_id"),)


class FacilityReservation(Chattered, BaseModel):
    __tablename__ = "facility_reservations"
    __chatter_model__ = "facility.reservation"
    # The booking facts a coordinator or QA reviewer asks "who changed this,
    # and when?" about. Free-text notes and the route counts stay out — they
    # are working detail, not booking terms.
    __chatter_track__ = {
        "state": "Status",
        "partner_id": "Sponsor",
        "checkin_date": "Check-in",
        "checkout_date": "Check-out",
        "no_of_test_systems": "No. of Test Systems",
        "species_id": "Species",
        "is_study_related": "Study Related",
        "study_reference_id": "Study",
        "study_number": "Study Number",
        "none_study_number": "Reference Number",
        "study_type": "Study Type",
        "study_director": "Study Director",
        "coordinator": "Coordinator",
        "lead_technician": "Lead Technician",
        "invoice_id": "Invoice",
    }
    __chatter_labels__ = {
        "state": {"confirm": "Confirmed", "cancel": "Cancelled"},
        "study_type": {"in_life": "In-Life", "histo": "Histo"},
    }

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    reservation_no = Column(String(32), nullable=False)
    # Nullable since ERP-500's "Is Study Related" toggle: the Sponsor is only
    # required when is_study_related is true. Requiredness is conditional, so it
    # cannot live in the DB constraint — services._validate_study_related_
    # requirements() is the single enforcement point (create + update).
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=True,
    )
    checkin_date = Column(Date, nullable=False)
    checkout_date = Column(Date, nullable=False)
    no_of_test_systems = Column(Integer, nullable=False, default=0)
    # HR owns the species catalog (hr_species / api.v1.hr.models.Species). No
    # ORM relationship() is declared across the module boundary — this module's
    # established pattern for cross-module reads is a direct company-scoped
    # query (see services._check_leave_conflicts / _species_names_by_id).
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="SET NULL"),
        nullable=True,
    )
    state = Column(
        Enum(ReservationState, name="facility_reservation_state", native_enum=True),
        nullable=False,
        default=ReservationState.draft,
    )
    # Points into Study Radar (sr_study), one-way -- nothing in Study Radar's
    # models points back. Nullable / SET NULL: a reservation is a booking
    # record that must outlive a deleted study, same reasoning as
    # SubstanceUsage.study_id in substance_tracker (the other module that
    # references sr_study). No ORM relationship() is declared across the
    # module boundary, per this module's existing convention for cross-module
    # reads (see species_id above) -- reads go through a direct
    # company-scoped query in services.py.
    study_reference_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Legacy Odoo's `is_study` — most bookings in this vivarium are tied to a
    # formal study, so the default is True and the study fields (sponsor,
    # number, type) are then mandatory. When False the booking instead carries
    # `none_study_number`, legacy's own free-reference field.
    is_study_related = Column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    study_number = Column(String(64), nullable=True)
    # Same width as study_number — it stands in for one, per legacy parity.
    none_study_number = Column(String(64), nullable=True)
    study_type = Column(
        Enum(StudyType, name="facility_study_type", native_enum=True), nullable=True
    )
    # Plain manually-entered snapshot text, matching legacy's own Char fields —
    # Kamilora has no Study module to source these from either, so they are
    # deliberately *not* FKs to users/employees (a reservation records who was
    # named at booking time, which must not silently change afterwards).
    study_director = Column(String(255), nullable=True)
    coordinator = Column(String(255), nullable=True)
    lead_technician = Column(String(255), nullable=True)
    # Made by New Planning (study planner, 2026-12-01): its dates, housing
    # rooms and animal numbers are set from the plan each time it is applied.
    dates_from_plan = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    route_sc_count = Column(Integer, nullable=False, default=0)
    route_iv_count = Column(Integer, nullable=False, default=0)
    route_po_count = Column(Integer, nullable=False, default=0)
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Idempotency guard for facility.send_reservation_reminders (ERP-518),
    # mirroring CalendarAlarm.last_fired_at's guard pattern.
    reminder_sent_at = Column(DateTime(timezone=True), nullable=True)

    partner = relationship("Partner")
    lines = relationship(
        "FacilityReservationLine", back_populates="reservation", passive_deletes=True
    )
    service_links = relationship(
        "FacilityReservationServiceLink",
        back_populates="reservation",
        passive_deletes=True,
    )
    color_schemes = relationship(
        "FacilityReservationColorScheme",
        back_populates="reservation",
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(
            "checkout_date >= checkin_date",
            name="ck_facility_reservations_checkout_after_checkin",
        ),
        UniqueConstraint(
            "company_id",
            "reservation_no",
            name="uq_facility_reservations_no_per_company",
        ),
        Index("ix_facility_reservations_company_state", "company_id", "state"),
        Index(
            "ix_facility_reservations_company_dates",
            "company_id",
            "checkin_date",
            "checkout_date",
        ),
        Index("ix_facility_reservations_company_active", "company_id", "is_active"),
        Index("ix_facility_reservations_study_reference", "study_reference_id"),
    )


register_chatter_model(
    FacilityReservation, app_name="facility", title_field="reservation_no"
)


class FacilityReservationLine(BaseModel):
    __tablename__ = "facility_reservation_lines"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    reservation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservations.id", ondelete="CASCADE"),
        nullable=False,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="RESTRICT"),
        nullable=False,
    )
    check_in = Column(Date, nullable=False)
    check_out = Column(Date, nullable=False)
    line_state = Column(
        Enum(LineState, name="facility_line_state", native_enum=True),
        nullable=False,
        default=LineState.unassigned,
    )

    reservation = relationship("FacilityReservation", back_populates="lines")
    room = relationship("Room", back_populates="reservation_lines")
    occupancies = relationship(
        "FacilityReservationLineOccupancy",
        back_populates="reservation_line",
        passive_deletes=True,
        order_by="FacilityReservationLineOccupancy.date",
    )

    __table_args__ = (
        CheckConstraint(
            "check_out >= check_in",
            name="ck_facility_reservation_lines_checkout_after_checkin",
        ),
        Index(
            "ix_facility_reservation_lines_overlap",
            "company_id",
            "room_id",
            "check_in",
            "check_out",
        ),
    )


class FacilityReservationLineOccupancy(BaseModel):
    """How many test systems are actually present in a line's room on a given
    day. Seeded once at line creation from the reservation's own
    `no_of_test_systems`, then independently editable per date -- a line's
    check_in/check_out never change post-creation (no endpoint edits them),
    but the day-to-day headcount within that span can."""

    __tablename__ = "facility_reservation_line_occupancies"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    reservation_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservation_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    date = Column(Date, nullable=False)
    test_system_count = Column(Integer, nullable=False, default=0)

    reservation_line = relationship(
        "FacilityReservationLine", back_populates="occupancies"
    )

    __table_args__ = (
        CheckConstraint(
            "test_system_count >= 0",
            name="ck_facility_reservation_line_occupancies_nonneg",
        ),
        UniqueConstraint(
            "reservation_line_id",
            "date",
            name="uq_facility_reservation_line_occupancy_date",
        ),
        Index(
            "ix_facility_reservation_line_occupancies_line_date",
            "reservation_line_id",
            "date",
        ),
    )


class FacilityNecropsyRecord(BaseModel):
    """One removal event against a reservation -- staff record this whenever
    a group of animals/test systems is taken out of the room. Recording one
    is the mechanism that frees up capacity: it reduces this reservation's
    occupancy (FacilityReservationLineOccupancy) from `date` through
    checkout -- see facility/services.py's record_necropsy."""

    __tablename__ = "facility_necropsy_records"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    reservation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    date = Column(Date, nullable=False)
    group = Column(Enum(NecropsyGroup, name="necropsy_group"), nullable=False)
    sex = Column(Enum(NecropsySex, name="necropsy_sex"), nullable=False)
    count_removed = Column(Integer, nullable=False)
    recorded_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "count_removed > 0",
            name="ck_facility_necropsy_records_positive_count",
        ),
    )


class FacilityReservationServiceLink(BaseModel):
    __tablename__ = "facility_reservation_service_links"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    reservation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservations.id", ondelete="CASCADE"),
        nullable=False,
    )
    service_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_services.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantity = Column(Integer, nullable=False, default=1)

    reservation = relationship("FacilityReservation", back_populates="service_links")
    service = relationship("Service")

    __table_args__ = (
        Index(
            "ix_facility_reservation_service_links_reservation",
            "company_id",
            "reservation_id",
        ),
    )


class FacilityReservationColorScheme(BaseModel):
    """Study number → hex color, entered on a reservation but consumed by
    study number *as text*, company-wide.

    That split is legacy's own shape, deliberately preserved: the row is
    authored against one reservation (which is where a coordinator has the
    study number in hand), but every consumer resolves a color by matching the
    study number string — so two reservations sharing a study number share its
    color without either having to re-enter it. A reservation's *own* row
    takes precedence over that shared lookup, though, so two reservations on
    one study can each show their own colour; the by-text match is only the
    fallback for a reservation with no row of its own. See
    services._study_colors_by_reservation.
    """

    __tablename__ = "facility_reservation_color_schemes"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    reservation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservations.id", ondelete="CASCADE"),
        nullable=False,
    )
    study_number = Column(String(64), nullable=False)
    # `#RRGGBB`, validated by ColorSchemeCreate's pattern — stored as the plain
    # hex text a native <input type="color"> emits, exactly as legacy did.
    color = Column(String(7), nullable=False)

    reservation = relationship("FacilityReservation", back_populates="color_schemes")

    __table_args__ = (
        Index(
            "ix_facility_reservation_color_schemes_reservation",
            "company_id",
            "reservation_id",
        ),
        # The by-text lookup path (_study_color_by_number) — company-scoped,
        # never keyed on reservation_id.
        Index(
            "ix_facility_reservation_color_schemes_study",
            "company_id",
            "study_number",
        ),
    )


# ---------------------------------------------------------------------------
# ERP-510 — Facility Tasks
# ---------------------------------------------------------------------------


class FacilityTaskType(BaseModel):
    """A thin overlay on an HR training skill, not a catalog of its own.

    HR's `hr_training_skills` (api.v1.hr.models.TrainingSkill) is the single
    source of truth for a task's identity/name; this table exists only to hang
    the one attribute HR has no column for — `default_duration_minutes`, which
    is load-bearing for computing every generated occurrence's end time. One
    overlay row per skill per company, enforced by the unique constraint below.

    No ORM relationship() spans the module boundary (see FacilityReservation
    .species_id for the same reasoning); the display name is resolved with a
    batched, company-scoped query in services._task_type_names_by_id.
    """

    __tablename__ = "facility_task_types"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # RESTRICT: a skill that a facility task type depends on must not be
    # deletable out from under it via HR's own training-config screens.
    skill_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_training_skills.id", ondelete="RESTRICT"),
        nullable=False,
    )
    default_duration_minutes = Column(Integer, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_facility_task_types_company_active", "company_id", "is_active"),
        UniqueConstraint(
            "company_id", "skill_id", name="uq_facility_task_type_skill_per_company"
        ),
    )


class FacilityTask(BaseModel):
    __tablename__ = "facility_tasks"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    reservation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservations.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_task_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Set when this task is one occurrence materialized from a schedule
    # detail's recurrence pattern (ERP-521); null for standalone tasks created
    # directly through POST /facility/tasks. SET NULL rather than CASCADE: a
    # deleted schedule template must not erase the work-history rows its
    # occurrences represent.
    schedule_detail_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_schedule_details.id", ondelete="SET NULL"),
        nullable=True,
    )
    scheduled_start = Column(DateTime(timezone=True), nullable=False)
    scheduled_end = Column(DateTime(timezone=True), nullable=False)
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Written by the study planner (planner/apply.py): the plan that last
    # wrote this occurrence and the engine's task id, so applying the plan
    # again moves, adds and removes occurrences instead of duplicating them.
    # NULL on every hand-made task.
    plan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_study_plans.id", ondelete="SET NULL"),
        nullable=True,
    )
    plan_key = Column(String(200), nullable=True)
    # Phase 4 (study planner): the kind of work as the planner saw it
    # (dosing, necropsy, routine, procedure...), for when a task counts as
    # missed; and how the work went, recorded by the person on it - started,
    # done (which also completes it, below) or not done with a reason. Every
    # entry is kept in facility_task_checkins.
    plan_kind = Column(String(16), nullable=True)
    progress = Column(String(16), nullable=True)
    progress_reason = Column(String(40), nullable=True)
    progress_note = Column(String(1000), nullable=True)
    progress_at = Column(DateTime(timezone=True), nullable=True)
    progress_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Waives the skill/competency gate (services.check_task_competency) for
    # this occurrence — legacy's "Non-Skilled Task?" checkbox. Copied from the
    # parent schedule detail when materialized, set directly for a standalone
    # task. Deliberately *not* a `force`-style override: it is a property of
    # the work itself, decided once, never a per-assignment escape hatch.
    is_non_skilled = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # ERP-527 — mark-complete from the technician's "My Tasks" dashboard.
    # Completion is a facility-owned fact (Calendar has no notion of a done
    # event), so unlike attendance it lives in columns here.
    is_completed = Column(Boolean, nullable=False, default=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    reservation = relationship("FacilityReservation")
    task_type = relationship("FacilityTaskType")
    room = relationship("Room")
    schedule_detail = relationship("FacilityScheduleDetail", back_populates="tasks")
    # Named: progress_by_id is a second link to users (study planner, phase 4).
    completed_by = relationship("User", foreign_keys=[completed_by_id])

    __table_args__ = (
        CheckConstraint(
            "scheduled_end >= scheduled_start",
            name="ck_facility_tasks_end_after_start",
        ),
        Index("ix_facility_tasks_company_reservation", "company_id", "reservation_id"),
        Index("ix_facility_tasks_company_room", "company_id", "room_id"),
        Index(
            "ix_facility_tasks_company_schedule_detail",
            "company_id",
            "schedule_detail_id",
        ),
        Index(
            "ix_facility_tasks_reservation_plan_key",
            "reservation_id",
            "plan_key",
            postgresql_where=text("plan_key IS NOT NULL"),
        ),
    )


# ---------------------------------------------------------------------------
# ERP-513 / ERP-515 — Schedule Details & Facility Config (Sprint 4)
# ---------------------------------------------------------------------------


class SchedulePattern(str, enum.Enum):
    single = "single"
    every_day = "every_day"
    weekdays_only = "weekdays_only"
    custom = "custom"


class FacilityScheduleDetail(BaseModel):
    """Which people are assigned to a task, on what pattern — the
    *template/default* personnel list captured at scheduling time. Real
    per-occurrence attendance is a CalendarAttendee row on the occurrence's
    FacilityTask event (ERP-534), never a facility-owned column; see EPIC
    ERP-500 architectural decision #6. `personnel_links` is therefore the
    *expected* headcount for each generated occurrence, and the occurrence's
    CalendarAttendee rows are the *actual* one."""

    __tablename__ = "facility_schedule_details"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    reservation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_reservations.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_task_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    no_of_test_systems = Column(Integer, nullable=False, default=1)
    dosing_interval_minutes = Column(Integer, nullable=True)
    # Study planner (planner/apply.py). A generated detail names its own room
    # and duration (the engine's minutes for the animals it covers) instead
    # of the reservation's first room and the Task Type's default; plan_key
    # identifies the procedure line it was made from. All NULL when hand-made.
    plan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_study_plans.id", ondelete="SET NULL"),
        nullable=True,
    )
    plan_key = Column(String(200), nullable=True)
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    duration_minutes = Column(Integer, nullable=True)
    schedule_pattern = Column(
        Enum(SchedulePattern, name="facility_schedule_pattern", native_enum=True),
        nullable=False,
        default=SchedulePattern.single,
    )
    selected_dates = Column(JSON, nullable=True)
    # The pattern's explicit anchor/first-occurrence date, chosen by the
    # coordinator and validated against the reservation's
    # [checkin_date, checkout_date] window. Required by the API for
    # single/every_day/weekdays_only; NULL for `custom`, whose anchor is
    # min(selected_dates) instead. Also NULL on rows created before this
    # column existed, which _schedule_detail_base_date falls back to the
    # reservation's checkin_date for.
    start_date = Column(Date, nullable=True)
    start_time = Column(Time, nullable=False)
    # Bypasses check_personnel_availability()'s leave/calendar/hour-cap checks
    # for this schedule detail's assignments — mirrors CalendarEvent.allow_overtime.
    allow_overtime = Column(Boolean, nullable=False, default=False)
    # Waives the skill/competency gate (services.check_task_competency) for
    # this schedule detail, every FacilityTask materialized from it, and every
    # FacilityChildTask hanging off it — legacy's "Non-Skilled Task?"
    # checkbox. Child tasks carry no flag of their own: they always inherit
    # this one through their (NOT NULL, CASCADE) schedule_detail_id.
    is_non_skilled = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The anchor/base event for this schedule detail's occurrence pattern
    # (ERP-521) — for every_day/weekdays_only this is the recurrence's base
    # event (siblings are queryable via Calendar's own recurrence_id, not a
    # facility-owned list); for custom it's the first of several standalone
    # events (see generate_schedule_detail_occurrences).
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )

    reservation = relationship("FacilityReservation")
    task_type = relationship("FacilityTaskType")
    # One FacilityTask per materialized occurrence (ERP-521 + ERP-534).
    tasks = relationship(
        "FacilityTask", back_populates="schedule_detail", passive_deletes=True
    )
    personnel_links = relationship(
        "FacilitySchedulePersonnelLink",
        back_populates="schedule_detail",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index(
            "ix_facility_schedule_details_company_reservation",
            "company_id",
            "reservation_id",
        ),
        Index(
            "ix_facility_schedule_details_reservation_plan_key",
            "reservation_id",
            "plan_key",
            postgresql_where=text("plan_key IS NOT NULL"),
        ),
    )


class FacilitySchedulePersonnelLink(BaseModel):
    __tablename__ = "facility_schedule_personnel_links"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    schedule_detail_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_schedule_details.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    is_primary = Column(Boolean, nullable=False, default=False)

    schedule_detail = relationship(
        "FacilityScheduleDetail", back_populates="personnel_links"
    )

    __table_args__ = (
        UniqueConstraint(
            "schedule_detail_id", "user_id", name="uq_facility_schedule_personnel"
        ),
    )


# ---------------------------------------------------------------------------
# ERP-516 — Employee Schedule Alert (Sprint 5)
# ---------------------------------------------------------------------------
#
# Daily/weekly over-scheduling caps (ERP-515) now live on HR's Employee
# record (max_daily_hours/max_weekly_hours, default 8/40) rather than a
# shared FacilityConfig row — legacy parity with hr.employee.base, and it
# lets one person's cap differ from another's. See services.py's
# _check_and_flag_hour_caps for the read side.


class AlertType(str, enum.Enum):
    daily_exceeded = "daily_exceeded"
    weekly_exceeded = "weekly_exceeded"


class AlertState(str, enum.Enum):
    new = "new"
    notified = "notified"
    acknowledged = "acknowledged"
    resolved = "resolved"


class FacilityEmployeeScheduleAlert(BaseModel):
    __tablename__ = "facility_employee_schedule_alerts"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    employee_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Denormalized from HR's org chart at alert-creation time — a later
    # manager change does not retroactively rewrite past alerts.
    manager_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Nullable: the hour-cap check that raises this alert (ERP-515) runs at
    # ScheduleDetail creation, before any CalendarAttendee/event exists for
    # that specific occurrence — there is often no single triggering event.
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    alert_type = Column(
        Enum(AlertType, name="facility_alert_type", native_enum=True), nullable=False
    )
    scheduled_hours = Column(Numeric(6, 2), nullable=False)
    max_hours = Column(Numeric(6, 2), nullable=False)
    week_start_date = Column(Date, nullable=False)
    state = Column(
        Enum(AlertState, name="facility_alert_state", native_enum=True),
        nullable=False,
        default=AlertState.new,
    )

    __table_args__ = (
        Index(
            "ix_facility_alerts_company_employee_state",
            "company_id",
            "employee_user_id",
            "state",
        ),
        Index(
            "ix_facility_alerts_company_manager_state",
            "company_id",
            "manager_user_id",
            "state",
        ),
    )


# ---------------------------------------------------------------------------
# ERP-519 — Dosing Interval Groups (Sprint 6)
# ---------------------------------------------------------------------------


class FacilityScheduleGroup(BaseModel):
    __tablename__ = "facility_schedule_groups"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    schedule_detail_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_schedule_details.id", ondelete="CASCADE"),
        nullable=False,
    )
    group_label = Column(String(64), nullable=False)
    group_size = Column(Integer, nullable=False)
    computed_start_offset_minutes = Column(Integer, nullable=False)

    schedule_detail = relationship("FacilityScheduleDetail")

    __table_args__ = (
        Index(
            "ix_facility_schedule_groups_company_detail",
            "company_id",
            "schedule_detail_id",
        ),
    )


# ---------------------------------------------------------------------------
# ERP-520 — Child Task & Blood Collection Sub-Records (Sprint 6)
# ---------------------------------------------------------------------------


class ChildTaskKind(str, enum.Enum):
    general = "general"
    blood_collection = "blood_collection"


class TimeUnit(str, enum.Enum):
    minutes = "minutes"
    hours = "hours"


class RelativeTo(str, enum.Enum):
    before_dose = "before_dose"
    after_dose = "after_dose"


class FacilityChildTask(BaseModel):
    __tablename__ = "facility_child_tasks"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    schedule_detail_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_schedule_details.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(
        Enum(ChildTaskKind, name="facility_child_task_kind", native_enum=True),
        nullable=False,
        default=ChildTaskKind.general,
    )
    task_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_task_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # blood_collection only — enforced at the application layer (ERP-520 AC),
    # not a DB constraint, mirroring the rest of this module's validation style.
    time_point_value = Column(Integer, nullable=True)
    time_point_unit = Column(
        Enum(TimeUnit, name="facility_time_unit", native_enum=True), nullable=True
    )
    relative_to = Column(
        Enum(RelativeTo, name="facility_relative_to", native_enum=True), nullable=True
    )
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The coordinator's chosen start (general) or the offset-computed start
    # (blood_collection), same DateTime(timezone=True) pattern as
    # FacilityTask.scheduled_start/end — kept as real columns rather than
    # derived-only-from-the-event so a listing never has to join out to
    # Calendar just to show when this task actually runs.
    scheduled_start = Column(DateTime(timezone=True), nullable=False)
    scheduled_end = Column(DateTime(timezone=True), nullable=False)
    # Whether creation bypassed the leave/calendar half of
    # check_personnel_availability for this task's assignees — mirrors
    # FacilityScheduleDetail.allow_overtime, kept as a real column for the
    # same audit/display reason (so a coordinator reviewing the task later
    # can see the override happened, not just that it currently exists).
    allow_overtime = Column(Boolean, nullable=False, default=False)
    # "No certification required" for this child task alone — waives the
    # skill/competency gate for its assignees, like FacilityTask.is_non_skilled.
    # The parent schedule detail's own flag still waives it for every child
    # task under it; this lets a coordinator waive one blood collection or
    # child task without waiving the whole schedule (legacy's per-event flag).
    is_non_skilled = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # ERP-527 — same mark-complete columns as FacilityTask; a child task is an
    # independently completable unit of work in the technician's day.
    is_completed = Column(Boolean, nullable=False, default=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    schedule_detail = relationship("FacilityScheduleDetail")
    task_type = relationship("FacilityTaskType")
    completed_by = relationship("User")
    personnel_links = relationship(
        "FacilityChildTaskPersonnelLink",
        back_populates="child_task",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index(
            "ix_facility_child_tasks_company_detail",
            "company_id",
            "schedule_detail_id",
        ),
    )


class FacilityChildTaskPersonnelLink(BaseModel):
    __tablename__ = "facility_child_task_personnel_links"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    child_task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_child_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    child_task = relationship("FacilityChildTask", back_populates="personnel_links")

    __table_args__ = (
        UniqueConstraint(
            "child_task_id", "user_id", name="uq_facility_child_task_personnel"
        ),
    )
