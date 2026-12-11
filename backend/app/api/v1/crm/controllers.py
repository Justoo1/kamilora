import asyncio
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi_pagination import Page, paginate
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from api.v1.sales.schemas import SaleOrderResponse
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response

from . import reports
from .dashboard import dashboard
from .models import CrmOpportunityState
from .report_files import (
    CSV_MIME,
    XLSX_MIME,
    company_ctx,
    render_csv,
    render_pdf_table,
    render_xlsx,
)
from .schemas import (
    CrmBulkResult,
    CrmDashboardResponse,
    CrmDuplicate,
    CrmHandOver,
    CrmOpportunityBulkAssign,
    CrmOpportunityBulkMarkLost,
    CrmOpportunityCreate,
    CrmOpportunityIds,
    CrmOpportunityMarkLost,
    CrmOpportunityMove,
    CrmOpportunityResponse,
    CrmOpportunityUpdate,
    CrmPipelineResponse,
    CrmQuotationCreate,
    CrmReportDataResponse,
    CrmReportFilterSet,
    CrmReportInfo,
    CrmStageCreate,
    CrmStageReorder,
    CrmStageResponse,
    CrmStageUpdate,
    CrmTargetCreate,
    CrmTargetResponse,
    CrmTargetUpdate,
    CrmTeamCreate,
    CrmTeamResponse,
    CrmTeamUpdate,
)
from .scope import can_read_all, holds_permission
from .services import (
    bulk_assign,
    bulk_delete_opportunities,
    bulk_mark_lost,
    create_opportunity,
    create_quotation,
    create_stage,
    create_target,
    create_team,
    delete_opportunity,
    delete_stage,
    delete_target,
    delete_team,
    find_duplicates,
    get_opportunity,
    hand_over,
    link_quotation,
    list_opportunities,
    list_stages,
    list_targets,
    list_teams,
    mark_lost,
    mark_won,
    move_opportunity,
    pipeline,
    reorder_stages,
    restore_opportunity,
    unlink_quotation,
    update_opportunity,
    update_stage,
    update_target,
    update_team,
)

router = APIRouter()


def _scope(db, current_user) -> tuple[UUID | None, bool]:
    """(user id, may see everything) — the pair every opportunity read needs."""
    user_id = current_user.get_uuid()
    return user_id, can_read_all(db, user_id)


# ── Pipeline (the board) ──────────────────────────────────────────────────────


@router.get("/pipeline", response_model=CrmPipelineResponse)
def pipeline_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    mine: bool = Query(
        False, description="Only opportunities I am the salesperson on."
    ),
    unassigned: bool = Query(False),
    salesperson_id: UUID | None = Query(None),
    team_id: UUID | None = Query(None),
    search: str | None = Query(None, max_length=255),
    tag_id: UUID | None = Query(None),
    priority_min: int | None = Query(None, ge=0, le=3),
    _=Depends(require_permission("crm", ["read"])),
):
    user_id, read_all = _scope(db, current_user)
    return pipeline(
        db,
        company_id,
        user_id=user_id,
        read_all=read_all,
        salesperson_id=user_id if mine else salesperson_id,
        unassigned=unassigned,
        team_id=team_id,
        search=search,
        tag_id=tag_id,
        priority_min=priority_min,
    )


# ── Opportunities ─────────────────────────────────────────────────────────────


@router.get("/opportunities", response_model=Page[CrmOpportunityResponse])
def list_opportunities_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    state: list[CrmOpportunityState] | None = Query(None),
    stage_id: UUID | None = Query(None),
    mine: bool = Query(False),
    unassigned: bool = Query(False),
    salesperson_id: UUID | None = Query(None),
    team_id: UUID | None = Query(None),
    partner_id: UUID | None = Query(None),
    search: str | None = Query(None, max_length=255),
    tag_id: UUID | None = Query(None),
    priority_min: int | None = Query(None, ge=0, le=3),
    sort: str = Query(
        "newest", pattern="^(newest|oldest|revenue|closing|priority|name)$"
    ),
    _=Depends(require_permission("crm", ["read"])),
):
    user_id, read_all = _scope(db, current_user)
    return paginate(
        list_opportunities(
            db,
            company_id,
            user_id=user_id,
            read_all=read_all,
            state=state,
            stage_id=stage_id,
            salesperson_id=user_id if mine else salesperson_id,
            unassigned=unassigned,
            team_id=team_id,
            partner_id=partner_id,
            search=search,
            tag_id=tag_id,
            priority_min=priority_min,
            sort=sort,
        )
    )


@router.get("/opportunities/duplicates", response_model=list[CrmDuplicate])
def duplicates_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    name: str | None = Query(None, max_length=255),
    partner_id: UUID | None = Query(None),
    email: str | None = Query(None, max_length=254),
    exclude_id: UUID | None = Query(None),
    _=Depends(require_permission("crm", ["read"])),
):
    user_id, read_all = _scope(db, current_user)
    return find_duplicates(
        db,
        company_id,
        user_id=user_id,
        read_all=read_all,
        name=name,
        partner_id=partner_id,
        email=email,
        exclude_id=exclude_id,
    )


@router.post(
    "/opportunities",
    response_model=CrmOpportunityResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_opportunity_endpoint(
    data: CrmOpportunityCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["create"])),
):
    return create_opportunity(db, company_id, data, actor_id=current_user.get_uuid())


@router.post("/opportunities/bulk-delete", response_model=CrmBulkResult)
def bulk_delete_endpoint(
    data: CrmOpportunityIds,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["delete"])),
):
    user_id, read_all = _scope(db, current_user)
    return bulk_delete_opportunities(
        db, company_id, data.ids, actor_id=user_id, read_all=read_all
    )


@router.post("/opportunities/bulk-mark-lost", response_model=CrmBulkResult)
def bulk_mark_lost_endpoint(
    data: CrmOpportunityBulkMarkLost,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return bulk_mark_lost(db, company_id, data, actor_id=user_id, read_all=read_all)


@router.post("/opportunities/bulk-assign", response_model=CrmBulkResult)
def bulk_assign_endpoint(
    data: CrmOpportunityBulkAssign,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return bulk_assign(db, company_id, data, actor_id=user_id, read_all=read_all)


@router.get("/opportunities/{opportunity_id}", response_model=CrmOpportunityResponse)
def get_opportunity_endpoint(
    opportunity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["read"])),
):
    user_id, read_all = _scope(db, current_user)
    return get_opportunity(
        db, company_id, opportunity_id, user_id=user_id, read_all=read_all
    )


@router.patch("/opportunities/{opportunity_id}", response_model=CrmOpportunityResponse)
def update_opportunity_endpoint(
    opportunity_id: UUID,
    data: CrmOpportunityUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return update_opportunity(
        db, company_id, opportunity_id, data, actor_id=user_id, read_all=read_all
    )


@router.delete(
    "/opportunities/{opportunity_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_opportunity_endpoint(
    opportunity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["delete"])),
):
    user_id, read_all = _scope(db, current_user)
    delete_opportunity(
        db, company_id, opportunity_id, actor_id=user_id, read_all=read_all
    )
    return None


@router.post(
    "/opportunities/{opportunity_id}/move", response_model=CrmOpportunityResponse
)
def move_opportunity_endpoint(
    opportunity_id: UUID,
    data: CrmOpportunityMove,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return move_opportunity(
        db,
        company_id,
        opportunity_id,
        data.stage_id,
        actor_id=user_id,
        read_all=read_all,
    )


@router.post(
    "/opportunities/{opportunity_id}/mark-won", response_model=CrmOpportunityResponse
)
def mark_won_endpoint(
    opportunity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return mark_won(db, company_id, opportunity_id, actor_id=user_id, read_all=read_all)


@router.post(
    "/opportunities/{opportunity_id}/mark-lost", response_model=CrmOpportunityResponse
)
def mark_lost_endpoint(
    opportunity_id: UUID,
    data: CrmOpportunityMarkLost,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return mark_lost(
        db, company_id, opportunity_id, data, actor_id=user_id, read_all=read_all
    )


@router.post(
    "/opportunities/{opportunity_id}/restore", response_model=CrmOpportunityResponse
)
def restore_endpoint(
    opportunity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["restore"])),
):
    user_id, read_all = _scope(db, current_user)
    return restore_opportunity(
        db, company_id, opportunity_id, actor_id=user_id, read_all=read_all
    )


# ── Quotations and hand-over ──────────────────────────────────────────────────


@router.post(
    "/opportunities/{opportunity_id}/quotations",
    response_model=SaleOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_quotation_endpoint(
    opportunity_id: UUID,
    data: CrmQuotationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return create_quotation(
        db, company_id, opportunity_id, data, actor_id=user_id, read_all=read_all
    )


@router.post(
    "/opportunities/{opportunity_id}/quotations/{sale_order_id}",
    response_model=CrmOpportunityResponse,
)
def link_quotation_endpoint(
    opportunity_id: UUID,
    sale_order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return link_quotation(
        db,
        company_id,
        opportunity_id,
        sale_order_id,
        actor_id=user_id,
        read_all=read_all,
    )


@router.delete(
    "/opportunities/{opportunity_id}/quotations/{sale_order_id}",
    response_model=CrmOpportunityResponse,
)
def unlink_quotation_endpoint(
    opportunity_id: UUID,
    sale_order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return unlink_quotation(
        db,
        company_id,
        opportunity_id,
        sale_order_id,
        actor_id=user_id,
        read_all=read_all,
    )


@router.post(
    "/opportunities/{opportunity_id}/hand-over", response_model=CrmOpportunityResponse
)
def hand_over_endpoint(
    opportunity_id: UUID,
    data: CrmHandOver,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["update"])),
):
    user_id, read_all = _scope(db, current_user)
    return hand_over(
        db, company_id, opportunity_id, data, actor_id=user_id, read_all=read_all
    )


# ── Stages ────────────────────────────────────────────────────────────────────


@router.get("/stages", response_model=list[CrmStageResponse])
def list_stages_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = Query(False),
    _=Depends(require_permission("crm", ["read"])),
):
    return list_stages(db, company_id, include_inactive=include_inactive)


@router.post(
    "/stages", response_model=CrmStageResponse, status_code=status.HTTP_201_CREATED
)
def create_stage_endpoint(
    data: CrmStageCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return create_stage(db, company_id, data)


@router.put("/stages/order", response_model=list[CrmStageResponse])
def reorder_stages_endpoint(
    data: CrmStageReorder,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return reorder_stages(db, company_id, data.ids)


@router.patch("/stages/{stage_id}", response_model=CrmStageResponse)
def update_stage_endpoint(
    stage_id: UUID,
    data: CrmStageUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return update_stage(db, company_id, stage_id, data)


@router.delete("/stages/{stage_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_stage_endpoint(
    stage_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    delete_stage(db, company_id, stage_id)
    return None


# ── Teams ─────────────────────────────────────────────────────────────────────


@router.get("/teams", response_model=list[CrmTeamResponse])
def list_teams_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = Query(False),
    _=Depends(require_permission("crm", ["read"])),
):
    return list_teams(db, company_id, include_inactive=include_inactive)


@router.post(
    "/teams", response_model=CrmTeamResponse, status_code=status.HTTP_201_CREATED
)
def create_team_endpoint(
    data: CrmTeamCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return create_team(db, company_id, data)


@router.patch("/teams/{team_id}", response_model=CrmTeamResponse)
def update_team_endpoint(
    team_id: UUID,
    data: CrmTeamUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return update_team(db, company_id, team_id, data)


@router.delete("/teams/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_team_endpoint(
    team_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    delete_team(db, company_id, team_id)
    return None


# ── Dashboard ─────────────────────────────────────────────────────────────────


@router.get("/dashboard", response_model=CrmDashboardResponse)
def dashboard_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    date_from: date | None = Query(
        None, description="Defaults to the first of this month."
    ),
    date_to: date | None = Query(None, description="Defaults to today."),
    mine: bool = Query(False, description="Only my opportunities, even for a manager."),
    _=Depends(require_permission("crm", ["read"])),
):
    user_id, read_all = _scope(db, current_user)
    today = date.today()
    return dashboard(
        db,
        company_id,
        user_id=user_id,
        read_all=read_all,
        date_from=date_from or today.replace(day=1),
        date_to=date_to or today,
        mine=mine,
    )


# ── Targets ───────────────────────────────────────────────────────────────────


@router.get("/targets", response_model=list[CrmTargetResponse])
def list_targets_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    month: date | None = Query(None, description="Any day of the month wanted."),
    _=Depends(require_permission("crm", ["read"])),
):
    user_id, read_all = _scope(db, current_user)
    return list_targets(db, company_id, user_id=user_id, read_all=read_all, month=month)


@router.post(
    "/targets", response_model=CrmTargetResponse, status_code=status.HTTP_201_CREATED
)
def create_target_endpoint(
    data: CrmTargetCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return create_target(db, company_id, data)


@router.patch("/targets/{target_id}", response_model=CrmTargetResponse)
def update_target_endpoint(
    target_id: UUID,
    data: CrmTargetUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    return update_target(db, company_id, target_id, data)


@router.delete("/targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target_endpoint(
    target_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("crm", ["configure"])),
):
    delete_target(db, company_id, target_id)
    return None


# ── Reports ───────────────────────────────────────────────────────────────────


@router.get("/reports", response_model=list[CrmReportInfo])
def list_reports_endpoint(
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_permission("crm", ["read"])),
):
    return [
        CrmReportInfo(
            key=spec.key,
            title=spec.title,
            description=spec.description,
            filters=CrmReportFilterSet(dates=spec.dates),
            section=spec.section,
            allowed=holds_permission(db, current_user.get_uuid(), spec.permission),
        )
        for spec in reports.REPORTS.values()
    ]


@router.get("/reports/{key}")
async def report_endpoint(
    key: str,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    salesperson_id: UUID | None = Query(default=None),
    team_id: UUID | None = Query(default=None),
    format: Literal["json", "csv", "xlsx", "pdf"] = Query(default="json"),
    inline: bool = Query(default=False),
    _=Depends(require_permission("crm", ["read"])),
):
    spec = reports.spec_for(key)
    user_id, read_all = _scope(db, current_user)
    if not holds_permission(db, user_id, spec.permission):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{spec.title} is not yours to open.",
        )
    filters = reports.ReportFilters(
        date_from=date_from,
        date_to=date_to,
        salesperson_id=salesperson_id,
        team_id=team_id,
        user_id=user_id,
        read_all=read_all,
    )
    data = await asyncio.to_thread(spec.build, db, company_id, filters)

    if format == "json":
        return CrmReportDataResponse(
            key=spec.key,
            title=data.title,
            row_count=data.row_count,
            sheets=[
                {
                    "name": sheet.name,
                    "headers": sheet.headers,
                    "preamble": sheet.preamble,
                    "rows": [[reports.json_cell(v) for v in row] for row in sheet.rows],
                }
                for sheet in data.sheets
            ],
        )
    if format == "csv":
        return Response(
            content=render_csv(data),
            media_type=CSV_MIME,
            headers={"Content-Disposition": f'attachment; filename="{spec.key}.csv"'},
        )
    if format == "xlsx":
        payload = await asyncio.to_thread(render_xlsx, data)
        return Response(
            content=payload,
            media_type=XLSX_MIME,
            headers={"Content-Disposition": f'attachment; filename="{spec.key}.xlsx"'},
        )
    company = await asyncio.to_thread(company_ctx, db, company_id)
    pdf = await asyncio.to_thread(
        render_pdf_table, data, company=company, print_date=date.today().isoformat()
    )
    return pdf_response(pdf, f"{spec.key}.pdf", inline=inline)
