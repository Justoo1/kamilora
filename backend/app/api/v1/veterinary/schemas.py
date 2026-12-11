"""Veterinary Care request/response schemas."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.validators import MAX_INT, FieldValueError, check_date_order

from .models import (
    CaseOutcome,
    CasePriority,
    CaseSource,
    CaseState,
    CheckStatus,
    DoseStatus,
    EndpointLevel,
    ObservationStatus,
    PlanStatus,
    RoundStatus,
    Severity,
    TreatmentFrequency,
    TreatmentRoute,
)

# Column-matched bounds (CB-06/07/09): a value the column can't hold is a 422
# with a plain message, never a 500 from Postgres.
#: Numeric(12, 4) — doses.
MAX_DOSE = Decimal("99999999.9999")
#: Numeric(14, 4) — weights in grams.
MAX_GRAMS = Decimal("9999999999.9999")
#: Numeric(8, 2) — expected duration in hours.
MAX_HOURS = Decimal("999999.99")


def _required_text(value: str | None, label: str) -> str:
    """Trim; whitespace-only is the normal "required" message."""
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{label} is required.")
    return cleaned


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


class NamedRef(BaseModel):
    id: UUID
    name: str


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)


class BulkFailure(BaseModel):
    id: UUID
    reason: str


class BulkResult(BaseModel):
    done_ids: list[UUID]
    failed: list[BulkFailure]


# ── Animals ──────────────────────────────────────────────────────────────


class AnimalOption(BaseModel):
    """What a picker needs to tell two animals apart at a glance."""

    id: UUID
    name: str
    chip_id: str | None = None
    species: str | None = None
    sex: str | None = None
    location: str | None = None
    room_id: UUID | None = None
    room: str | None = None
    study: NamedRef | None = None
    is_active: bool = True


class WeightPoint(BaseModel):
    weighed_on: date
    grams: Decimal
    bcs_score: Decimal | None = None


class AnimalSummary(AnimalOption):
    """The animal card shown on every case and the clinical history."""

    strain: str | None = None
    date_of_birth: date | None = None
    age_days: int | None = None
    source: str | None = None
    study_director: NamedRef | None = None
    weights: list[WeightPoint] = []
    current_weight_grams: Decimal | None = None
    baseline_weight_grams: Decimal | None = None
    weight_change_pct: Decimal | None = None
    weight_alert: EndpointLevel = EndpointLevel.normal
    latest_bcs: Decimal | None = None
    endpoint_level: EndpointLevel | None = None
    endpoint_total: int | None = None
    open_case_count: int = 0
    active_treatment_count: int = 0


# ── Care types / signs / settings ────────────────────────────────────────


class CareTypeFields(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    icon: str | None = Field(default=None, max_length=40)
    color: str | None = Field(default=None, max_length=20)
    default_priority: CasePriority = CasePriority.medium
    sla_hours: int | None = Field(default=None, gt=0, le=24 * 60)
    is_clinical: bool = False
    sequence: int = Field(default=10, ge=0, le=MAX_INT)
    active: bool = True


class CareTypeBase(CareTypeFields):
    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _required_text(v, "Name")

    @field_validator("icon", "color")
    @classmethod
    def _opt(cls, v: str | None) -> str | None:
        return _optional_text(v)


class CareTypeCreate(CareTypeBase):
    code: str | None = Field(default=None, max_length=40)


class CareTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    icon: str | None = Field(default=None, max_length=40)
    color: str | None = Field(default=None, max_length=20)
    default_priority: CasePriority | None = None
    sla_hours: int | None = Field(default=None, gt=0, le=24 * 60)
    is_clinical: bool | None = None
    sequence: int | None = Field(default=None, ge=0, le=MAX_INT)
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _required_text(v, "Name")

    @field_validator("icon", "color")
    @classmethod
    def _opt(cls, v: str | None) -> str | None:
        return _optional_text(v)


class CareTypeResponse(CareTypeFields):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str


class ClinicalSignFields(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(default="general", min_length=1, max_length=40)
    default_severity: Severity = Severity.mild
    is_critical: bool = False
    sequence: int = Field(default=10, ge=0, le=MAX_INT)
    active: bool = True


class ClinicalSignBase(ClinicalSignFields):
    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _required_text(v, "Name")

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        return _required_text(v, "Group").lower()


class ClinicalSignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    category: str | None = Field(default=None, min_length=1, max_length=40)
    default_severity: Severity | None = None
    is_critical: bool | None = None
    sequence: int | None = Field(default=None, ge=0, le=MAX_INT)
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _required_text(v, "Name")

    @field_validator("category")
    @classmethod
    def _category(cls, v: str | None) -> str | None:
        return None if v is None else _required_text(v, "Group").lower()


class ClinicalSignResponse(ClinicalSignFields):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class SettingsResponse(BaseModel):
    endpoint_warn_score: int
    endpoint_critical_score: int
    weight_loss_warn_pct: Decimal
    weight_loss_critical_pct: Decimal
    round_due_time: time
    notify_study_director: bool
    default_assignee: NamedRef | None = None


class SettingsUpdate(BaseModel):
    endpoint_warn_score: int | None = Field(default=None, ge=1, le=18)
    endpoint_critical_score: int | None = Field(default=None, ge=2, le=18)
    weight_loss_warn_pct: Decimal | None = Field(
        default=None, gt=0, lt=100, decimal_places=2
    )
    weight_loss_critical_pct: Decimal | None = Field(
        default=None, gt=0, lt=100, decimal_places=2
    )
    round_due_time: time | None = None
    notify_study_director: bool | None = None
    default_assignee_id: UUID | None = None


class RoundRoomCreate(BaseModel):
    room_id: UUID
    due_time: time | None = None


class RoundRoomUpdate(BaseModel):
    due_time: time | None = None
    active: bool | None = None


class RoundRoomResponse(BaseModel):
    id: UUID
    room: NamedRef
    due_time: time | None
    active: bool
    animal_count: int = 0


# ── Cases ────────────────────────────────────────────────────────────────


#: Expected duration: ≥ 0 (the Odoo constraint), two decimals, fits Numeric(8, 2).
Hours = Annotated[Decimal, Field(ge=0, le=MAX_HOURS, decimal_places=2)]


class CaseCreate(BaseModel):
    care_type_id: UUID
    animal_ids: list[UUID] = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=20000)
    title: str | None = Field(default=None, max_length=255)
    priority: CasePriority | None = None
    request_date: date | None = None
    assigned_to_id: UUID | None = None
    expected_duration_hours: Hours | None = None
    scheduled_at: datetime | None = None
    room_id: UUID | None = None
    study_id: UUID | None = None
    #: "Submit request" vs "Save draft" — one call either way.
    submit: bool = True

    @field_validator("description")
    @classmethod
    def _strip(cls, v: str) -> str:
        return _required_text(v, "Description")

    @field_validator("title")
    @classmethod
    def _title(cls, v: str | None) -> str | None:
        return _optional_text(v)


class CaseUpdate(BaseModel):
    care_type_id: UUID | None = None
    animal_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, min_length=1, max_length=20000)
    title: str | None = Field(default=None, max_length=255)
    priority: CasePriority | None = None
    request_date: date | None = None
    assigned_to_id: UUID | None = None
    expected_duration_hours: Hours | None = None
    scheduled_at: datetime | None = None
    room_id: UUID | None = None
    study_id: UUID | None = None
    progress_notes: str | None = Field(default=None, max_length=20000)
    diagnosis: str | None = Field(default=None, max_length=20000)


class CaseTransition(BaseModel):
    action: str = Field(pattern="^(submit|start|complete|cancel|reset)$")
    outcome: CaseOutcome | None = None
    completion_notes: str | None = Field(default=None, max_length=20000)
    diagnosis: str | None = Field(default=None, max_length=20000)
    #: Required to cancel or reopen (reset) a case; logged on its timeline.
    reason: str | None = Field(default=None, max_length=1000)
    #: On complete: discontinue the case's active treatments. Forced on for
    #: died / euthanized / transferred, and always on cancel.
    stop_treatments: bool = True


class BulkAssign(BulkIds):
    assigned_to_id: UUID


class CaseAnimal(BaseModel):
    id: UUID
    name: str
    species: str | None = None
    sex: str | None = None
    location: str | None = None


class CaseCareType(BaseModel):
    id: UUID
    name: str
    code: str
    icon: str | None = None
    color: str | None = None
    is_clinical: bool = False


class CaseListItem(BaseModel):
    id: UUID
    number: str
    title: str | None
    description: str
    care_type: CaseCareType
    priority: CasePriority
    state: CaseState
    source: CaseSource
    request_date: date
    due_at: datetime | None
    is_overdue: bool
    days_since_request: int
    requested_by: NamedRef | None
    assigned_to: NamedRef | None
    animals: list[CaseAnimal]
    study: NamedRef | None
    completed_at: datetime | None
    outcome: CaseOutcome | None


class CaseResponse(CaseListItem):
    expected_duration_hours: Decimal | None
    scheduled_at: datetime | None
    progress_notes: str | None
    diagnosis: str | None
    completion_notes: str | None
    submitted_at: datetime | None
    started_at: datetime | None
    completed_by: NamedRef | None
    room: NamedRef | None
    animal_source: str | None = None
    available_actions: list[str]
    can_edit: bool
    #: Why Delete is refused (clinical record attached, completed), or None.
    delete_blocker: str | None = None
    active_treatments: list[str] = []
    created_at: datetime | None
    updated_at: datetime | None


# ── Dashboard ────────────────────────────────────────────────────────────


class CountByKey(BaseModel):
    key: str
    label: str
    count: int


class RoundProgress(BaseModel):
    round_id: UUID
    room: NamedRef
    status: RoundStatus
    total: int
    checked: int
    abnormal: int
    due_at: datetime | None


class DashboardResponse(BaseModel):
    # The addon's five widgets (get_dashboard_data), same meaning.
    pending_count: int
    completed_today: int
    my_tasks: int
    urgent_tasks: int
    overdue_tasks: int
    # New.
    unassigned_count: int
    open_observations: int
    doses_due_now: int
    doses_missed_today: int
    endpoint_watch: int
    rounds: list[RoundProgress]
    my_queue: list[CaseListItem]
    attention: list[CaseListItem]
    by_care_type: list[CountByKey]
    trend: list[dict]


# ── Exam notes ───────────────────────────────────────────────────────────


class ExamNoteBase(BaseModel):
    test_system_id: UUID | None = None
    exam_at: datetime | None = None
    subjective: str | None = None
    objective: str | None = None
    assessment: str | None = None
    plan: str | None = None
    temperature_c: Decimal | None = Field(default=None, ge=20, le=46, decimal_places=1)
    heart_rate: int | None = Field(default=None, ge=1, le=1000)
    respiratory_rate: int | None = Field(default=None, ge=1, le=400)
    weight_grams: Decimal | None = Field(
        default=None, gt=0, le=MAX_GRAMS, decimal_places=4
    )
    bcs_score: Decimal | None = Field(default=None, ge=1, le=5)

    @field_validator("bcs_score")
    @classmethod
    def _half_steps(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and (v * 2) != int(v * 2):
            raise ValueError("Body condition score is recorded in half steps (1–5).")
        return v


class NoteSignRequest(BaseModel):
    """Signing an exam note re-authenticates the author with their signature PIN."""

    pin: str = Field(min_length=1, max_length=6)


class ExamNoteCreate(ExamNoteBase):
    sign: bool = False
    # Set once the person has confirmed a weight the server flagged as
    # implausible for the animal (code `weight_needs_confirmation`).
    confirm_weight: bool = False
    # Required when `sign` is set: signing re-authenticates the author with
    # their signature PIN.
    pin: str | None = Field(default=None, max_length=6)


class ExamNoteUpdate(ExamNoteBase):
    confirm_weight: bool = False


class ExamNoteResponse(ExamNoteBase):
    id: UUID
    case_id: UUID
    animal: NamedRef | None
    author: NamedRef | None
    signed_by: NamedRef | None
    signed_at: datetime | None
    amends_id: UUID | None
    amended_by_ids: list[UUID] = []
    weight_recorded: bool
    created_at: datetime | None


# ── Treatments ───────────────────────────────────────────────────────────


class TreatmentPlanCreate(BaseModel):
    test_system_id: UUID
    drug_name: str = Field(min_length=1, max_length=255)
    substance_id: UUID | None = None
    dose: Decimal | None = Field(default=None, gt=0, le=MAX_DOSE, decimal_places=4)
    dose_unit: str | None = Field(default=None, max_length=20)
    route: TreatmentRoute
    frequency: TreatmentFrequency
    interval_hours: int | None = Field(default=None, ge=1, le=72)
    dose_times: list[str] | None = Field(default=None, max_length=12)
    start_date: date
    end_date: date | None = None
    instructions: str | None = Field(default=None, max_length=20000)

    @field_validator("drug_name")
    @classmethod
    def _drug(cls, v: str) -> str:
        return _required_text(v, "Drug")

    @field_validator("dose_unit", "instructions")
    @classmethod
    def _opt(cls, v: str | None) -> str | None:
        return _optional_text(v)

    @model_validator(mode="after")
    def _dates(self) -> TreatmentPlanCreate:
        check_date_order(
            self.start_date,
            self.end_date,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
        )
        if self.dose is not None and not self.dose_unit:
            raise FieldValueError("dose_unit", "Give the unit for this dose.")
        return self

    @field_validator("dose_times")
    @classmethod
    def _times(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        out = []
        for t in v:
            try:
                parsed = time.fromisoformat(t)
            except ValueError as exc:
                raise ValueError(f"'{t}' is not a time (HH:MM).") from exc
            out.append(parsed.strftime("%H:%M"))
        return sorted(set(out))


class TreatmentPlanUpdate(BaseModel):
    dose: Decimal | None = Field(default=None, gt=0, le=MAX_DOSE, decimal_places=4)
    dose_unit: str | None = Field(default=None, max_length=20)
    end_date: date | None = None
    instructions: str | None = Field(default=None, max_length=20000)

    @field_validator("dose_unit", "instructions")
    @classmethod
    def _opt(cls, v: str | None) -> str | None:
        return _optional_text(v)


class TreatmentDiscontinue(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        return _required_text(v, "Reason")


class DoseResponse(BaseModel):
    id: UUID
    plan_id: UUID
    due_at: datetime
    status: DoseStatus
    given_at: datetime | None
    given_by: NamedRef | None
    actual_dose: Decimal | None
    note: str | None
    is_overdue: bool


class TreatmentPlanResponse(BaseModel):
    id: UUID
    case_id: UUID
    case_number: str
    animal: NamedRef
    drug_name: str
    substance_id: UUID | None
    dose: Decimal | None
    dose_unit: str | None
    route: TreatmentRoute
    frequency: TreatmentFrequency
    interval_hours: int | None
    dose_times: list[str]
    start_date: date
    end_date: date | None
    instructions: str | None
    prescribed_by: NamedRef | None
    status: PlanStatus
    discontinued_reason: str | None
    doses_given: int
    doses_missed: int
    doses_total: int
    created_at: datetime | None


class DoseRecord(BaseModel):
    status: DoseStatus
    actual_dose: Decimal | None = Field(
        default=None, gt=0, le=MAX_DOSE, decimal_places=4
    )
    note: str | None = Field(default=None, max_length=2000)
    given_at: datetime | None = None


class PrnDose(BaseModel):
    actual_dose: Decimal | None = Field(
        default=None, gt=0, le=MAX_DOSE, decimal_places=4
    )
    note: str | None = Field(default=None, max_length=2000)
    given_at: datetime | None = None


class BoardDose(DoseResponse):
    drug_name: str
    dose: Decimal | None
    dose_unit: str | None
    route: TreatmentRoute
    instructions: str | None
    animal: NamedRef
    location: str | None
    room: NamedRef | None
    case_id: UUID
    case_number: str


class MedicineOption(BaseModel):
    id: UUID
    name: str
    number: str


# ── Observations ─────────────────────────────────────────────────────────


class ObservationCreate(BaseModel):
    animal_ids: list[UUID] = Field(default_factory=list, max_length=100)
    location_id: UUID | None = None
    room_id: UUID | None = None
    sign_ids: list[UUID] = Field(default_factory=list, max_length=100)
    severity: Severity | None = None
    notes: str | None = Field(default=None, max_length=20000)
    observed_at: datetime | None = None


class ObservationEscalate(BaseModel):
    care_type_id: UUID | None = None
    priority: CasePriority | None = None
    assigned_to_id: UUID | None = None
    description: str | None = Field(default=None, max_length=20000)


class ObservationDismiss(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ObservationResponse(BaseModel):
    id: UUID
    observed_at: datetime
    reported_by: NamedRef | None
    animals: list[CaseAnimal]
    location: NamedRef | None
    room: NamedRef | None
    signs: list[ClinicalSignResponse]
    severity: Severity
    notes: str | None
    status: ObservationStatus
    case: NamedRef | None
    resolved_by: NamedRef | None
    resolved_at: datetime | None
    resolution_note: str | None
    has_critical_sign: bool


# ── Endpoint scores ──────────────────────────────────────────────────────


class EndpointScoreCreate(BaseModel):
    test_system_id: UUID
    case_id: UUID | None = None
    appearance: int = Field(ge=0, le=3)
    behaviour: int = Field(ge=0, le=3)
    hydration: int = Field(ge=0, le=3)
    respiration: int = Field(ge=0, le=3)
    body_condition: int = Field(ge=0, le=3)
    current_weight_grams: Decimal | None = Field(
        default=None, gt=0, le=MAX_GRAMS, decimal_places=4
    )
    moribund: bool = False
    cannot_reach_food_water: bool = False
    notes: str | None = Field(default=None, max_length=20000)
    scored_at: datetime | None = None
    confirm_weight: bool = False


class EndpointScoreResponse(BaseModel):
    id: UUID
    test_system_id: UUID
    case_id: UUID | None
    scored_at: datetime
    scored_by: NamedRef | None = None
    appearance: int
    behaviour: int
    hydration: int
    respiration: int
    body_condition: int
    weight_loss: int
    baseline_weight_grams: Decimal | None
    current_weight_grams: Decimal | None
    weight_loss_pct: Decimal | None
    moribund: bool
    cannot_reach_food_water: bool
    total: int
    level: EndpointLevel
    notes: str | None
    escalated_case: NamedRef | None = None
    # Set only on the response to a critical score that alerted one: an
    # animal not on a study (or on one with no director) alerts the vets alone.
    study_director_alerted: NamedRef | None = None


class EndpointWatchRow(BaseModel):
    animal: AnimalOption
    latest: EndpointScoreResponse


# ── Rounds ───────────────────────────────────────────────────────────────


class RoundCheckRecord(BaseModel):
    status: CheckStatus
    note: str | None = Field(default=None, max_length=2000)
    sign_ids: list[UUID] = Field(default_factory=list, max_length=100)
    severity: Severity | None = None


class RoundBulkNormal(BaseModel):
    check_ids: list[UUID] | None = None


class RoundCheckResponse(BaseModel):
    id: UUID
    animal: AnimalOption
    location: str | None
    status: CheckStatus
    checked_by: NamedRef | None
    checked_at: datetime | None
    note: str | None
    observation_id: UUID | None


class RoundResponse(BaseModel):
    id: UUID
    room: NamedRef
    round_date: date
    due_at: datetime | None
    status: RoundStatus
    completed_by: NamedRef | None
    completed_at: datetime | None
    total: int
    checked: int
    abnormal: int
    checks: list[RoundCheckResponse] = []


# ── History / reports ────────────────────────────────────────────────────


class TimelineEntry(BaseModel):
    at: datetime
    kind: str
    title: str
    detail: str | None = None
    actor: str | None = None
    case_id: UUID | None = None
    level: str | None = None
    # On a health record (kind "record"): which of the Records tab's tables
    # holds it, by the name both modules use, "vaccinations" for one.
    record_kind: str | None = None


class AnimalHistory(BaseModel):
    animal: AnimalSummary
    timeline: list[TimelineEntry]
    endpoint_scores: list[EndpointScoreResponse]


class ReportSummary(BaseModel):
    date_from: date
    date_to: date
    total_cases: int
    completed_cases: int
    open_cases: int
    sla_met_pct: float | None
    median_hours_to_start: float | None
    median_hours_to_complete: float | None
    by_state: list[CountByKey]
    by_care_type: list[CountByKey]
    by_assignee: list[CountByKey]
    by_outcome: list[CountByKey]
    by_month: list[dict]
    top_signs: list[CountByKey]
    top_drugs: list[CountByKey]
    dose_compliance_pct: float | None
    observations: int
    escalated_observations: int
