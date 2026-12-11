from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import KanbanState, MaintenanceType

# ── Stages ───────────────────────────────────────────────────────────────


class StageBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sequence: int = 20
    fold: bool = False
    done: bool = False


class StageCreate(StageBase):
    pass


class StageUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    sequence: int | None = None
    fold: bool | None = None
    done: bool | None = None


class StageResponse(StageBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


# ── Equipment categories ─────────────────────────────────────────────────


class EquipmentCategoryBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code_variable: str = Field(min_length=1, max_length=20)
    usage_key: str | None = Field(default=None, max_length=50)
    technician_user_id: UUID | None = None
    note: str | None = None
    color: int = 0


class EquipmentCategoryCreate(EquipmentCategoryBase):
    pass


class EquipmentCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    code_variable: str | None = Field(default=None, min_length=1, max_length=20)
    usage_key: str | None = Field(default=None, max_length=50)
    technician_user_id: UUID | None = None
    note: str | None = None
    color: int | None = None


class EquipmentCategoryResponse(EquipmentCategoryBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    equipment_count: int = 0
    maintenance_count: int = 0


# ── Teams ────────────────────────────────────────────────────────────────


class TeamBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    active: bool = True
    color: int = 0


class TeamCreate(TeamBase):
    member_ids: list[UUID] = Field(default_factory=list)


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    active: bool | None = None
    color: int | None = None
    member_ids: list[UUID] | None = None


class TeamResponse(TeamBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    member_ids: list[UUID] = Field(default_factory=list)


class TeamDashboardCard(BaseModel):
    team: TeamResponse
    todo_request_count: int
    scheduled_count: int
    high_priority_count: int
    blocked_count: int
    unscheduled_count: int


# ── Equipment ────────────────────────────────────────────────────────────


class EquipmentBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category_id: UUID
    owner_user_id: UUID | None = None
    technician_user_id: UUID | None = None
    maintenance_team_id: UUID | None = None
    partner_id: UUID | None = None
    partner_ref: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=120)
    serial_no: str | None = Field(default=None, max_length=120)
    effective_date: date
    assign_date: date | None = None
    scrap_date: date | None = None
    warranty_date: date | None = None
    cost: Decimal | None = None
    period: int = Field(default=0, ge=0)
    maintenance_duration: Decimal | None = Field(default=None, ge=0)
    date_of_calibration: date | None = None
    use_in_pharmacy: bool = False
    note: str | None = None
    color: int = 0


class EquipmentCreate(EquipmentBase):
    pass


class EquipmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    category_id: UUID | None = None
    owner_user_id: UUID | None = None
    technician_user_id: UUID | None = None
    maintenance_team_id: UUID | None = None
    partner_id: UUID | None = None
    partner_ref: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=120)
    serial_no: str | None = Field(default=None, max_length=120)
    effective_date: date | None = None
    assign_date: date | None = None
    scrap_date: date | None = None
    warranty_date: date | None = None
    cost: Decimal | None = None
    period: int | None = Field(default=None, ge=0)
    maintenance_duration: Decimal | None = Field(default=None, ge=0)
    date_of_calibration: date | None = None
    use_in_pharmacy: bool | None = None
    note: str | None = None
    active: bool | None = None
    color: int | None = None


class EquipmentResponse(EquipmentBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    asset_number: str | None
    active: bool
    next_action_date: date | None
    maintenance_count: int = 0
    maintenance_open_count: int = 0


class EquipmentOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    asset_number: str | None
    name: str
    serial_no: str | None
    category: str | None


# ── Requests ─────────────────────────────────────────────────────────────


class RequestBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    equipment_id: UUID
    maintenance_type: MaintenanceType = MaintenanceType.corrective
    priority: int = Field(default=2, ge=0, le=3)
    request_date: date | None = None
    schedule_date: datetime | None = None
    duration: Decimal | None = Field(default=None, ge=0)
    user_id: UUID | None = None
    owner_user_id: UUID | None = None
    maintenance_team_id: UUID | None = None
    description: str | None = None
    email_cc: str | None = Field(default=None, max_length=255)


class RequestCreate(RequestBase):
    pass


class RequestUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    equipment_id: UUID | None = None
    maintenance_type: MaintenanceType | None = None
    kanban_state: KanbanState | None = None
    priority: int | None = Field(default=None, ge=0, le=3)
    request_date: date | None = None
    schedule_date: datetime | None = None
    duration: Decimal | None = Field(default=None, ge=0)
    user_id: UUID | None = None
    owner_user_id: UUID | None = None
    maintenance_team_id: UUID | None = None
    description: str | None = None
    email_cc: str | None = Field(default=None, max_length=255)


class StageChangeRequest(BaseModel):
    stage_id: UUID


class RequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    equipment_id: UUID
    category_id: UUID | None
    maintenance_type: MaintenanceType
    stage_id: UUID
    kanban_state: KanbanState
    priority: int
    request_date: date
    schedule_date: datetime | None
    close_date: date | None
    duration: Decimal | None
    user_id: UUID | None
    owner_user_id: UUID | None
    maintenance_team_id: UUID
    description: str | None
    archive: bool
    email_cc: str | None


# ── Bulk delete (per-row result, mirrors facility's own shape) ────────────


class BulkDeleteRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1)


class BulkDeleteFailure(BaseModel):
    id: UUID
    reason: str


class BulkDeleteResult(BaseModel):
    deleted_ids: list[UUID]
    failed: list[BulkDeleteFailure]


# ── Settings ─────────────────────────────────────────────────────────────


class SettingsResponse(BaseModel):
    notification_thresholds: list[int]


class SettingsUpdate(BaseModel):
    notification_thresholds: list[int] = Field(min_length=1)
