"""Pydantic v2 schemas for Cost Estimate.

PATCH payloads are all-optional so `model_dump(exclude_unset=True)` only
touches what the caller actually sent; the service layer enforces which
fields a given `state` allows editing (§State machine), since that depends
on more than any single field's own shape.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import CostEstimateState, CostKind, LineDisplayType

# ── Catalogue ────────────────────────────────────────────────────────────────


class CostTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    active: bool = True
    is_pk: bool = False


class CostTypeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    active: bool | None = None
    is_pk: bool | None = None


class CostTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    active: bool
    is_pk: bool


class TaskPhaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class TaskPhaseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)


class TaskPhaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class CostTaskCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    phase_id: UUID
    work_code: str | None = Field(default=None, max_length=64)
    is_default: bool = False


class CostTaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    phase_id: UUID | None = None
    work_code: str | None = Field(default=None, max_length=64)
    is_default: bool | None = None


class CostTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    phase_id: UUID
    work_code: str | None
    is_default: bool


class DirectCostCreate(BaseModel):
    product_id: UUID
    category_id: UUID | None = None
    cost_kind: CostKind
    #: Blank/omitted defaults from the product's own cost (services.py) —
    #: distinct from an explicit 0, so this must default to None, not 0.
    cost: Decimal | None = Field(default=None, ge=0)
    description: str | None = None
    is_default: bool = False


class DirectCostUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: UUID | None = None
    cost_kind: CostKind | None = None
    cost: Decimal | None = Field(default=None, ge=0)
    description: str | None = None
    is_default: bool | None = None


class DirectCostResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID | None
    product_name: str | None = None
    category_id: UUID | None
    cost_kind: CostKind
    cost: Decimal
    description: str | None
    is_default: bool


class PkListCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    cost: Decimal = Field(default=Decimal("0"), ge=0)
    active: bool = True


class PkListUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    cost: Decimal | None = Field(default=None, ge=0)
    active: bool | None = None


class PkListResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    cost: Decimal
    active: bool


class PkSampleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    time: Decimal = Field(default=Decimal("0"), ge=0)
    active: bool = True


class PkSampleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    time: Decimal | None = Field(default=None, ge=0)
    active: bool | None = None


class PkSampleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    time: Decimal
    active: bool


class PkProductionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    labor_rate: Decimal = Field(default=Decimal("0"), ge=0)
    est_hours: Decimal = Field(default=Decimal("0"), ge=0)
    active: bool = True


class PkProductionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    labor_rate: Decimal | None = Field(default=None, ge=0)
    est_hours: Decimal | None = Field(default=None, ge=0)
    active: bool | None = None


class PkProductionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    labor_rate: Decimal
    est_hours: Decimal
    active: bool


class LookupBulkDelete(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)


class LookupBulkDeleteResponse(BaseModel):
    deleted: int


# ── Settings ─────────────────────────────────────────────────────────────────


class CostingSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    cost_per_man_hour: Decimal
    margin_percentage: Decimal


class CostingSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cost_per_man_hour: Decimal | None = Field(default=None, ge=0)
    margin_percentage: Decimal | None = Field(default=None, ge=0)


# ── Estimate lines ───────────────────────────────────────────────────────────


class CostTaskLineCreate(BaseModel):
    sequence: int = 10
    display_type: LineDisplayType | None = None
    name: str | None = None
    phase_id: UUID | None = None
    task_id: UUID | None = None
    repeat: int | None = Field(default=None, ge=0)
    hour_per_repeat: Decimal | None = Field(default=None, ge=0)
    num_of_workers: int | None = Field(default=None, ge=0)


class CostTaskLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sequence: int | None = None
    display_type: LineDisplayType | None = None
    name: str | None = None
    phase_id: UUID | None = None
    task_id: UUID | None = None
    repeat: int | None = Field(default=None, ge=0)
    hour_per_repeat: Decimal | None = Field(default=None, ge=0)
    num_of_workers: int | None = Field(default=None, ge=0)


class CostTaskLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sequence: int
    display_type: LineDisplayType | None
    name: str | None
    phase_id: UUID | None
    task_id: UUID | None
    repeat: int | None
    hour_per_repeat: Decimal | None
    num_of_workers: int | None
    # Derived (services.py — current_cost_per_man_hour is always just the
    # parent estimate's own man_hour_rate at read time).
    total_hours: Decimal
    current_cost_per_man_hour: Decimal
    total_cost: Decimal


class CostDirectLineCreate(BaseModel):
    sequence: int = 10
    display_type: LineDisplayType | None = None
    name: str | None = None
    direct_cost_id: UUID | None = None
    units: int | None = Field(default=None, ge=0)


class CostDirectLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sequence: int | None = None
    display_type: LineDisplayType | None = None
    name: str | None = None
    units: int | None = Field(default=None, ge=0)


class CostDirectLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sequence: int
    display_type: LineDisplayType | None
    name: str | None
    direct_cost_id: UUID | None
    units: int | None
    # Read through live from the catalogue row (never copied onto the line).
    category_id: UUID | None = None
    description: str | None = None
    cost: Decimal = Decimal("0")
    total: Decimal = Decimal("0")


class CostPkModelLineCreate(BaseModel):
    model_id: UUID
    cost_per_animal: Decimal | None = Field(default=None, ge=0)
    num_animals: int | None = Field(default=None, ge=0)
    num_spares: int | None = Field(default=None, ge=0)


class CostPkModelLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: UUID | None = None
    cost_per_animal: Decimal | None = Field(default=None, ge=0)
    num_animals: int | None = Field(default=None, ge=0)
    num_spares: int | None = Field(default=None, ge=0)


class CostPkModelLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    model_id: UUID | None
    cost_per_animal: Decimal | None
    num_animals: int | None
    num_spares: int | None
    sub_total: Decimal


class CostPkExpenseLineCreate(BaseModel):
    expense_id: UUID
    unit_cost: Decimal | None = Field(default=None, ge=0)
    units: int | None = Field(default=None, ge=0)


class CostPkExpenseLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expense_id: UUID | None = None
    unit_cost: Decimal | None = Field(default=None, ge=0)
    units: int | None = Field(default=None, ge=0)


class CostPkExpenseLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    expense_id: UUID
    unit_cost: Decimal | None
    units: int | None
    sub_total: Decimal


class CostPkSampleLineCreate(BaseModel):
    sample_id: UUID
    num_samples: int | None = Field(default=None, ge=0)
    time_per_sample: Decimal | None = Field(default=None, ge=0)


class CostPkSampleLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: UUID | None = None
    num_samples: int | None = Field(default=None, ge=0)
    time_per_sample: Decimal | None = Field(default=None, ge=0)


class CostPkSampleLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sample_id: UUID
    num_samples: int | None
    time_per_sample: Decimal | None
    subtotal_sample: Decimal
    sub_total: Decimal


class CostPkProductionLineCreate(BaseModel):
    production_id: UUID
    est_hours: Decimal | None = Field(default=None, ge=0)
    labor_rate: Decimal | None = Field(default=None, ge=0)


class CostPkProductionLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    production_id: UUID | None = None
    est_hours: Decimal | None = Field(default=None, ge=0)
    labor_rate: Decimal | None = Field(default=None, ge=0)


class CostPkProductionLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    production_id: UUID | None
    est_hours: Decimal | None
    labor_rate: Decimal | None
    sub_total: Decimal


# ── The estimate ─────────────────────────────────────────────────────────────


class CostEstimateCreate(BaseModel):
    cost_type_id: UUID
    quotation_product_id: UUID
    partner_id: UUID | None = None
    description: str | None = None


class CostEstimateUpdate(BaseModel):
    """PATCH payload. ``state``/``name``/``unrevisioned_name``/the quotation
    and revision flags are never set directly here — they only change through
    the dedicated action endpoints (build/quotation/revise)."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    comments: str | None = None
    partner_id: UUID | None = None
    cost_type_id: UUID | None = None
    quotation_product_id: UUID | None = None
    man_hour_rate: Decimal | None = Field(default=None, ge=0)
    #: Super User only — enforced in the service layer, not here.
    adj_percentage: Decimal | None = None
    #: PK fields.
    profit_margin: Decimal | None = Field(default=None, ge=0)
    pk: Decimal | None = Field(default=None, ge=0)

    expected_version: int | None = None


class CostEstimateListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    cost_type_id: UUID
    partner_id: UUID | None
    state: CostEstimateState
    is_generated: bool
    is_quoted: bool
    revised: bool
    revision_number: int
    created_at: datetime
    net_total: Decimal


class AnalyticTotals(BaseModel):
    total_directs: Decimal
    total_labour: Decimal
    sub_total: Decimal
    margin_value: Decimal
    adjustment: Decimal
    net_total: Decimal
    #: Pharmacokinetics only; null for a standard estimate.
    study_subtotal: Decimal | None = None
    study_total_cost: Decimal | None = None


class CostEstimateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    unrevisioned_name: str
    description: str | None
    comments: str | None
    partner_id: UUID | None
    cost_type_id: UUID
    quotation_product_id: UUID
    rel_product_id: UUID | None
    rel_sale_order_id: UUID | None
    state: CostEstimateState
    is_generated: bool
    is_quoted: bool
    revised: bool
    is_revised: bool
    revision_number: int
    revised_date: datetime | None
    parent_id: UUID | None
    active: bool
    user_id: UUID | None
    #: Null for a plain User (§Permissions — Manager+ only; masked in the
    #: controller, not here, since the schema has no access to who's asking).
    man_hour_rate: Decimal | None
    margin_percentage: Decimal
    adj_percentage: Decimal
    profit_margin: Decimal | None
    pk: Decimal | None
    currency: str
    version: int
    created_at: datetime

    totals: AnalyticTotals
    task_lines: list[CostTaskLineResponse] = []
    direct_lines: list[CostDirectLineResponse] = []
    pk_model_lines: list[CostPkModelLineResponse] = []
    pk_expense_lines: list[CostPkExpenseLineResponse] = []
    pk_sample_lines: list[CostPkSampleLineResponse] = []
    pk_production_lines: list[CostPkProductionLineResponse] = []


class CostEstimateRevisionItem(BaseModel):
    """A row in the read-only Revisions tab."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    revision_number: int
    revised_date: datetime | None
    user_id: UUID | None


class CostEstimateBulkDelete(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)


class CostEstimateBulkDeleteResponse(BaseModel):
    deleted: int


# ── Breakdown popup ──────────────────────────────────────────────────────────


class DirectBreakdownRow(BaseModel):
    cost_kind: CostKind
    cost: Decimal


class LabourBreakdownRow(BaseModel):
    phase_id: UUID
    phase_name: str
    cost: Decimal


class CostBreakdownResponse(BaseModel):
    currency: str
    analytic_data: AnalyticTotals
    directs: list[DirectBreakdownRow]
    labour: list[LabourBreakdownRow]
