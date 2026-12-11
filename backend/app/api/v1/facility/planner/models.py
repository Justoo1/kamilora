"""Study planner tables (docs/FACILITY_STUDY_PLANNER_DESIGN.md, section 4).

A reservation's study design is read by the engine into a study model with
questions; the model is reviewed, answered and approved here before any work
is generated from it. Every change is kept: designs are never overwritten (a
new import supersedes the old row), and every version of the model is copied
into ``facility_design_analysis_versions``. The reservation's Chatter carries
the readable audit trail.
"""

from sqlalchemy import (
    DDL,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from core.model import BaseModel

DESIGN_SOURCE_FILE = "file"
DESIGN_SOURCE_SALE_ORDER = "sale_order"

ANALYSIS_REVIEW = "review"
ANALYSIS_APPROVED = "approved"


class FacilityStudyDesign(BaseModel):
    """One imported study design for a reservation. The current design is the
    one with ``superseded_at`` NULL (at most one per reservation); importing
    another supersedes it, so the design every model version was read from
    stays on record."""

    __tablename__ = "facility_study_designs"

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
    # "file" (an upload) or "sale_order" (the study's confirmed sales order).
    source_kind = Column(String(16), nullable=False)
    sale_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Which parts of the order are the design: {"additional_info": bool,
    # "line_ids": [..] | null}; null = Additional info and every line.
    source_choice = Column(JSONB, nullable=True)
    filename = Column(String(255), nullable=True)
    mime_type = Column(String(127), nullable=True)
    file_backend = Column(String(16), nullable=True)
    file_key = Column(String(512), nullable=True)
    file_size = Column(Integer, nullable=True)
    # The design as text: the sales order's text, or nothing for a file (the
    # file itself is read, so a Word table keeps its merged cells).
    design_text = Column(Text, nullable=True)
    # SHA-256 of the file bytes, or of the normalised text.
    checksum = Column(String(64), nullable=False)
    title = Column(String(255), nullable=True)
    imported_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    superseded_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "uq_facility_study_design_current",
            "reservation_id",
            unique=True,
            postgresql_where=text("superseded_at IS NULL"),
        ),
        Index("ix_facility_study_designs_reservation", "reservation_id"),
    )


class FacilityDesignAnalysis(BaseModel):
    """The study model read from a reservation's current design, its answers
    and its approval. One per reservation; re-reading keeps the answers to
    questions that still exist."""

    __tablename__ = "facility_design_analyses"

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
    design_id = Column(
        UUID(as_uuid=True),
        # CASCADE: a design is only ever deleted with its reservation, and
        # then everything read from it goes too (RESTRICT / NO ACTION would
        # trip mid-cascade).
        ForeignKey("facility_study_designs.id", ondelete="CASCADE"),
        nullable=False,
    )
    # "review" or "approved".
    status = Column(String(16), nullable=False, default=ANALYSIS_REVIEW)
    engine_version = Column(Integer, nullable=False)
    design_html = Column(Text, nullable=False)
    model = Column(JSONB, nullable=False)
    # {question id: {"answer", "by", "at", "default"?}}
    answers = Column(JSONB, nullable=False, default=dict)
    version = Column(Integer, nullable=False, default=1)
    approved_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "reservation_id", name="uq_facility_design_analysis_reservation"
        ),
    )


class FacilityDesignAnalysisVersion(BaseModel):
    """Every version of a study model and its answers, with why it changed
    (read, reread, edit, answer, approve) and who changed it. Rows are only
    ever added; no route updates or deletes them."""

    __tablename__ = "facility_design_analysis_versions"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    analysis_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_design_analyses.id", ondelete="CASCADE"),
        nullable=False,
    )
    design_id = Column(
        UUID(as_uuid=True),
        # CASCADE: a design is only ever deleted with its reservation, and
        # then everything read from it goes too (RESTRICT / NO ACTION would
        # trip mid-cascade).
        ForeignKey("facility_study_designs.id", ondelete="CASCADE"),
        nullable=False,
    )
    version = Column(Integer, nullable=False)
    reason = Column(String(16), nullable=False)
    note = Column(String(500), nullable=True)
    model = Column(JSONB, nullable=False)
    answers = Column(JSONB, nullable=False, default=dict)
    changed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "analysis_id", "version", name="uq_facility_design_analysis_version"
        ),
    )


class FacilityProcedureLibraryEntry(BaseModel):
    """A company's change to one entry of the built-in procedure library (or a
    procedure of its own). The entry replaces the built-in one with the same
    key, field by field."""

    __tablename__ = "facility_procedure_library"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    key = Column(String(64), nullable=False)
    entry = Column(JSONB, nullable=False)
    active = Column(Boolean, nullable=False, default=True, server_default="true")
    updated_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "key", name="uq_facility_procedure_library_key"),
    )


# ── Phase 2: dates and applying the plan ────────────────────────────────────


class FacilityWorkKind(BaseModel):
    """A kind of work the design reader names (the procedure library's
    ``skill``: "Dosing", "Blood collection", "Necropsy"…) mapped to the
    Facility Task Type that does it, and optionally the room its work goes to
    until rooms are planned (phase 3)."""

    __tablename__ = "facility_work_kinds"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    # The library's own words, matched exactly (case-insensitive).
    skill = Column(String(64), nullable=False)
    task_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_task_types.id", ondelete="SET NULL"),
        nullable=True,
    )
    default_room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Phase 3. Anyone in the technical pool (the Facility Technician group) may
    # do it, trained or not (cage changes, cleaning, restraint).
    no_training = Column(Boolean, nullable=False, default=False, server_default="false")
    # Its Training Skill doesn't depend on the species: approved Hands-On
    # Training for any species qualifies.
    any_species = Column(Boolean, nullable=False, default=False, server_default="false")
    updated_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "skill", name="uq_facility_work_kind_skill"),
    )


class FacilityHoliday(BaseModel):
    """A holiday or closure day: necropsies are kept off it."""

    __tablename__ = "facility_holidays"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    day = Column(Date, nullable=False)
    name = Column(String(120), nullable=False)

    __table_args__ = (
        UniqueConstraint("company_id", "day", name="uq_facility_holiday_day"),
    )


PLAN_SAVED = "saved"
PLAN_APPLIED = "applied"


class FacilityStudyPlan(BaseModel):
    """A dated plan worked out from an approved study model: its first dose,
    its settings, the engine's dated tasks, and when it was applied. Rows are
    only added; the reservation's plan is its latest applied row."""

    __tablename__ = "facility_study_plans"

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
    analysis_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_design_analyses.id", ondelete="CASCADE"),
        nullable=False,
    )
    analysis_version = Column(Integer, nullable=False)
    # One date ("2026-12-07") or one per group ({"1": "2026-12-07", ...}).
    first_dose = Column(JSONB, nullable=False)
    # Times and day offsets the engine used (dose_time, am, pm, ...).
    settings = Column(JSONB, nullable=False, default=dict)
    tasks = Column(JSONB, nullable=False)
    # Why a necropsy may fall on a weekend or holiday, and on which dates.
    necropsy_exception = Column(JSONB, nullable=True)
    status = Column(String(16), nullable=False, default=PLAN_SAVED)
    # What applying it changed: {"created": n, "moved": n, "removed": n, ...}.
    result = Column(JSONB, nullable=True)
    # Phase 3: rooms and people as applied ({slot key: user id}, {event key:
    # [room ids]}), so the next plan keeps the same people where it can.
    staffing = Column(JSONB, nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    applied_at = Column(DateTime(timezone=True), nullable=True)


# ── Phase 3: rooms and staff ────────────────────────────────────────────────


class FacilityRoomTaskType(BaseModel):
    """A Room Rule: a Task Type the room may be used for. A room with no rules
    may be used for anything; once it has rules, only for those (Alf, 2026-12-01:
    no rules = every room allowed). Animals are housed in rooms that allow the
    "Animal housing" kind of work's Task Type, or have no rules."""

    __tablename__ = "facility_room_task_types"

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
        index=True,
    )
    task_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_task_types.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("room_id", "task_type_id", name="uq_facility_room_task_type"),
    )


#: Planner settings and their defaults (Alf's ``ss_settings`` / planner levels).
PLANNER_DEFAULTS: dict = {
    "room_turnaround_days": 3,
    "necropsy_suite_daily_limit": 40,
    "animals_per_prosector": 10,
    "routine_block_minutes": 120,
    "procedure_block_minutes": 240,
    "max_task_minutes_per_person": 420,
    "dose_time": "09:00",
    "am": "08:00",
    "pm": "15:00",
    # Optimiser weights: off | low | normal | high.
    "fairness": "normal",
    "stability": "normal",
    "continuity": "normal",
    "preferences": "normal",
    # HR's "approved to train" also qualifies a person (Alf's rule); off = only
    # "competent to perform", as Facility's own assignment check counts.
    "train_counts": True,
}


class FacilityPlannerSettings(BaseModel):
    """One row per company: the planner's settings (anything not stored here
    takes ``PLANNER_DEFAULTS``)."""

    __tablename__ = "facility_planner_settings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    values = Column(JSONB, nullable=False, default=dict)
    updated_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class FacilityPlanPins(BaseModel):
    """What a coordinator chose by hand for a reservation's plan: a person for
    a slot ({"staff": {slot key: user id}}), a room for a task ({"rooms":
    {event key: room id}}). The rest is worked out again from current data."""

    __tablename__ = "facility_plan_pins"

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
        unique=True,
    )
    pins = Column(JSONB, nullable=False, default=dict)
    updated_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


# ── Phase 4: the technician side ────────────────────────────────────────────


class FacilityTaskCheckin(BaseModel):
    """One "started / done / couldn't do" for a task, by the person who did
    it (or recorded for them). Rows are only ever added."""

    __tablename__ = "facility_task_checkins"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # "started" | "done" | "not_done"
    action = Column(String(16), nullable=False)
    reason = Column(String(40), nullable=True)
    note = Column(String(1000), nullable=True)
    # Was the person on the task? Someone else doing it is flagged.
    assigned = Column(Boolean, nullable=False, default=True)
    recorded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Recorded on a room screen with the person's room PIN (else signed in).
    room_screen_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_room_screens.id", ondelete="SET NULL"),
        nullable=True,
    )


class FacilityTaskResponse(BaseModel):
    """A person accepting or declining a task they were planned on, with why.
    The answer itself is their calendar attendee status; this keeps the reason
    and every change. Rows are only ever added."""

    __tablename__ = "facility_task_responses"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # "accepted" | "declined"
    status = Column(String(16), nullable=False)
    reason = Column(String(40), nullable=True)
    note = Column(String(500), nullable=True)


# ── Phase 5: protocols and amendments ───────────────────────────────────────


class FacilityStudyProtocol(BaseModel):
    """A study protocol or amendment uploaded after the design, read with the
    same engine and compared with the study model; the reviewer takes the
    protocol's version of each difference or keeps the design's. The file is
    kept as uploaded."""

    __tablename__ = "facility_study_protocols"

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
    number = Column(Integer, nullable=False)  # 1, 2, ... per reservation
    kind = Column(String(16), nullable=False)  # protocol | amendment
    filename = Column(String(255), nullable=False)
    mime_type = Column(String(127), nullable=True)
    file_backend = Column(String(16), nullable=False)
    file_key = Column(String(512), nullable=False)
    checksum = Column(String(64), nullable=False)
    html = Column(Text, nullable=False)  # the protocol as canonical HTML
    model = Column(JSONB, nullable=False)  # the protocol read as a study model
    facts = Column(JSONB, nullable=False, default=dict)  # dates and notes it states
    status = Column(
        String(16), nullable=False, default="compared"
    )  # compared | reviewed | applied
    choices = Column(
        JSONB, nullable=False, default=dict
    )  # difference id -> protocol | design
    compared_version = Column(Integer, nullable=True)
    applied_version = Column(Integer, nullable=True)
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    applied_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    applied_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "reservation_id", "number", name="uq_facility_study_protocol_number"
        ),
    )


# ── Phase 3 follow-up: consultants and day preferences ──────────────────────


class FacilityConsultantTerms(BaseModel):
    """When a consultant (HR employment type Contractor) can be booked: their
    agreed first and last day and working weekdays, and whether they are used
    only when no trained employee is free."""

    __tablename__ = "facility_consultant_terms"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    available_from = Column(Date, nullable=True)
    available_to = Column(Date, nullable=True)
    # 0 = Monday ... 6 = Sunday; empty = any day.
    weekdays = Column(JSONB, nullable=False, default=list)
    last_resort = Column(Boolean, nullable=False, default=True, server_default="true")
    note = Column(String(200), nullable=True)
    updated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "user_id", name="uq_facility_consultant_terms_user"
        ),
    )


class FacilityStaffPreference(BaseModel):
    """A day someone prefers to work or asked to avoid: a weekday, or one date.
    Never a rule - the optimiser weighs it (Planner settings)."""

    __tablename__ = "facility_staff_preferences"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind = Column(String(8), nullable=False)  # prefer | avoid
    weekday = Column(Integer, nullable=True)  # 0 = Monday
    day = Column(Date, nullable=True)
    note = Column(String(200), nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


# ── Phase 6: general facility work (from Alf Botchway's facility_work) ──────


class FacilityWorkTask(BaseModel):
    """Facility work with no reservation (cleaning, maintenance, checks): once
    (``weekdays`` empty: on ``start_date``) or on set weekdays from
    ``start_date`` to ``end_date`` (open-ended when empty). Retired, not
    deleted: past assignments stay on record."""

    __tablename__ = "facility_work_tasks"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    category = Column(String(20), nullable=False, default="cleaning")
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=True)
    weekdays = Column(JSONB, nullable=False, default=list)  # 0 = Monday; [] = once
    start_time = Column(Time, nullable=False)
    duration_minutes = Column(Integer, nullable=False)
    people_needed = Column(Integer, nullable=False, default=1)
    # Studies can't use the room while the work is on.
    blocks_room = Column(Boolean, nullable=False, default=True, server_default="true")
    notes = Column(Text, nullable=True)
    active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    retired_at = Column(DateTime(timezone=True), nullable=True)


class FacilityWorkAssignment(BaseModel):
    """One person on one day of a facility work task."""

    __tablename__ = "facility_work_assignments"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_work_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day = Column(Date, nullable=False, index=True)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assigned_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "task_id", "day", "user_id", name="uq_facility_work_assignment"
        ),
    )


class FacilityWorkCalendarLink(BaseModel):
    """The calendar entry for one day of a task once it has been published.
    Calendars get facility work only when a planner publishes a date range."""

    __tablename__ = "facility_work_calendar_links"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_work_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day = Column(Date, nullable=False)
    event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    attendee_ids = Column(JSONB, nullable=False, default=list)
    fingerprint = Column(String(64), nullable=False)  # time, place, title as published
    cancelled = Column(Boolean, nullable=False, default=False, server_default="false")

    __table_args__ = (
        UniqueConstraint("task_id", "day", name="uq_facility_work_calendar_link"),
    )


class FacilityWorkAuditEntry(BaseModel):
    """Facility work's audit trail. Append-only: no route changes a row and a
    database trigger refuses UPDATE, DELETE and TRUNCATE. The person is copied
    by name, so an entry reads the same after a rename."""

    __tablename__ = "facility_work_audit_log"

    # No ON DELETE action: nothing may rewrite an audit row.
    company_id = Column(
        UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False, index=True
    )
    occurred_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    user_id = Column(UUID(as_uuid=True), nullable=True)
    user_name = Column(String(255), nullable=False)
    action = Column(String(32), nullable=False)
    summary = Column(Text, nullable=False)
    task_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    details = Column(JSONB, nullable=False, default=dict)


# The same SQL is in the migration; this copy makes create_all (the test
# template) build the trigger too. No "%" anywhere: DDL() formats it.
WORK_AUDIT_FUNCTION = """
CREATE OR REPLACE FUNCTION facility_work_audit_log_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION USING
        MESSAGE = 'facility_work_audit_log is append-only: ' || TG_OP || ' was refused',
        ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;
"""
WORK_AUDIT_ROW_TRIGGER = """
CREATE TRIGGER facility_work_audit_log_no_update_delete
BEFORE UPDATE OR DELETE ON facility_work_audit_log
FOR EACH ROW EXECUTE FUNCTION facility_work_audit_log_immutable();
"""
WORK_AUDIT_TRUNCATE_TRIGGER = """
CREATE TRIGGER facility_work_audit_log_no_truncate
BEFORE TRUNCATE ON facility_work_audit_log
FOR EACH STATEMENT EXECUTE FUNCTION facility_work_audit_log_immutable();
"""

for _ddl in (WORK_AUDIT_FUNCTION, WORK_AUDIT_ROW_TRIGGER, WORK_AUDIT_TRUNCATE_TRIGGER):
    event.listen(
        FacilityWorkAuditEntry.__table__,
        "after_create",
        DDL(_ddl).execute_if(dialect="postgresql"),
    )


# ── Room screens (2026-12-02) ───────────────────────────────────────────────


class FacilityRoomScreen(BaseModel):
    """A tablet enrolled to one room. It holds no Kamilora login: a device key
    (only its SHA-256 is kept) lets it read that room's tasks for the day and
    record check-ins, nothing else. Enrolled with a one-time code; revoked by
    an administrator."""

    __tablename__ = "facility_room_screens"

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
        index=True,
    )
    name = Column(String(120), nullable=False)
    token_hash = Column(String(64), nullable=True, unique=True)
    code_hash = Column(String(64), nullable=True, index=True)
    code_expires_at = Column(DateTime(timezone=True), nullable=True)
    enrolled_at = Column(DateTime(timezone=True), nullable=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class FacilityRoomPin(BaseModel):
    """A person's room PIN: 6 digits, hashed like a password, only for room
    screens and never the same as their e-signature PIN."""

    __tablename__ = "facility_room_pins"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    pin_hash = Column(String(255), nullable=False)


class FacilityRoomPinAttempt(BaseModel):
    """Every room PIN tried on a room screen, right or wrong (lockouts and the
    record). Rows are only ever added."""

    __tablename__ = "facility_room_pin_attempts"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    room_screen_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_room_screens.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id = Column(UUID(as_uuid=True), nullable=True)
    ok = Column(Boolean, nullable=False)
