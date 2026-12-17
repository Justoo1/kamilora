"""Veterinary Care — ORM models.

`vet_*` tables. The core is `VetCase`, the port of Odoo's
`veterinary.care.task`; everything else is the clinical record the addon never
had (see `docs/VETERINARY_PORT_SPEC.md` §2 for the field-by-field mapping and
the deviation log).

Single source of truth with test_management: a weight taken during an exam is
written to `tms_weights` (`VetExamNote.weight_id` points at it), and every
treatment plan mirrors one row into `tms_veterinary_treatments`
(`VetTreatmentPlan.mirror_treatment_id`). The animal's own Records tab stays the
complete history; nothing is typed twice.
"""

import enum

from sqlalchemy import (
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
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

# ── Enums ────────────────────────────────────────────────────────────────


class CasePriority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class CaseState(str, enum.Enum):
    draft = "draft"
    submitted = "submitted"
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


OPEN_CASE_STATES: frozenset[CaseState] = frozenset(
    {CaseState.draft, CaseState.submitted, CaseState.in_progress}
)


class CaseOutcome(str, enum.Enum):
    resolved = "resolved"
    ongoing = "ongoing"
    euthanized = "euthanized"
    died = "died"
    transferred = "transferred"


class CaseSource(str, enum.Enum):
    manual = "manual"
    observation = "observation"
    round = "round"
    endpoint_alert = "endpoint_alert"


class TreatmentRoute(str, enum.Enum):
    po = "po"
    sc = "sc"
    im = "im"
    iv = "iv"
    ip = "ip"
    topical = "topical"
    ophthalmic = "ophthalmic"
    other = "other"


class TreatmentFrequency(str, enum.Enum):
    once = "once"
    sid = "sid"
    bid = "bid"
    tid = "tid"
    qid = "qid"
    q_hours = "q_hours"
    prn = "prn"


class PlanStatus(str, enum.Enum):
    active = "active"
    completed = "completed"
    discontinued = "discontinued"


class DoseStatus(str, enum.Enum):
    due = "due"
    given = "given"
    missed = "missed"
    skipped = "skipped"
    refused = "refused"


class Severity(str, enum.Enum):
    mild = "mild"
    moderate = "moderate"
    severe = "severe"


class ObservationStatus(str, enum.Enum):
    open = "open"
    no_action = "no_action"
    escalated = "escalated"


class EndpointLevel(str, enum.Enum):
    normal = "normal"
    warn = "warn"
    critical = "critical"


class RoundStatus(str, enum.Enum):
    open = "open"
    completed = "completed"
    missed = "missed"


class CheckStatus(str, enum.Enum):
    pending = "pending"
    normal = "normal"
    abnormal = "abnormal"
    not_seen = "not_seen"


def _enum(enum_cls: type[enum.Enum], name: str) -> Enum:
    return Enum(enum_cls, name=name, native_enum=True)


# ── Configuration ────────────────────────────────────────────────────────


class VetCareType(BaseModel):
    """Odoo's hard-coded `care_type` selection, made a per-company list so a
    facility can add "Post-op check" without a deploy. Seeded with the addon's
    eight values (`seed.py`)."""

    __tablename__ = "vet_care_types"

    name = Column(String(80), nullable=False)
    code = Column(String(40), nullable=False)
    # A lucide icon name the frontend knows; anything else falls back.
    icon = Column(String(40), nullable=True)
    color = Column(String(20), nullable=True)
    default_priority = Column(
        _enum(CasePriority, "vet_case_priority_enum"),
        nullable=False,
        default=CasePriority.medium,
    )
    # Hours from request to due. NULL falls back to the addon's own rule
    # (1 day for urgent, 7 otherwise) — see services/cases.py::compute_due_at.
    sla_hours = Column(Integer, nullable=True)
    # A clinical case needs an outcome to complete; grooming does not.
    is_clinical = Column(Boolean, nullable=False, default=False)
    sequence = Column(Integer, nullable=False, default=10)
    active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_vet_care_type_code"),
        CheckConstraint(
            "sla_hours IS NULL OR sla_hours > 0", name="ck_vet_care_type_sla"
        ),
    )


class VetClinicalSign(BaseModel):
    """The tap-chips on a cage-side report ("Hunched", "Not eating", ...).
    `is_critical` signs (moribund, seizure) escalate straight to an urgent
    case."""

    __tablename__ = "vet_clinical_signs"

    name = Column(String(80), nullable=False)
    category = Column(String(40), nullable=False, default="general")
    default_severity = Column(
        _enum(Severity, "vet_severity_enum"), nullable=False, default=Severity.mild
    )
    is_critical = Column(Boolean, nullable=False, default=False)
    sequence = Column(Integer, nullable=False, default=10)
    active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_vet_clinical_sign_name"),
    )


class VetSettings(BaseModel):
    """One row per company. Optional — a company with no row gets the
    defaults in `services/config.py::DEFAULT_SETTINGS`."""

    __tablename__ = "vet_settings"

    endpoint_warn_score = Column(Integer, nullable=False, default=6)
    endpoint_critical_score = Column(Integer, nullable=False, default=10)
    weight_loss_warn_pct = Column(Numeric(5, 2), nullable=False, default=15)
    weight_loss_critical_pct = Column(Numeric(5, 2), nullable=False, default=20)
    round_due_time = Column(Time, nullable=True)
    notify_study_director = Column(Boolean, nullable=False, default=True)
    # The attending veterinarian: unassigned submissions land on them.
    default_assignee_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_vet_settings_company"),
        CheckConstraint(
            "endpoint_critical_score > endpoint_warn_score",
            name="ck_vet_settings_endpoint_order",
        ),
        CheckConstraint(
            "weight_loss_critical_pct > weight_loss_warn_pct",
            name="ck_vet_settings_weight_order",
        ),
    )


class VetRoundRoom(BaseModel):
    """A room that gets a daily health round."""

    __tablename__ = "vet_round_rooms"

    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    due_time = Column(Time, nullable=True)
    active = Column(Boolean, nullable=False, default=True)

    room = relationship("Room", foreign_keys=[room_id], lazy="joined")

    __table_args__ = (
        UniqueConstraint("company_id", "room_id", name="uq_vet_round_room"),
    )


# ── Cases (the ported `veterinary.care.task`) ────────────────────────────


class VetCase(Chattered, BaseModel):
    """One care request and, once a vet takes it, the clinical case it
    becomes."""

    __tablename__ = "vet_cases"
    __chatter_model__ = "veterinary_case"
    # Every user-editable field is tracked, so each edit lands on the case's
    # timeline as old → new with the editor and time (CB-24).
    __chatter_track__ = {
        "state": "Status",
        "assigned_to_id": "Assigned To",
        "priority": "Priority",
        "care_type_id": "Care Type",
        "outcome": "Outcome",
        "diagnosis": "Diagnosis",
        "title": "Summary",
        "description": "Description",
        "request_date": "Request Date",
        "expected_duration_hours": "Expected Duration (h)",
        "scheduled_at": "Scheduled For",
        "room_id": "Room",
        "study_id": "Study",
        "progress_notes": "Progress Notes",
        "completion_notes": "Completion Notes",
    }
    __chatter_labels__ = {
        "state": {"in_progress": "In Progress"},
        "outcome": {"ongoing": "Ongoing / chronic"},
    }

    # `VET00001` — the addon's own sequence shape, kept so imported records
    # keep their numbers.
    number = Column(String(32), nullable=False)
    title = Column(String(255), nullable=True)
    care_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_care_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    priority = Column(
        _enum(CasePriority, "vet_case_priority_enum"),
        nullable=False,
        default=CasePriority.medium,
    )
    state = Column(
        _enum(CaseState, "vet_case_state_enum"),
        nullable=False,
        default=CaseState.draft,
        index=True,
    )
    source = Column(
        _enum(CaseSource, "vet_case_source_enum"),
        nullable=False,
        default=CaseSource.manual,
    )

    requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    request_date = Column(Date, nullable=False)
    assigned_to_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    expected_duration_hours = Column(Numeric(8, 2), nullable=True)
    # Replaces the addon's stored `is_overdue`, which was computed once at
    # write time and never again — a task could not become overdue by the
    # passage of time. Overdue is now `due_at < now()` at query time.
    due_at = Column(DateTime(timezone=True), nullable=True)
    scheduled_at = Column(DateTime(timezone=True), nullable=True)

    description = Column(Text, nullable=False)
    progress_notes = Column(Text, nullable=True)
    diagnosis = Column(Text, nullable=True)
    completion_notes = Column(Text, nullable=True)
    outcome = Column(_enum(CaseOutcome, "vet_case_outcome_enum"), nullable=True)

    submitted_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Defaulted from the primary animal's open study assignment, so a
    # treatment on a study animal can tell its Study Director.
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The To-do the assignee sees in their activity list — Odoo's
    # `activity_schedule('mail.mail_activity_data_todo', ...)`.
    activity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chatter_activities.id", ondelete="SET NULL"),
        nullable=True,
    )

    care_type = relationship("VetCareType", lazy="joined")
    requested_by = relationship("User", foreign_keys=[requested_by_id])
    assigned_to = relationship("User", foreign_keys=[assigned_to_id])
    completed_by = relationship("User", foreign_keys=[completed_by_id])
    room = relationship("Room", foreign_keys=[room_id])
    study = relationship("Study", foreign_keys=[study_id])
    animal_links = relationship(
        "VetCaseAnimal",
        back_populates="case",
        order_by="VetCaseAnimal.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "number", name="uq_vet_case_number"),
        Index("ix_vet_cases_queue", "company_id", "state", "priority"),
        CheckConstraint(
            "expected_duration_hours IS NULL OR expected_duration_hours >= 0",
            name="ck_vet_case_duration",
        ),
    )


register_chatter_model(VetCase, app_name="veterinary", title_field="number")


class VetCaseAnimal(BaseModel):
    """Case ↔ animal. The addon allowed one animal; a cage of five with
    diarrhoea is one request, not five. Position 0 is the primary animal."""

    __tablename__ = "vet_case_animals"

    case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position = Column(Integer, nullable=False, default=0)

    case = relationship("VetCase", back_populates="animal_links")
    test_system = relationship("TestSystem", lazy="joined")

    __table_args__ = (
        UniqueConstraint("case_id", "test_system_id", name="uq_vet_case_animal"),
    )


# ── Clinical record ──────────────────────────────────────────────────────


class VetExamNote(BaseModel):
    """A SOAP note. Signing freezes it; a correction is a new note that
    `amends_id` the original, so the record shows what was believed when."""

    __tablename__ = "vet_exam_notes"

    case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    exam_at = Column(DateTime(timezone=True), nullable=False)
    subjective = Column(Text, nullable=True)
    objective = Column(Text, nullable=True)
    assessment = Column(Text, nullable=True)
    plan = Column(Text, nullable=True)
    temperature_c = Column(Numeric(4, 1), nullable=True)
    heart_rate = Column(Integer, nullable=True)
    respiratory_rate = Column(Integer, nullable=True)
    weight_grams = Column(Numeric(14, 4), nullable=True)
    bcs_score = Column(Numeric(2, 1), nullable=True)
    weight_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_weights.id", ondelete="SET NULL"),
        nullable=True,
    )
    author_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    signed_at = Column(DateTime(timezone=True), nullable=True)
    signed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    amends_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_exam_notes.id", ondelete="SET NULL"),
        nullable=True,
    )

    author = relationship("User", foreign_keys=[author_id])
    signed_by = relationship("User", foreign_keys=[signed_by_id])
    test_system = relationship("TestSystem")

    __table_args__ = (
        CheckConstraint(
            "weight_grams IS NULL OR weight_grams > 0", name="ck_vet_exam_weight"
        ),
        CheckConstraint(
            "bcs_score IS NULL OR (bcs_score >= 1 AND bcs_score <= 5 "
            "AND (bcs_score * 2) = floor(bcs_score * 2))",
            name="ck_vet_exam_bcs_half_steps",
        ),
    )


class VetTreatmentPlan(BaseModel):
    """A prescription: what, how much, how, how often, for how long."""

    __tablename__ = "vet_treatment_plans"

    case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    drug_name = Column(String(255), nullable=False)
    # The pharmacy's veterinary-medicine register, when picked from it.
    substance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_substance.id", ondelete="SET NULL"),
        nullable=True,
    )
    dose = Column(Numeric(12, 4), nullable=True)
    dose_unit = Column(String(20), nullable=True)
    route = Column(_enum(TreatmentRoute, "vet_route_enum"), nullable=False)
    frequency = Column(_enum(TreatmentFrequency, "vet_frequency_enum"), nullable=False)
    # Only for `q_hours`.
    interval_hours = Column(Integer, nullable=True)
    # "08:00,18:00" — defaulted from the frequency, editable per plan.
    dose_times = Column(String(120), nullable=True)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=True)
    instructions = Column(Text, nullable=True)
    prescribed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status = Column(
        _enum(PlanStatus, "vet_plan_status_enum"),
        nullable=False,
        default=PlanStatus.active,
    )
    discontinued_reason = Column(Text, nullable=True)
    discontinued_at = Column(DateTime(timezone=True), nullable=True)
    mirror_treatment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_veterinary_treatments.id", ondelete="SET NULL"),
        nullable=True,
    )

    test_system = relationship("TestSystem")
    prescribed_by = relationship("User", foreign_keys=[prescribed_by_id])
    doses = relationship(
        "VetTreatmentDose",
        back_populates="plan",
        order_by="VetTreatmentDose.due_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name="ck_vet_plan_dates"
        ),
        CheckConstraint("dose IS NULL OR dose > 0", name="ck_vet_plan_dose"),
        CheckConstraint(
            "frequency <> 'q_hours' OR (interval_hours IS NOT NULL "
            "AND interval_hours BETWEEN 1 AND 72)",
            name="ck_vet_plan_interval",
        ),
    )


class VetTreatmentDose(BaseModel):
    """One scheduled administration — a row of the MAR."""

    __tablename__ = "vet_treatment_doses"

    plan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_treatment_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
    )
    due_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(
        _enum(DoseStatus, "vet_dose_status_enum"),
        nullable=False,
        default=DoseStatus.due,
    )
    given_at = Column(DateTime(timezone=True), nullable=True)
    given_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actual_dose = Column(Numeric(12, 4), nullable=True)
    note = Column(Text, nullable=True)

    plan = relationship("VetTreatmentPlan", back_populates="doses")
    given_by = relationship("User", foreign_keys=[given_by_id])

    __table_args__ = (
        # Generation is idempotent on (plan, slot).
        UniqueConstraint("plan_id", "due_at", name="uq_vet_dose_slot"),
        Index("ix_vet_doses_board", "company_id", "due_at", "status"),
    )


# ── Welfare monitoring ───────────────────────────────────────────────────


class VetObservation(Chattered, BaseModel):
    """A cage-side sick-animal report. Triage turns it into a case or closes
    it as "no action"."""

    __tablename__ = "vet_observations"
    __chatter_model__ = "veterinary_observation"
    __chatter_track__ = {"status": "Status", "severity": "Severity"}
    __chatter_labels__ = {"status": {"open": "Awaiting triage"}}

    observed_at = Column(DateTime(timezone=True), nullable=False)
    reported_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    severity = Column(
        _enum(Severity, "vet_severity_enum"), nullable=False, default=Severity.mild
    )
    notes = Column(Text, nullable=True)
    status = Column(
        _enum(ObservationStatus, "vet_observation_status_enum"),
        nullable=False,
        default=ObservationStatus.open,
        index=True,
    )
    case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_cases.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolved_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolution_note = Column(Text, nullable=True)

    reported_by = relationship("User", foreign_keys=[reported_by_id])
    resolved_by = relationship("User", foreign_keys=[resolved_by_id])
    location = relationship("Location", foreign_keys=[location_id])
    room = relationship("Room", foreign_keys=[room_id])
    case = relationship("VetCase", foreign_keys=[case_id])
    animal_links = relationship(
        "VetObservationAnimal", cascade="all, delete-orphan", passive_deletes=True
    )
    sign_links = relationship(
        "VetObservationSign", cascade="all, delete-orphan", passive_deletes=True
    )


register_chatter_model(VetObservation, app_name="veterinary", title_field="id")


class VetObservationAnimal(BaseModel):
    __tablename__ = "vet_observation_animals"

    observation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_observations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    test_system = relationship("TestSystem", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "observation_id", "test_system_id", name="uq_vet_observation_animal"
        ),
    )


class VetObservationSign(BaseModel):
    __tablename__ = "vet_observation_signs"

    observation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_observations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sign_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_clinical_signs.id", ondelete="RESTRICT"),
        nullable=False,
    )

    sign = relationship("VetClinicalSign", lazy="joined")

    __table_args__ = (
        UniqueConstraint("observation_id", "sign_id", name="uq_vet_observation_sign"),
    )


class VetEndpointScore(BaseModel):
    """A humane-endpoint score sheet: six parameters scored 0 (normal) to 3
    (severe), plus the hard stops that mean euthanasia whatever the total."""

    __tablename__ = "vet_endpoint_scores"

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_cases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    scored_at = Column(DateTime(timezone=True), nullable=False)
    scored_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    appearance = Column(SmallInteger, nullable=False, default=0)
    behaviour = Column(SmallInteger, nullable=False, default=0)
    hydration = Column(SmallInteger, nullable=False, default=0)
    respiration = Column(SmallInteger, nullable=False, default=0)
    body_condition = Column(SmallInteger, nullable=False, default=0)
    # Scored from `weight_loss_pct` by the service, never typed.
    weight_loss = Column(SmallInteger, nullable=False, default=0)
    baseline_weight_grams = Column(Numeric(14, 4), nullable=True)
    current_weight_grams = Column(Numeric(14, 4), nullable=True)
    weight_loss_pct = Column(Numeric(6, 2), nullable=True)
    moribund = Column(Boolean, nullable=False, default=False)
    cannot_reach_food_water = Column(Boolean, nullable=False, default=False)
    total = Column(SmallInteger, nullable=False, default=0)
    level = Column(
        _enum(EndpointLevel, "vet_endpoint_level_enum"),
        nullable=False,
        default=EndpointLevel.normal,
    )
    notes = Column(Text, nullable=True)

    scored_by = relationship("User", foreign_keys=[scored_by_id])

    __table_args__ = tuple(
        CheckConstraint(f"{col} BETWEEN 0 AND 3", name=f"ck_vet_endpoint_{col}")
        for col in (
            "appearance",
            "behaviour",
            "hydration",
            "respiration",
            "body_condition",
            "weight_loss",
        )
    )


class VetHealthRound(BaseModel):
    """One room's daily walk-through."""

    __tablename__ = "vet_health_rounds"

    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    round_date = Column(Date, nullable=False)
    due_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(
        _enum(RoundStatus, "vet_round_status_enum"),
        nullable=False,
        default=RoundStatus.open,
    )
    completed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    room = relationship("Room", foreign_keys=[room_id], lazy="joined")
    completed_by = relationship("User", foreign_keys=[completed_by_id])
    checks = relationship(
        "VetRoundCheck",
        back_populates="round",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "room_id", "round_date", name="uq_vet_round_room_day"
        ),
    )


class VetRoundCheck(BaseModel):
    """One animal on one round."""

    __tablename__ = "vet_round_checks"

    round_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_health_rounds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The cage it was in when the round was generated.
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(
        _enum(CheckStatus, "vet_check_status_enum"),
        nullable=False,
        default=CheckStatus.pending,
    )
    checked_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    checked_at = Column(DateTime(timezone=True), nullable=True)
    note = Column(Text, nullable=True)
    observation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_observations.id", ondelete="SET NULL"),
        nullable=True,
    )

    round = relationship("VetHealthRound", back_populates="checks")
    test_system = relationship("TestSystem", lazy="joined")
    location = relationship("Location", foreign_keys=[location_id], lazy="joined")

    __table_args__ = (
        UniqueConstraint("round_id", "test_system_id", name="uq_vet_round_check"),
    )


class VetCaseRecord(BaseModel):
    """A colony record entered from a case: this vaccination, that physical
    exam, was the work of VET00042.

    The record itself is Test Management's (`tms_vaccinations`,
    `tms_physical_exams`, ...) and is addressed here by its kind and id with no
    foreign key, as Chatter and Attachments address theirs: fourteen tables
    cannot share one, and a key from a `tms_*` table back to `vet_cases` would
    turn the one-way dependency round. `kind` is the path segment both
    modules use for the records ("vaccinations", "physical-exams").
    """

    __tablename__ = "vet_case_records"

    case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vet_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind = Column(String(40), nullable=False)
    record_id = Column(UUID(as_uuid=True), nullable=False)

    __table_args__ = (
        # A record is entered from one case.
        UniqueConstraint("kind", "record_id", name="uq_vet_case_record"),
    )


class VetNotificationLog(BaseModel):
    """De-dupes sweep notices so a retried job never sends one twice."""

    __tablename__ = "vet_notification_log"

    kind = Column(String(30), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)
    key = Column(String(64), nullable=False)
    sent_on = Column(Date, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "kind", "res_id", "key", name="uq_vet_notification_log"
        ),
    )
