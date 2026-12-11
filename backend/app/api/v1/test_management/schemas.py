from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import (
    ExamAppearance,
    IntervalUnit,
    PainCategory,
    Sex,
    SubstanceType,
    TriState,
    VaccineType,
    WeightUnit,
)


def _required_name(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Name is required.")
    return v


class NamedRef(BaseModel):
    """A referenced row reduced to what a screen needs to render it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


# ── Configuration: species policy ────────────────────────────────────────────


class SpeciesPolicyUpsert(BaseModel):
    """Every field is optional and None is a real value that clears it.

    `exclude_unset` on the service side is what separates "leave this alone"
    from "set this back to unanswered" — a species with no rest period
    configured must stay distinguishable from one configured to zero days.
    """

    species_id: UUID
    rest_days_after_study: int | None = Field(default=None, ge=0)
    rest_days_after_routine_check: int | None = Field(default=None, ge=0)
    physical_interval_months: int | None = Field(default=None, gt=0)
    # What this module calls the species; None keeps HR's name.
    display_name: str | None = Field(default=None, max_length=128)
    # How its weights are shown; None reads as kilograms.
    weight_unit: WeightUnit | None = None
    # None means "not narrowed" — every vaccine type applies. An empty list is
    # the deliberate answer "none of them", which is a different statement.
    applicable_vaccines: list[VaccineType] | None = None
    # The health-record types this species is not given ("vaccinations" for a
    # rodent), by the record routes' names. None and [] both mean every type
    # applies.
    not_applicable_record_types: list[str] | None = None

    @field_validator("not_applicable_record_types")
    @classmethod
    def _known_record_types(cls, v: list[str] | None) -> list[str]:
        from .record_types import RECORD_TYPE_FLAGS

        unknown = [t for t in v or [] if t not in RECORD_TYPE_FLAGS]
        if unknown:
            raise ValueError(f"Unknown record type: {', '.join(unknown)}.")
        # In the tabs' order, each once.
        return [t for t in RECORD_TYPE_FLAGS if t in (v or [])]


class SpeciesPolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    species_id: UUID
    species: NamedRef | None = None
    rest_days_after_study: int | None
    rest_days_after_routine_check: int | None
    physical_interval_months: int | None
    applicable_vaccines: list[VaccineType] | None
    not_applicable_record_types: list[str] = Field(default_factory=list)
    display_name: str | None = None
    weight_unit: WeightUnit | None = None


# ── Configuration: colony statuses and locations ─────────────────────────────


class ColonyStatusCreate(BaseModel):
    name: str
    sequence: int = 0
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        return _required_name(v)


class ColonyStatusUpdate(BaseModel):
    name: str | None = None
    sequence: int | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else _required_name(v)


class ColonyStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    sequence: int
    is_active: bool


class LocationCreate(BaseModel):
    name: str
    room_id: UUID | None = None
    notes: str | None = None
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        return _required_name(v)


class LocationUpdate(BaseModel):
    name: str | None = None
    room_id: UUID | None = None
    notes: str | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else _required_name(v)


class LocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    room_id: UUID | None
    notes: str | None
    is_active: bool


# ── Configuration: strains ───────────────────────────────────────────────────


class StrainCreate(BaseModel):
    species_id: UUID
    name: str
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        return _required_name(v)


class StrainUpdate(BaseModel):
    name: str | None = None
    # Correctable: a strain added under the wrong species had no way back but
    # delete and re-add (Nii, 2026-10-15). The service refuses the move once an
    # animal carries the strain.
    species_id: UUID | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else _required_name(v)


class StrainResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    species_id: UUID
    species: NamedRef | None = None
    name: str
    is_active: bool


# ── Configuration: exam parts ────────────────────────────────────────────────


class ExamPartCreate(BaseModel):
    name: str
    sequence: int = 0
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        return _required_name(v)


class ExamPartUpdate(BaseModel):
    name: str | None = None
    sequence: int | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else _required_name(v)


class ExamPartResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    sequence: int
    is_active: bool


# ── Test systems ─────────────────────────────────────────────────────────────


# No real chip ID is shorter (Nii, 2026-10-12). Checked by the service when
# a chip ID is set or changed, and by the Odoo import.
MIN_CHIP_ID_LENGTH = 4


class TestSystemCreate(BaseModel):
    # Blank draws the next `tsys` number. Animals that arrive with a vendor's
    # own numbering keep it, so this is writable rather than server-owned.
    name: str | None = None
    species_id: UUID
    strain_id: UUID | None = None
    sex: Sex | None = None
    # What the animal is kept FOR — Breeder, Stock, Stud. Not availability,
    # which is derived.
    status_id: UUID | None = None
    location_id: UUID | None = None
    date_of_birth: date | None = None
    date_of_arrival: date | None = None
    date_of_death: date | None = None
    vendor_id: UUID | None = None
    po_number: str | None = Field(default=None, max_length=64)
    chip_id: str | None = None
    maternal_chip_id: str | None = None
    paternal_chip_id: str | None = None
    # None is "not recorded", which is not "no".
    born_in_house: bool | None = None
    is_protein_dosed: TriState | None = None
    is_surgery_attempted: TriState | None = None
    temperament: str | None = None
    additional_notes: str | None = None

    @field_validator("name", "chip_id", "po_number")
    @classmethod
    def _trim_optional(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class TestSystemUpdate(BaseModel):
    name: str | None = None
    species_id: UUID | None = None
    strain_id: UUID | None = None
    sex: Sex | None = None
    # What the animal is kept FOR — Breeder, Stock, Stud. Not availability,
    # which is derived.
    status_id: UUID | None = None
    location_id: UUID | None = None
    date_of_birth: date | None = None
    date_of_arrival: date | None = None
    date_of_death: date | None = None
    vendor_id: UUID | None = None
    po_number: str | None = Field(default=None, max_length=64)
    chip_id: str | None = None
    maternal_chip_id: str | None = None
    paternal_chip_id: str | None = None
    # None is "not recorded", which is not "no".
    born_in_house: bool | None = None
    is_protein_dosed: TriState | None = None
    is_surgery_attempted: TriState | None = None
    temperament: str | None = None
    additional_notes: str | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _trim_name(cls, v: str | None) -> str | None:
        return None if v is None else _required_name(v)

    @field_validator("chip_id", "po_number")
    @classmethod
    def _trim_chip(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class TestSystemListItem(BaseModel):
    """The colony list row. Everything derived on it is computed per request —
    see services for why none of it is stored."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    species: NamedRef | None = None
    strain: NamedRef | None = None
    sex: Sex | None
    date_of_birth: date | None
    date_of_arrival: date | None
    date_of_death: date | None
    chip_id: str | None
    po_number: str | None = None
    is_active: bool
    status: NamedRef | None = None
    location: NamedRef | None = None
    # How this animal's species shows weights. From the species policy; the
    # stored value is grams regardless.
    weight_unit: WeightUnit = WeightUnit.kilograms

    # Derived, never stored.
    age_years: int | None = None
    age_months: int | None = None
    current_weight_grams: Decimal | None = None
    # Between the two most recent weighings. None when there are fewer than
    # two — one weighing is a point, not a change.
    body_weight_percent_change: Decimal | None = None
    #: The soonest thing coming due for this animal — a vaccination by its
    #: interval or a physical by the species' interval — so the list is where
    #: "what needs attention" is read, beside the animal it concerns.
    next_due_on: date | None = None
    next_due_label: str | None = None
    is_alive: bool = True
    is_available: bool = False
    # Why the animal is not available, in words, when it is not. Empty when it
    # is — a reason field that always has something in it stops being read.
    unavailable_reason: str | None = None


class TestSystemResponse(TestSystemListItem):
    vendor: NamedRef | None = None
    maternal_chip_id: str | None = None
    paternal_chip_id: str | None = None
    born_in_house: bool | None = None
    is_protein_dosed: TriState | None = None
    is_surgery_attempted: TriState | None = None
    temperament: str | None = None
    additional_notes: str | None = None

    # Derived roll-ups the detail header shows.
    times_dosed: int = 0
    # Counted from Blood Collection rows, the same way times_dosed is counted
    # from study assignments — a header figure nobody has to maintain.
    times_bled: int = 0
    highest_pain_category: PainCategory | None = None
    last_physical_on: date | None = None
    physical_due_on: date | None = None
    next_vaccination_due_on: date | None = None


# ── Weights ──────────────────────────────────────────────────────────────────


# The nine values the BCS dropdown offers.
BCS_SCORES = frozenset(Decimal(str(v / 2)) for v in range(2, 11))


class WeightCreate(BaseModel):
    """`value` is in `unit`; the service converts once and stores grams.

    The client never sends grams and kilograms both — that pairing is exactly
    what the addon stored and what could disagree.
    """

    value: Decimal = Field(gt=0)
    unit: WeightUnit = WeightUnit.kilograms
    weighed_on: date
    # 1–5 in half steps, as the dropdown offers. Validated here as well as by
    # the database, so a typed 3.7 is a 422 with a reason rather than a 500.
    bcs_score: Decimal | None = None
    # Who weighed. Defaults to whoever records it; a technician entering a
    # colleague's sheet picks them, as Odoo's "Performed By" allowed.
    recorded_by_id: UUID | None = None
    scale_reference: str | None = None
    comment: str | None = None

    @field_validator("bcs_score")
    @classmethod
    def _half_steps(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value not in BCS_SCORES:
            raise ValueError("BCS score must be 1 to 5, in half steps")
        return value


class WeightUpdate(BaseModel):
    value: Decimal | None = Field(default=None, gt=0)
    unit: WeightUnit | None = None
    weighed_on: date | None = None
    bcs_score: Decimal | None = None
    recorded_by_id: UUID | None = None
    scale_reference: str | None = None
    comment: str | None = None

    @field_validator("bcs_score")
    @classmethod
    def _half_steps(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value not in BCS_SCORES:
            raise ValueError("BCS score must be 1 to 5, in half steps")
        return value


class WeightResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    grams: Decimal
    # The same measurement in the unit it was typed in, so a value entered as
    # 12.5 kg reads back as 12.5 kg and not 12500 g.
    value_entered: Decimal
    unit_entered: WeightUnit
    weighed_on: date
    recorded_by: NamedRef | None = None
    scale_reference: str | None
    bcs_score: Decimal | None = None
    comment: str | None
    # Against the previous weighing by date, in grams and as a percentage.
    # None on the earliest weighing: one weighing is a point, not a change.
    change_grams: Decimal | None = None
    change_percent: Decimal | None = None


# ── Temperatures ─────────────────────────────────────────────────────────────


class TemperatureCreate(BaseModel):
    degrees_c: Decimal
    taken_on: date
    # Performed By; whoever records it when left out.
    recorded_by_id: UUID | None = None
    device_reference: str | None = None
    comment: str | None = None


class TemperatureUpdate(BaseModel):
    degrees_c: Decimal | None = None
    taken_on: date | None = None
    recorded_by_id: UUID | None = None
    device_reference: str | None = None
    comment: str | None = None


class TemperatureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    degrees_c: Decimal
    taken_on: date
    recorded_by: NamedRef | None = None
    device_reference: str | None
    comment: str | None


# ── Study assignments ────────────────────────────────────────────────────────


class StudyAssignmentCreate(BaseModel):
    # Either pick a Study Radar study or type the study's name: the typed
    # text is what Odoo held, and what the import brings. When a study is
    # picked and nothing typed, the service fills the number from the study.
    study_number: str | None = None
    study_date: date | None = None
    study_reference_id: UUID | None = None
    sponsor_id: UUID | None = None
    dose_route: str | None = None
    substance_type: SubstanceType | None = None
    # Likewise: the register's article, or a typed name, or both.
    substance_id: UUID | None = None
    substance_name: str | None = None
    initiated_on: date | None = None
    closed_on: date | None = None
    pain_category: PainCategory | None = None
    is_routine_check: bool = False

    @field_validator("study_number")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return v.strip() or None

    @model_validator(mode="after")
    def _study_named_or_picked(self):
        if not self.study_number and self.study_reference_id is None:
            raise ValueError("Pick a study or type the study number.")
        return self


class StudyAssignmentUpdate(BaseModel):
    study_number: str | None = None
    study_date: date | None = None
    study_reference_id: UUID | None = None
    sponsor_id: UUID | None = None
    dose_route: str | None = None
    substance_type: SubstanceType | None = None
    substance_id: UUID | None = None
    substance_name: str | None = None
    initiated_on: date | None = None
    closed_on: date | None = None
    pain_category: PainCategory | None = None
    is_routine_check: bool | None = None

    @field_validator("study_number")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("Study number is required.")
        return v


class StudyAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    study_number: str
    study_date: date | None
    study_reference_id: UUID | None
    #: The linked Study Radar study — "S-2026-001 · Tox 12" — when there is one.
    study: NamedRef | None = None
    sponsor: NamedRef | None = None
    dose_route: str | None
    substance_type: SubstanceType | None
    substance_id: UUID | None = None
    #: The linked Substance Tracker article — "CS-0001 · Ketamine" — if any.
    substance: NamedRef | None = None
    substance_name: str | None
    initiated_on: date | None
    closed_on: date | None
    pain_category: PainCategory | None
    is_routine_check: bool


# ── Vaccinations ─────────────────────────────────────────────────────────────


# No vaccine is given a hundred years apart; keeps a typo out of the date maths.
MAX_INTERVAL = 1200


class VaccineRef(BaseModel):
    id: UUID | None = None
    name: str


class VaccinationCreate(BaseModel):
    """The form sends the vaccine, the date, the next due date and who gave
    it (user feedback, 2026-11-18). A vaccine is required: by `vaccine_id`,
    or by one of the addon's two types, which names the same list's Rabies or
    Distemper/Parvo. The interval is the older way to say when the next is
    due, still taken when no due date is sent."""

    vaccine_id: UUID | None = None
    vaccine_type: VaccineType | None = None
    given_on: date
    next_due_on: date | None = None
    # Blank is whoever records it.
    administered_by_id: UUID | None = None
    interval_count: int | None = Field(default=None, gt=0, le=MAX_INTERVAL)
    interval_unit: IntervalUnit | None = None
    comment: str | None = None


class VaccinationUpdate(BaseModel):
    vaccine_id: UUID | None = None
    vaccine_type: VaccineType | None = None
    given_on: date | None = None
    next_due_on: date | None = None
    administered_by_id: UUID | None = None
    interval_count: int | None = Field(default=None, gt=0, le=MAX_INTERVAL)
    interval_unit: IntervalUnit | None = None
    comment: str | None = None


class VaccinationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    #: The vaccine by name; a row filed under one of the addon's two types and
    #: never linked reads by that type's name, with no id.
    vaccine: VaccineRef | None = None
    vaccine_type: VaccineType | None = None
    given_on: date
    interval_count: int | None = None
    interval_unit: IntervalUnit | None = None
    next_due_on: date | None = None
    administered_by: NamedRef | None = None
    comment: str | None


# ── Physical exams ───────────────────────────────────────────────────────────


BodyCondition = Literal["1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5"]
MucousMembrane = Literal["pink", "pale", "other"]
Hydration = Literal["normal", "tacky", "other"]
SystemFinding = Literal["normal", "abnormal"]

#: The physical exam form's fields after the people, in the form's order.
EXAM_FIELDS = (
    "body_condition",
    "mucous_membrane",
    "hydration",
    "heart_rate",
    "respiratory_rate",
    "integumentary",
    "face",
    "ears",
    "eyes",
    "respiratory_system",
    "cardiovascular_system",
    "lymph_nodes",
    "abdominal_palpation",
    "musculoskeletal",
    "reproductive_system",
)


class ExamFields(BaseModel):
    """The selects and vitals of the Odoo physical exam form (Nii,
    2026-10-09). All optional: an exam is saved with what was checked."""

    body_condition: BodyCondition | None = None
    mucous_membrane: MucousMembrane | None = None
    hydration: Hydration | None = None
    heart_rate: Decimal | None = Field(default=None, ge=0)
    respiratory_rate: Decimal | None = Field(default=None, ge=0)
    integumentary: SystemFinding | None = None
    face: SystemFinding | None = None
    ears: SystemFinding | None = None
    eyes: SystemFinding | None = None
    respiratory_system: SystemFinding | None = None
    cardiovascular_system: SystemFinding | None = None
    lymph_nodes: SystemFinding | None = None
    abdominal_palpation: SystemFinding | None = None
    musculoskeletal: SystemFinding | None = None
    reproductive_system: SystemFinding | None = None


class ExamFindingInput(BaseModel):
    part_id: UUID
    appearance: ExamAppearance
    description: str | None = None


class PhysicalExamCreate(ExamFields):
    examined_on: date
    # Who examined. Defaults to whoever is recording it, which is usually the
    # same person — but a technician entering the vet's exam from the sheet
    # picks the vet, as Odoo's "Examined and Recorded By" allowed.
    examiner_id: UUID | None = None
    assisted_by_id: UUID | None = None
    comment: str | None = None
    findings: list[ExamFindingInput] = Field(default_factory=list)


class PhysicalExamUpdate(ExamFields):
    examined_on: date | None = None
    examiner_id: UUID | None = None
    assisted_by_id: UUID | None = None
    comment: str | None = None
    # Sending findings replaces the whole set. Omitting the key leaves them
    # alone; sending [] clears them.
    findings: list[ExamFindingInput] | None = None


class ExamFindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    part_id: UUID
    part: NamedRef | None = None
    appearance: ExamAppearance
    description: str | None


class PhysicalExamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    body_condition: str | None = None
    mucous_membrane: str | None = None
    hydration: str | None = None
    heart_rate: Decimal | None = None
    respiratory_rate: Decimal | None = None
    integumentary: str | None = None
    face: str | None = None
    ears: str | None = None
    eyes: str | None = None
    respiratory_system: str | None = None
    cardiovascular_system: str | None = None
    lymph_nodes: str | None = None
    abdominal_palpation: str | None = None
    musculoskeletal: str | None = None
    reproductive_system: str | None = None

    id: UUID
    test_system_id: UUID
    examined_on: date
    examiner: NamedRef | None = None
    assisted_by: NamedRef | None = None
    reviewed_by: NamedRef | None = None
    reviewed_on: date | None
    comment: str | None
    findings: list[ExamFindingResponse] = Field(default_factory=list)
    is_reviewed: bool = False


# ── Dental, blood work ───────────────────────────────────────────────────────


class DentalRecordCreate(BaseModel):
    recorded_on: date
    reason: str | None = None
    comment: str | None = None


class DentalRecordUpdate(BaseModel):
    recorded_on: date | None = None
    reason: str | None = None
    comment: str | None = None


class DentalRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    recorded_on: date
    reason: str | None
    comment: str | None


class BloodWorkCreate(BaseModel):
    drawn_on: date
    # Millilitres. A running total per animal governs how soon it may be bled
    # again, which a free-text note cannot answer.
    quantity_ml: Decimal | None = Field(default=None, gt=0)
    vein_used: str | None = None
    purpose: str | None = None
    comment: str | None = None


class BloodWorkUpdate(BaseModel):
    drawn_on: date | None = None
    quantity_ml: Decimal | None = Field(default=None, gt=0)
    vein_used: str | None = None
    purpose: str | None = None
    comment: str | None = None


class BloodWorkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    drawn_on: date
    quantity_ml: Decimal | None
    vein_used: str | None
    purpose: str | None
    comment: str | None
    drawn_by: NamedRef | None = None


# ── Purchase intake ──────────────────────────────────────────────────────────


class IntakePreview(BaseModel):
    """What the "create test systems" button would do, so the screen can say it
    before anyone presses it — and why it cannot, when it cannot."""

    line_id: UUID
    order_name: str
    order_state: str
    product_name: str
    is_test_system: bool
    already_created: bool
    quantity: int
    species_id: UUID | None
    sex: Sex | None
    vendor_id: UUID | None
    can_create: bool
    # The sentence the screen shows in place of the button. None when the
    # button is live — a reason that is always filled in stops being read.
    blocked_reason: str | None


# ── Weight import ────────────────────────────────────────────────────────────


class ImportRowOutcome(BaseModel):
    """One spreadsheet row and what will happen (or happened) to it."""

    row_number: int
    match_value: str | None
    test_system_id: UUID | None
    test_system_name: str | None
    weighed_on: date | None
    grams: Decimal | None
    action: str
    error: str | None


class ImportOutcomeResponse(BaseModel):
    """Structured per row rather than the addon's text blob, so the screen can
    list the eleven rows that failed beside the twenty-nine that landed."""

    total_rows: int
    to_create: int
    to_update: int
    errors: int
    rows: list[ImportRowOutcome]


# ── Dashboard ────────────────────────────────────────────────────────────────


class SpeciesBoardRow(BaseModel):
    # How this species' weights are shown on the card; grams for marmosets.
    weight_unit: WeightUnit = WeightUnit.kilograms
    """One species on the colony board. Every figure is computed per request —
    the addon materialised a row per species and recomputed it only when
    somebody pressed a button in Configuration."""

    species_id: UUID
    species_name: str
    total: int
    alive: int
    available: int
    male: int
    female: int
    # The addon's own field name for the same figure, kept because the
    # dashboard spec names it.
    num_of_female: int
    available_male: int
    available_female: int
    # Blank where nothing in the group has ever been weighed. Zero would read
    # as an animal that weighs nothing.
    min_weight_grams: Decimal | None
    max_weight_grams: Decimal | None
    male_min_weight_grams: Decimal | None
    male_max_weight_grams: Decimal | None
    female_min_weight_grams: Decimal | None
    female_max_weight_grams: Decimal | None
    # Of the available animals in each group, how many have never been
    # weighed: the ones the range says nothing about. The card shows the
    # range from the weighed and says how many it leaves out (Nii,
    # 2026-11-10).
    unweighed: int = 0
    male_unweighed: int = 0
    female_unweighed: int = 0
    # False means nobody has set a rest period for this species, and
    # availability is therefore treating it as none.
    has_policy: bool


class DueItem(BaseModel):
    kind: str  # "vaccination" | "physical"
    label: str
    record_id: UUID | None
    test_system_id: UUID
    test_system_name: str
    species_id: UUID
    due_on: date
    days_until_due: int
    is_overdue: bool


# ── The rest of the health record ────────────────────────────────────────────
# Nine record types that share a shape: a dated line belonging to one animal.
# The schemas stay explicit per type — they are the contract, and a generic
# dict would hide which fields each tab actually has — while the service and
# the routes behind them are generated from one spec (see `records.py`).


class WormingCreate(BaseModel):
    wormed_on: date
    # Same (count, unit) pair as a vaccination interval, for the same reason:
    # months and years are calendar arithmetic, not 30-day approximations.
    duration_count: int | None = Field(default=None, gt=0)
    duration_unit: IntervalUnit | None = None
    medication: str | None = None
    comment: str | None = None


class WormingUpdate(BaseModel):
    wormed_on: date | None = None
    duration_count: int | None = Field(default=None, gt=0)
    duration_unit: IntervalUnit | None = None
    medication: str | None = None
    comment: str | None = None


class WormingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    wormed_on: date
    duration_count: int | None
    duration_unit: IntervalUnit | None
    medication: str | None
    comment: str | None
    performed_by: NamedRef | None = None
    # Derived: wormed_on + duration. Blank when no duration was given.
    next_due_on: date | None = None


class TbReadingInput(BaseModel):
    hours: Literal[24, 48, 72]
    observation: str | None = None
    grading: str | None = None


class TbReadingResponse(TbReadingInput):
    model_config = ConfigDict(from_attributes=True)

    id: UUID


class TbTestCreate(BaseModel):
    tested_on: date
    # Performed By; whoever records it when left out.
    performed_by_id: UUID | None = None
    medication: str | None = None
    lot_number: str | None = None
    expiration_date: date | None = None
    dose: str | None = None
    # The injection SITE (e.g. "Left eyelid"), not a cage. The form calls it
    # Location, so this does too.
    location: str | None = None
    comment: str | None = None
    # Observation · Grading lines at 24, 48 and 72 hours, in the order given.
    readings: list[TbReadingInput] = Field(default_factory=list)


class TbTestUpdate(BaseModel):
    tested_on: date | None = None
    performed_by_id: UUID | None = None
    medication: str | None = None
    lot_number: str | None = None
    expiration_date: date | None = None
    dose: str | None = None
    location: str | None = None
    comment: str | None = None
    # Sending readings replaces the whole set; omitting leaves them alone.
    readings: list[TbReadingInput] | None = None


class TbTestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    tested_on: date
    medication: str | None
    lot_number: str | None = None
    expiration_date: date | None = None
    dose: str | None = None
    location: str | None
    comment: str | None
    performed_by: NamedRef | None = None
    readings: list[TbReadingResponse] = Field(default_factory=list)


# Positive or negative, as the users asked in place of Odoo's normal/abnormal
# (the users' UPDATES list, 2026-09-14). Enforced on write only: the column stays free
# text, so a result brought in from Odoo still reads back as written.
FecalResult = Literal["positive", "negative"]


class FecalTestCreate(BaseModel):
    tested_on: date
    result: FecalResult | None = None
    comments: str | None = None


class FecalTestUpdate(BaseModel):
    tested_on: date | None = None
    result: FecalResult | None = None
    comments: str | None = None


class FecalTestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    tested_on: date
    result: str | None
    comments: str | None


class ProcedureCreate(BaseModel):
    performed_on: date
    # The catalogue entry. The free-text name stays accepted for the import.
    procedure_type_id: UUID | None = None
    procedure_type: str | None = None
    reason: str | None = None


class ProcedureUpdate(BaseModel):
    performed_on: date | None = None
    procedure_type_id: UUID | None = None
    procedure_type: str | None = None
    reason: str | None = None


class ProcedureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    performed_on: date
    # The picked type's name when one is picked, else what was typed.
    procedure_type: str | None
    procedure_type_id: UUID | None = None
    reason: str | None
    performed_by: NamedRef | None = None


class ProcedureTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    sequence: int = 0


class ProcedureTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    sequence: int | None = None
    is_active: bool | None = None


class ProcedureTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    sequence: int
    is_active: bool


class VaccineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    sequence: int = 0


class VaccineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    sequence: int | None = None
    is_active: bool | None = None


class VaccineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    sequence: int
    is_active: bool


class SupplementationCreate(BaseModel):
    given_on: date
    supplement_given: str | None = None
    comment: str | None = None


class SupplementationUpdate(BaseModel):
    given_on: date | None = None
    supplement_given: str | None = None
    comment: str | None = None


class SupplementationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    given_on: date
    supplement_given: str | None
    comment: str | None


class VeterinaryTreatmentCreate(BaseModel):
    treated_on: date
    prescribed: str | None = None
    frequency: str | None = None
    reason: str | None = None
    comment: str | None = None


class VeterinaryTreatmentUpdate(BaseModel):
    treated_on: date | None = None
    prescribed: str | None = None
    frequency: str | None = None
    reason: str | None = None
    comment: str | None = None


class VeterinaryTreatmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    treated_on: date
    prescribed: str | None
    frequency: str | None
    reason: str | None
    comment: str | None
    treated_by: NamedRef | None = None


class BirthRecordCreate(BaseModel):
    born_on: date
    # Free text: a sire is very often an animal this colony never held.
    sire: str | None = None
    total_birth: int | None = Field(default=None, ge=0)
    number: int | None = Field(default=None, ge=0)
    # A toggle (Nii, 2026-10-09); found dead and euthanized stay counts.
    born_stillborn: bool | None = None
    found_dead: int | None = Field(default=None, ge=0)
    euthanized: int | None = Field(default=None, ge=0)
    comment: str | None = None


class BirthRecordUpdate(BirthRecordCreate):
    born_on: date | None = None


class BirthRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    born_on: date
    sire: str | None
    total_birth: int | None
    number: int | None
    born_stillborn: bool | None
    found_dead: int | None
    euthanized: int | None
    comment: str | None


class CageMovementCreate(BaseModel):
    moved_on: date
    # Ignored: the server records the animal's current location, the only
    # place it can be moved from (QA, 2026-10-12).
    move_from_id: UUID | None = None
    # Where it goes; its location follows (QA, 2026-10-12).
    move_to_id: UUID
    reason: str | None = None


class CageMovementUpdate(BaseModel):
    moved_on: date | None = None
    move_from_id: UUID | None = None
    move_to_id: UUID | None = None
    reason: str | None = None


class CageMovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    moved_on: date
    move_from: NamedRef | None = None
    move_to: NamedRef | None = None
    reason: str | None


class NotableEventCreate(BaseModel):
    occurred_on: date
    notable_event: str
    comments: str | None = None

    @field_validator("notable_event")
    @classmethod
    def _trim(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("An event needs a description.")
        return v


class NotableEventUpdate(BaseModel):
    occurred_on: date | None = None
    notable_event: str | None = None
    comments: str | None = None

    @field_validator("notable_event")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("An event needs a description.")
        return v


class NotableEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    test_system_id: UUID
    occurred_on: date
    notable_event: str
    comments: str | None
    recorded_by: NamedRef | None = None


# ── Record reports ───────────────────────────────────────────────────────────


class ReportFilterSet(BaseModel):
    """Which filters mean something for a report, so the page shows only
    those: a date range on a snapshot is a question with no answer."""

    species: bool = True
    dates: bool = True
    #: Days to look ahead instead of dates: what is coming due.
    window: bool = False


class ReportInfo(BaseModel):
    """One card of the Reports page."""

    key: str
    title: str
    description: str
    filters: ReportFilterSet
    #: The page's section: "colony", "health" or "group".
    section: str
    #: Whether this person may open it. Odoo's two group reports are
    #: listed to everyone so their address can name the group, and the
    #: page shows a card only where this is true.
    allowed: bool
    group: str | None = None


class ReportSheetResponse(BaseModel):
    name: str
    headers: list[str]
    #: What the report was of — species, dates — as printed above the table.
    preamble: list[str]
    #: Cells are ISO dates, numbers, text or null; the renderers get the typed
    #: values, this is the on-screen preview.
    rows: list[list[str | float | int | bool | None]]


class ReportDataResponse(BaseModel):
    key: str
    title: str
    row_count: int
    sheets: list[ReportSheetResponse]


# ── Pickers into the other modules ───────────────────────────────────────────


class StudyOption(BaseModel):
    """A Study Radar study as the study-record form offers it. Read through
    this module's own right, so a technician without Study Radar access can
    still say which study the animal was on."""

    id: UUID
    study_number: str | None
    title: str
    label: str


class SubstanceOption(BaseModel):
    id: UUID
    number: str
    name: str | None
    kind: str
    label: str


class ProductOption(BaseModel):
    """A product in the catalogue, as the Test System Products tab sees it.
    Only what the tab shows; the product form has the rest."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    default_code: str | None = None
    is_test_system: bool
    species_id: UUID | None = None
    species: NamedRef | None = None
    sex: str | None = None


class TestSystemProductUpdate(BaseModel):
    """What the Test System Products tab changes on a catalogue product: the
    flag that says it is a live animal, and the species and sex its receipt
    creates. Nothing else about the product is this module's."""

    is_test_system: bool | None = None
    species_id: UUID | None = None
    sex: Sex | None = None
