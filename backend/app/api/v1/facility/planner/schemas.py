from datetime import date, time
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from .design import ANSWER_MAX, NOTE_MAX


class SaleOrderDesignImport(BaseModel):
    """Which parts of the study's confirmed sales order are the design.
    ``line_ids`` None = every line."""

    additional_info: bool = True
    line_ids: list[UUID] | None = Field(None, max_length=500)


class StudyModelSave(BaseModel):
    model: dict[str, Any]
    version: int | None = Field(None, ge=1)
    note: str | None = Field(None, max_length=NOTE_MAX)


class QuestionAnswer(BaseModel):
    question_id: str = Field(min_length=1, max_length=200)
    answer: str = Field(max_length=ANSWER_MAX)
    version: int | None = Field(None, ge=1)


class StudyModelApprove(BaseModel):
    version: int | None = Field(None, ge=1)


class LibraryEntrySave(BaseModel):
    entry: dict[str, Any]


class TaskMove(BaseModel):
    days: int = Field(0, ge=-366, le=366)
    minutes: int = Field(0, ge=-24 * 60, le=24 * 60)


class PlanSettings(BaseModel):
    dose_time: str | None = Field(None, max_length=5)
    am: str | None = Field(None, max_length=5)
    pm: str | None = Field(None, max_length=5)
    acclimation_days: int | None = Field(None, ge=0, le=90)
    # Tasks moved by hand, by the engine's task id.
    moves: dict[str, TaskMove] | None = Field(None, max_length=2000)


class WaveIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    first_dose: date
    # animal set -> group -> sex ("M"/"F") -> animals
    counts: dict[str, dict[str, dict[str, int]]]


class PlanDates(BaseModel):
    """One first dose (a date), one per group ({"1": date, ...}), or waves."""

    first_dose: date | dict[str, date] | None = None
    waves: list[WaveIn] | None = Field(None, max_length=200)
    # Animal sets spread across the waves; None = TK and satellite sets.
    waves_spread: list[str] | None = Field(None, max_length=50)
    settings: PlanSettings = Field(default_factory=PlanSettings)

    @model_validator(mode="after")
    def _one_way(self):
        from core.validators import FieldValueError

        if not self.waves and self.first_dose is None:
            raise FieldValueError("first_dose", "First dose is required.")
        return self


class PlanPins(BaseModel):
    """People and rooms chosen by hand: {slot key: user id}, {task key: room id}."""

    staff: dict[str, UUID] = Field(default_factory=dict, max_length=5000)
    rooms: dict[str, UUID] = Field(default_factory=dict, max_length=5000)


class PlanApply(PlanDates):
    analysis_version: int | None = Field(None, ge=1)
    necropsy_reason: str | None = Field(None, max_length=500)
    # None = the reservation's saved choices.
    pins: PlanPins | None = None

    def as_body(self) -> dict[str, Any]:
        fd = self.first_dose
        return {
            "first_dose": fd
            if fd is None or isinstance(fd, date)
            else {k: v.isoformat() for k, v in fd.items()},
            "waves": [w.model_dump(mode="json") for w in self.waves]
            if self.waves
            else None,
            "waves_spread": self.waves_spread,
            "settings": self.settings.model_dump(exclude_none=True),
            "analysis_version": self.analysis_version,
            "necropsy_reason": self.necropsy_reason,
            "pins": self.pins.model_dump(mode="json")
            if self.pins is not None
            else None,
        }


class WaveSuggest(BaseModel):
    per_wave: int = Field(ge=1, le=100_000)
    start: date
    max_on_site: int | None = Field(None, ge=1, le=100_000)
    suite_per_day: int | None = Field(None, ge=1, le=10_000)
    spread: list[str] | None = Field(None, max_length=50)
    settings: PlanSettings = Field(default_factory=PlanSettings)


class WorkKindSave(BaseModel):
    skill: str = Field(min_length=1, max_length=64)
    task_type_id: UUID | None = None
    # An HR Training Skill: its Task Type is made when it has none yet.
    training_skill_id: UUID | None = None
    default_room_id: UUID | None = None
    no_training: bool = False
    any_species: bool = False


class WorkKindCreate(BaseModel):
    skill: str = Field(min_length=1, max_length=64)
    training_skill_id: UUID | None = None
    default_room_id: UUID | None = None
    no_training: bool = False
    any_species: bool = False
    # Procedures of the library moved to this kind of work.
    procedure_keys: list[str] = Field(default_factory=list, max_length=500)


class WorkKindDelete(BaseModel):
    skills: list[str] = Field(min_length=1, max_length=200)


class HolidayCreate(BaseModel):
    day: date
    name: str = Field(max_length=120)


class HolidayUpdate(BaseModel):
    day: date | None = None
    name: str | None = Field(None, max_length=120)


class PublicHolidaysAdd(BaseModel):
    # None = this year in the company's time zone.
    year: int | None = None


class HolidayBulkDelete(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class PlanCandidates(PlanApply):
    event_key: str = Field(min_length=1, max_length=300)
    role: str = Field(min_length=1, max_length=64)


class PlannerSettingsSave(BaseModel):
    room_turnaround_days: int | None = None
    necropsy_suite_daily_limit: int | None = None
    animals_per_prosector: int | None = None
    routine_block_minutes: int | None = None
    procedure_block_minutes: int | None = None
    max_task_minutes_per_person: int | None = None
    dose_time: str | None = Field(None, max_length=5)
    am: str | None = Field(None, max_length=5)
    pm: str | None = Field(None, max_length=5)
    fairness: str | None = Field(None, max_length=10)
    stability: str | None = Field(None, max_length=10)
    continuity: str | None = Field(None, max_length=10)
    preferences: str | None = Field(None, max_length=10)
    train_counts: bool | None = None


class RoomRuleCreate(BaseModel):
    room_id: UUID
    task_type_ids: list[UUID] = Field(min_length=1, max_length=200)


class RoomRulesSet(BaseModel):
    # Empty: the room has no rules and may be used for any work.
    task_type_ids: list[UUID] = Field(max_length=200)


class RoomRuleBulkDelete(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class TaskResponseIn(BaseModel):
    answer: str = Field(pattern="^(accepted|declined)$")
    reason: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=500)


class TaskProgressIn(BaseModel):
    action: str = Field(pattern="^(started|done|not_done)$")
    reason: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=1000)
    # Recorded for someone else (needs Facility update); None = the caller.
    person_id: UUID | None = None


class TaskReplace(BaseModel):
    task_id: UUID
    out_user_id: UUID
    in_user_id: UUID


class ProtocolApply(BaseModel):
    # difference id -> "protocol" (take it) | "design" (keep the design's)
    choices: dict[str, str] = Field(max_length=500)
    version: int | None = Field(None, ge=1)


class ConsultantTermsSave(BaseModel):
    available_from: date | None = None
    available_to: date | None = None
    weekdays: list[int] = Field(default_factory=list, max_length=7)
    last_resort: bool = True
    note: str | None = Field(None, max_length=200)


class StaffPreferenceCreate(BaseModel):
    user_id: UUID
    kind: str = Field(max_length=8)
    weekday: int | None = Field(None, ge=0, le=6)
    day: date | None = None
    note: str | None = Field(None, max_length=200)


class StaffPreferenceBulkDelete(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


# ── Phase 6: general facility work ──────────────────────────────────────────


class WorkTaskSave(BaseModel):
    name: str = Field(max_length=255)
    category: str = Field("cleaning", max_length=20)
    room_id: UUID | None = None
    start_date: date
    end_date: date | None = None
    weekdays: list[int] = Field(
        default_factory=list, max_length=7
    )  # 0 = Monday; [] = once
    start_time: time
    duration_minutes: int = Field(ge=5, le=1440)
    people_needed: int = Field(1, ge=1, le=20)
    blocks_room: bool = True
    notes: str | None = Field(None, max_length=2000)


class WorkTaskIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class WorkPerson(BaseModel):
    user_id: UUID


class WorkRange(BaseModel):
    start: date
    end: date


class PlanningStart(BaseModel):
    study_id: UUID


# ── Room screens ────────────────────────────────────────────────────────────


class RoomScreenCreate(BaseModel):
    room_id: UUID
    name: str | None = Field(None, max_length=120)


class RoomScreenIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)


class RoomScreenEnrol(BaseModel):
    code: str = Field(min_length=1, max_length=20)


class RoomScreenCheckIn(BaseModel):
    task_id: UUID
    user_id: UUID
    pin: str = Field(max_length=6)
    action: str = Field(max_length=16)
    reason: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=1000)


class RoomPinSet(BaseModel):
    pin: str = Field(max_length=6)
