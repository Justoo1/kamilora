from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from .models import PRIORITY_MAX, PRIORITY_MIN, CrmOpportunityState, CrmStageKind

_PROBABILITY_HELP = (
    "0–100. Set from the stage on every move (New 10, Qualified 30, Quotation "
    "Sent 70…), hand-editable in between while the opportunity is open."
)


# ── Summaries ─────────────────────────────────────────────────────────────────


class CrmUserSummary(BaseModel):
    id: UUID
    full_name: str | None = None
    email: str | None = None


class CrmPartnerSummary(BaseModel):
    id: UUID
    name: str


class CrmTagSummary(BaseModel):
    id: UUID
    name: str
    color: str | None = None


class CrmStageSummary(BaseModel):
    id: UUID
    name: str
    kind: CrmStageKind
    sequence: int
    fold: bool


class CrmTeamSummary(BaseModel):
    id: UUID
    name: str


class CrmQuotationSummary(BaseModel):
    """A linked quotation, as much of it as the opportunity page shows."""

    id: UUID
    name: str | None
    state: str
    amount_total: Decimal
    currency: str
    date_order: date
    probability: Decimal


class CrmStudySummary(BaseModel):
    id: UUID
    title: str
    study_number: str | None
    state: str


# ── Stages ────────────────────────────────────────────────────────────────────


class CrmStageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    sequence: int = Field(default=0, ge=0)
    kind: CrmStageKind = CrmStageKind.open
    probability: Decimal = Field(default=Decimal(10), ge=0, le=100)
    fold: bool = False
    requirements: str | None = None
    on_quotation_sent: bool = False

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Stage name cannot be blank")
        return v


class CrmStageUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    sequence: int | None = Field(default=None, ge=0)
    kind: CrmStageKind | None = None
    probability: Decimal | None = Field(default=None, ge=0, le=100)
    fold: bool | None = None
    requirements: str | None = None
    on_quotation_sent: bool | None = None
    is_active: bool | None = None


class CrmStageResponse(BaseModel):
    id: UUID
    name: str
    sequence: int
    kind: CrmStageKind
    probability: Decimal
    fold: bool
    requirements: str | None
    on_quotation_sent: bool
    is_active: bool
    #: Open opportunities sitting in the stage — shown on the config page so
    #: a manager knows what retiring it would strand.
    opportunity_count: int = 0


class CrmStageReorder(BaseModel):
    ids: list[UUID] = Field(min_length=1)


# ── Teams ─────────────────────────────────────────────────────────────────────


class CrmTeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    leader_id: UUID | None = None
    member_ids: list[UUID] = []

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Team name cannot be blank")
        return v


class CrmTeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    leader_id: UUID | None = None
    member_ids: list[UUID] | None = None
    is_active: bool | None = None


class CrmTeamResponse(BaseModel):
    id: UUID
    name: str
    leader: CrmUserSummary | None
    members: list[CrmUserSummary]
    is_active: bool
    open_count: int = 0
    open_expected_revenue: Decimal = Decimal(0)
    won_this_month_count: int = 0
    won_this_month_revenue: Decimal = Decimal(0)


# ── Opportunities ─────────────────────────────────────────────────────────────


class CrmOpportunityCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    #: Left out, the first open stage by sequence.
    stage_id: UUID | None = None
    partner_id: UUID | None = None
    contact_name: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=128)
    expected_revenue: Decimal = Field(default=Decimal(0), ge=0)
    #: Left out, the stage's own probability.
    probability: Decimal | None = Field(
        default=None, ge=0, le=100, description=_PROBABILITY_HELP
    )
    priority: int = Field(default=0, ge=PRIORITY_MIN, le=PRIORITY_MAX)
    #: Left out, whoever creates it — as with quotations.
    salesperson_id: UUID | None = None
    #: Left out, the creator's team if they are on exactly one.
    team_id: UUID | None = None
    expected_close_on: date | None = None
    description: str | None = None
    referred_by: str | None = Field(default=None, max_length=128)
    source: str | None = Field(default=None, max_length=64)
    tag_ids: list[UUID] = []

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Opportunity name cannot be blank")
        return v


class CrmOpportunityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    #: A stage change through PATCH behaves exactly like a drag on the board.
    stage_id: UUID | None = None
    partner_id: UUID | None = None
    contact_name: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=128)
    expected_revenue: Decimal | None = Field(default=None, ge=0)
    probability: Decimal | None = Field(
        default=None, ge=0, le=100, description=_PROBABILITY_HELP
    )
    priority: int | None = Field(default=None, ge=PRIORITY_MIN, le=PRIORITY_MAX)
    salesperson_id: UUID | None = None
    team_id: UUID | None = None
    expected_close_on: date | None = None
    description: str | None = None
    referred_by: str | None = Field(default=None, max_length=128)
    source: str | None = Field(default=None, max_length=64)
    tag_ids: list[UUID] | None = None


class CrmOpportunityResponse(BaseModel):
    id: UUID
    name: str
    state: CrmOpportunityState
    stage: CrmStageSummary
    stage_entered_at: datetime | None
    days_in_stage: int
    partner: CrmPartnerSummary | None
    contact_name: str | None
    email: str | None
    phone: str | None
    job_title: str | None
    expected_revenue: Decimal
    probability: Decimal
    #: expected_revenue × probability — Odoo's "prorated revenue".
    weighted_revenue: Decimal
    priority: int
    salesperson: CrmUserSummary | None
    team: CrmTeamSummary | None
    expected_close_on: date | None
    won_at: datetime | None
    lost_at: datetime | None
    lost_reason_id: UUID | None
    lost_reason_name: str | None
    lost_from_stage: CrmStageSummary | None
    description: str | None
    referred_by: str | None
    source: str | None
    tags: list[CrmTagSummary]
    quotations: list[CrmQuotationSummary]
    study: CrmStudySummary | None
    created_at: datetime | None
    updated_at: datetime | None


class CrmOpportunityMove(BaseModel):
    stage_id: UUID


class CrmOpportunityMarkLost(BaseModel):
    lost_reason_id: UUID
    note: str | None = Field(default=None, max_length=2000)


class CrmOpportunityIds(BaseModel):
    ids: list[UUID] = Field(min_length=1)


class CrmOpportunityBulkMarkLost(CrmOpportunityMarkLost):
    ids: list[UUID] = Field(min_length=1)


class CrmOpportunityBulkAssign(BaseModel):
    ids: list[UUID] = Field(min_length=1)
    salesperson_id: UUID | None = None


class CrmBulkResult(BaseModel):
    affected: int


class CrmQuotationCreate(BaseModel):
    """What "Create quotation" lets the salesperson choose; everything else
    (customer, salesperson, payment terms) comes from the opportunity."""

    date_order: date | None = None
    validity_date: date | None = None
    note: str | None = None


class CrmHandOver(BaseModel):
    """ "Create enquiry study": hands the deal to Study Radar (decision 1)."""

    title: str | None = Field(default=None, max_length=500)
    enquiry_number: str | None = Field(default=None, max_length=64)


class CrmDuplicate(BaseModel):
    id: UUID
    name: str
    partner_name: str | None
    stage_name: str
    salesperson_name: str | None
    match: Literal["partner_and_name", "email"]


# ── Pipeline ──────────────────────────────────────────────────────────────────


class CrmPipelineColumn(BaseModel):
    stage: CrmStageResponse
    opportunities: list[CrmOpportunityResponse]
    count: int
    expected_revenue: Decimal


class CrmPipelineResponse(BaseModel):
    columns: list[CrmPipelineColumn]
    open_count: int
    open_expected_revenue: Decimal
    #: Whether the caller sees the whole pipeline or only their own.
    read_all: bool


# ── Targets ───────────────────────────────────────────────────────────────────


class CrmTargetCreate(BaseModel):
    user_id: UUID
    #: Any day of the month; stored as the first.
    month: date
    amount: Decimal = Field(ge=0)


class CrmTargetUpdate(BaseModel):
    amount: Decimal = Field(ge=0)


class CrmTargetResponse(BaseModel):
    id: UUID
    user: CrmUserSummary
    month: date
    amount: Decimal
    #: What that salesperson won in that month, for the progress bar.
    won_revenue: Decimal


# ── Dashboard ─────────────────────────────────────────────────────────────────


class CrmDashboardStage(BaseModel):
    stage_id: UUID
    name: str
    count: int
    expected_revenue: Decimal


class CrmDashboardMonth(BaseModel):
    month: date
    won_count: int
    won_revenue: Decimal
    lost_count: int
    lost_revenue: Decimal


class CrmDashboardReason(BaseModel):
    reason: str
    count: int
    revenue: Decimal


class CrmDashboardDeal(BaseModel):
    id: UUID
    name: str
    partner_name: str | None
    stage_name: str
    salesperson_name: str | None
    expected_revenue: Decimal
    probability: Decimal


class CrmDashboardSalesperson(BaseModel):
    user: CrmUserSummary | None
    open_count: int
    open_expected_revenue: Decimal
    won_count: int
    won_revenue: Decimal
    lost_count: int


class CrmDashboardResponse(BaseModel):
    date_from: date
    date_to: date
    mine: bool
    read_all: bool
    open_count: int
    open_expected_revenue: Decimal
    open_weighted_revenue: Decimal
    unassigned_count: int
    won_count: int
    won_revenue: Decimal
    lost_count: int
    lost_revenue: Decimal
    #: Won ÷ (won + lost) in the window, as a percentage; None when nothing closed.
    win_ratio: Decimal | None
    #: Average days from creation to won, for deals won in the window.
    avg_days_to_close: Decimal | None
    #: Sum of the targets for the months the window covers; None when none set.
    target_amount: Decimal | None
    funnel: list[CrmDashboardStage]
    won_lost_by_month: list[CrmDashboardMonth]
    lost_by_reason: list[CrmDashboardReason]
    top_deals: list[CrmDashboardDeal]
    by_salesperson: list[CrmDashboardSalesperson]


# ── Reports ───────────────────────────────────────────────────────────────────


class CrmReportFilterSet(BaseModel):
    dates: bool = True
    salesperson: bool = True
    team: bool = True


class CrmReportInfo(BaseModel):
    """One card of the Reports page."""

    key: str
    title: str
    description: str
    filters: CrmReportFilterSet
    #: The page's section: "pipeline", "outcomes" or "data".
    section: str
    allowed: bool


class CrmReportSheetResponse(BaseModel):
    name: str
    headers: list[str]
    preamble: list[str]
    rows: list[list[str | float | int | bool | None]]


class CrmReportDataResponse(BaseModel):
    key: str
    title: str
    row_count: int
    sheets: list[CrmReportSheetResponse]
