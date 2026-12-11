"""Maintenance & Equipment Register API, mounted at /api/v1/maintenance."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession

from . import bulk_import
from .dependencies import (
    require_mt_configure,
    require_mt_create,
    require_mt_delete,
    require_mt_read,
    require_mt_update,
    user_has_permission,
)
from .models import MaintenanceType
from .schemas import (
    BulkDeleteRequest,
    BulkDeleteResult,
    EquipmentCategoryCreate,
    EquipmentCategoryResponse,
    EquipmentCategoryUpdate,
    EquipmentCreate,
    EquipmentOption,
    EquipmentResponse,
    EquipmentUpdate,
    RequestCreate,
    RequestResponse,
    RequestUpdate,
    SettingsResponse,
    SettingsUpdate,
    StageChangeRequest,
    StageCreate,
    StageResponse,
    StageUpdate,
    TeamCreate,
    TeamDashboardCard,
    TeamResponse,
    TeamUpdate,
)
from .services import categories as category_services
from .services import equipment as equipment_services
from .services import notifications as notification_services
from .services import reports as report_services
from .services import requests as request_services
from .services import stages as stage_services
from .services import teams as team_services

router = APIRouter()


def _can_read_cost(db: DbSession, user: CurrentUser) -> bool:
    return user_has_permission(db, user.user_id, "read_cost")


def _is_manager(db: DbSession, user: CurrentUser) -> bool:
    return user_has_permission(db, user.user_id, "configure")


# ── Equipment ────────────────────────────────────────────────────────────


@router.get(
    "/equipment",
    response_model=Page[EquipmentResponse],
    dependencies=[Depends(require_mt_read)],
)
def list_equipment(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    search: str | None = None,
    category_id: UUID | None = None,
    owner_user_id: UUID | None = None,
    technician_user_id: UUID | None = None,
    team_id: UUID | None = None,
    use_in_pharmacy: bool | None = None,
    status: str = "in_service",
    calibration_due_before: str | None = None,
    sort: str | None = None,
) -> Page[EquipmentResponse]:
    items = equipment_services.list_equipment(
        db,
        company_id=company_id,
        search=search,
        category_id=category_id,
        owner_user_id=owner_user_id,
        technician_user_id=technician_user_id,
        team_id=team_id,
        use_in_pharmacy=use_in_pharmacy,
        status=status,
        calibration_due_before=(
            datetime.fromisoformat(calibration_due_before).date()
            if calibration_due_before
            else None
        ),
        can_read_cost=_can_read_cost(db, user),
        sort=sort,
    )
    return paginate(items)


@router.get(
    "/equipment/options",
    response_model=list[EquipmentOption],
    dependencies=[Depends(require_mt_read)],
)
def equipment_options(
    db: DbSession,
    company_id: CurrentCompany,
    usage: str | None = None,
    use_in_pharmacy: bool | None = None,
    q: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[EquipmentOption]:
    return equipment_services.list_equipment_options(
        db,
        company_id=company_id,
        usage=usage,
        use_in_pharmacy=use_in_pharmacy,
        q=q,
        limit=limit,
    )


@router.get("/equipment/report/equipment-list", dependencies=[Depends(require_mt_read)])
def equipment_list_report(
    db: DbSession,
    company_id: CurrentCompany,
    format: str = Query(default="xlsx", pattern="^(pdf|xlsx|csv)$"),
    category_id: UUID | None = None,
    location: str | None = None,
    owner_user_id: UUID | None = None,
    status: str = Query(default="in_service", pattern="^(in_service|out_of_service)$"),
) -> StreamingResponse:
    data = report_services.build_equipment_list_report(
        db,
        company_id=company_id,
        category_id=category_id,
        location=location,
        owner_user_id=owner_user_id,
        status=status,
    )
    if format == "pdf":
        body = report_services.render_equipment_list_pdf(data)
        media_type = "application/pdf"
    elif format == "csv":
        body = report_services.render_equipment_list_csv(data)
        media_type = "text/csv"
    else:
        body = report_services.render_equipment_list_xlsx(data)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    import io

    filename = f"equipment-list.{format}"
    return StreamingResponse(
        io.BytesIO(body),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/equipment/{equipment_id}",
    response_model=EquipmentResponse,
    dependencies=[Depends(require_mt_read)],
)
def get_equipment(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, equipment_id: UUID
) -> EquipmentResponse:
    return equipment_services.get_equipment(
        db, equipment_id, company_id=company_id, can_read_cost=_can_read_cost(db, user)
    )


@router.post(
    "/equipment",
    response_model=EquipmentResponse,
    status_code=201,
    dependencies=[Depends(require_mt_create)],
)
def create_equipment(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, data: EquipmentCreate
) -> EquipmentResponse:
    return equipment_services.create_equipment(
        db, data, company_id=company_id, can_read_cost=_can_read_cost(db, user)
    )


@router.patch(
    "/equipment/{equipment_id}",
    response_model=EquipmentResponse,
    dependencies=[Depends(require_mt_update)],
)
def update_equipment(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    equipment_id: UUID,
    data: EquipmentUpdate,
) -> EquipmentResponse:
    return equipment_services.update_equipment(
        db,
        equipment_id,
        data,
        company_id=company_id,
        can_read_cost=_can_read_cost(db, user),
    )


@router.post(
    "/equipment/{equipment_id}/out-of-service",
    response_model=EquipmentResponse,
    dependencies=[Depends(require_mt_configure)],
)
def mark_out_of_service(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, equipment_id: UUID
) -> EquipmentResponse:
    equipment_services.set_in_service(
        db, equipment_id, company_id=company_id, in_service=False
    )
    return equipment_services.get_equipment(
        db, equipment_id, company_id=company_id, can_read_cost=_can_read_cost(db, user)
    )


@router.post(
    "/equipment/{equipment_id}/in-service",
    response_model=EquipmentResponse,
    dependencies=[Depends(require_mt_configure)],
)
def mark_in_service(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, equipment_id: UUID
) -> EquipmentResponse:
    equipment_services.set_in_service(
        db, equipment_id, company_id=company_id, in_service=True
    )
    return equipment_services.get_equipment(
        db, equipment_id, company_id=company_id, can_read_cost=_can_read_cost(db, user)
    )


@router.post(
    "/equipment/{equipment_id}/reassign-asset-number",
    response_model=EquipmentResponse,
    dependencies=[Depends(require_mt_configure)],
)
def reassign_asset_number(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, equipment_id: UUID
) -> EquipmentResponse:
    equipment_services.reassign_asset_number(db, equipment_id, company_id=company_id)
    return equipment_services.get_equipment(
        db, equipment_id, company_id=company_id, can_read_cost=_can_read_cost(db, user)
    )


@router.delete(
    "/equipment/{equipment_id}",
    status_code=204,
    dependencies=[Depends(require_mt_delete)],
)
def delete_equipment(
    db: DbSession, company_id: CurrentCompany, equipment_id: UUID
) -> None:
    equipment_services.delete_equipment(db, equipment_id, company_id=company_id)


@router.post(
    "/equipment/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[Depends(require_mt_delete)],
)
def bulk_delete_equipment(
    db: DbSession, company_id: CurrentCompany, data: BulkDeleteRequest
) -> BulkDeleteResult:
    return equipment_services.bulk_delete_equipment(db, data.ids, company_id=company_id)


# ── Equipment CSV import ─────────────────────────────────────────────────


@router.get("/equipment/import/template", dependencies=[Depends(require_mt_configure)])
def equipment_import_template() -> StreamingResponse:
    import io

    body = bulk_import.template_workbook()
    return StreamingResponse(
        io.BytesIO(body),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="equipment-import-template.xlsx"'
        },
    )


@router.post(
    "/equipment/import/preview",
    response_model=bulk_import.ImportOutcome,
    dependencies=[Depends(require_mt_configure)],
)
async def equipment_import_preview(
    db: DbSession, company_id: CurrentCompany, file: UploadFile = File(...)
) -> bulk_import.ImportOutcome:
    return await bulk_import.check_file(db, file, company_id=company_id)


@router.post(
    "/equipment/import",
    response_model=bulk_import.ImportOutcome,
    dependencies=[Depends(require_mt_configure)],
)
async def equipment_import_confirm(
    db: DbSession, company_id: CurrentCompany, file: UploadFile = File(...)
) -> bulk_import.ImportOutcome:
    return await bulk_import.import_file(db, file, company_id=company_id)


# ── Requests ─────────────────────────────────────────────────────────────


@router.get(
    "/requests",
    response_model=Page[RequestResponse],
    dependencies=[Depends(require_mt_read)],
)
def list_requests(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    mine: bool = False,
    to_do: bool = False,
    blocked: bool = False,
    ready: bool = False,
    high_priority: bool = False,
    unscheduled: bool = False,
    cancelled: bool | None = None,
    equipment_id: UUID | None = None,
    category_id: UUID | None = None,
    team_id: UUID | None = None,
    technician_user_id: UUID | None = None,
    stage_id: UUID | None = None,
    maintenance_type: MaintenanceType | None = None,
    sort: str | None = None,
) -> Page[RequestResponse]:
    items = request_services.list_requests(
        db,
        company_id=company_id,
        mine_user_id=user.user_id if mine else None,
        to_do=to_do,
        blocked=blocked,
        ready=ready,
        high_priority=high_priority,
        unscheduled=unscheduled,
        cancelled=cancelled,
        equipment_id=equipment_id,
        category_id=category_id,
        team_id=team_id,
        technician_user_id=technician_user_id,
        stage_id=stage_id,
        maintenance_type=maintenance_type,
        sort=sort,
    )
    return paginate([RequestResponse.model_validate(r) for r in items])


@router.get(
    "/requests/calendar",
    response_model=list[RequestResponse],
    dependencies=[Depends(require_mt_read)],
)
def requests_calendar(
    db: DbSession,
    company_id: CurrentCompany,
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
) -> list[RequestResponse]:
    items = request_services.calendar_window(
        db, company_id=company_id, date_from=from_, date_to=to
    )
    return [RequestResponse.model_validate(r) for r in items]


@router.get(
    "/requests/{request_id}",
    response_model=RequestResponse,
    dependencies=[Depends(require_mt_read)],
)
def get_request(
    db: DbSession, company_id: CurrentCompany, request_id: UUID
) -> RequestResponse:
    return request_services.get_request(db, request_id, company_id=company_id)


@router.post(
    "/requests",
    response_model=RequestResponse,
    status_code=201,
    dependencies=[Depends(require_mt_create)],
)
def create_request(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, data: RequestCreate
) -> RequestResponse:
    return request_services.create_request(
        db, data, company_id=company_id, current_user_id=user.user_id
    )


@router.patch(
    "/requests/{request_id}",
    response_model=RequestResponse,
    dependencies=[Depends(require_mt_update)],
)
def update_request(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    request_id: UUID,
    data: RequestUpdate,
) -> RequestResponse:
    return request_services.update_request(
        db,
        request_id,
        data,
        company_id=company_id,
        actor_user_id=user.user_id,
        is_manager=_is_manager(db, user),
    )


@router.post(
    "/requests/{request_id}/stage",
    response_model=RequestResponse,
    dependencies=[Depends(require_mt_update)],
)
def change_request_stage(
    db: DbSession,
    company_id: CurrentCompany,
    request_id: UUID,
    data: StageChangeRequest,
) -> RequestResponse:
    return request_services.change_stage(
        db, request_id, data.stage_id, company_id=company_id
    )


@router.post(
    "/requests/{request_id}/cancel",
    response_model=RequestResponse,
    dependencies=[Depends(require_mt_update)],
)
def cancel_request(
    db: DbSession, company_id: CurrentCompany, request_id: UUID
) -> RequestResponse:
    return request_services.cancel_request(db, request_id, company_id=company_id)


@router.post(
    "/requests/{request_id}/reopen",
    response_model=RequestResponse,
    dependencies=[Depends(require_mt_update)],
)
def reopen_request(
    db: DbSession, company_id: CurrentCompany, request_id: UUID
) -> RequestResponse:
    return request_services.reopen_request(db, request_id, company_id=company_id)


@router.delete(
    "/requests/{request_id}", status_code=204, dependencies=[Depends(require_mt_delete)]
)
def delete_request(db: DbSession, company_id: CurrentCompany, request_id: UUID) -> None:
    request_services.delete_request(db, request_id, company_id=company_id)


@router.post(
    "/requests/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[Depends(require_mt_delete)],
)
def bulk_delete_requests(
    db: DbSession, company_id: CurrentCompany, data: BulkDeleteRequest
) -> BulkDeleteResult:
    return request_services.bulk_delete_requests(db, data.ids, company_id=company_id)


# ── Dashboard ────────────────────────────────────────────────────────────


@router.get(
    "/dashboard",
    response_model=list[TeamDashboardCard],
    dependencies=[Depends(require_mt_read)],
)
def dashboard(db: DbSession, company_id: CurrentCompany) -> list[TeamDashboardCard]:
    return team_services.dashboard(db, company_id=company_id)


# ── Configuration: categories / teams / stages ──────────────────────────


@router.get(
    "/categories",
    response_model=list[EquipmentCategoryResponse],
    dependencies=[Depends(require_mt_read)],
)
def list_categories(
    db: DbSession, company_id: CurrentCompany
) -> list[EquipmentCategoryResponse]:
    return category_services.list_categories(db, company_id=company_id)


@router.post(
    "/categories",
    response_model=EquipmentCategoryResponse,
    status_code=201,
    dependencies=[Depends(require_mt_configure)],
)
def create_category(
    db: DbSession, company_id: CurrentCompany, data: EquipmentCategoryCreate
) -> EquipmentCategoryResponse:
    return category_services.create_category(db, data, company_id=company_id)


@router.patch(
    "/categories/{category_id}",
    response_model=EquipmentCategoryResponse,
    dependencies=[Depends(require_mt_configure)],
)
def update_category(
    db: DbSession,
    company_id: CurrentCompany,
    category_id: UUID,
    data: EquipmentCategoryUpdate,
) -> EquipmentCategoryResponse:
    return category_services.update_category(
        db, category_id, data, company_id=company_id
    )


@router.delete(
    "/categories/{category_id}",
    status_code=204,
    dependencies=[Depends(require_mt_configure)],
)
def delete_category(
    db: DbSession, company_id: CurrentCompany, category_id: UUID
) -> None:
    category_services.delete_category(db, category_id, company_id=company_id)


@router.get(
    "/teams", response_model=list[TeamResponse], dependencies=[Depends(require_mt_read)]
)
def list_teams(
    db: DbSession, company_id: CurrentCompany, include_inactive: bool = False
) -> list[TeamResponse]:
    return team_services.list_teams(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/teams",
    response_model=TeamResponse,
    status_code=201,
    dependencies=[Depends(require_mt_configure)],
)
def create_team(
    db: DbSession, company_id: CurrentCompany, data: TeamCreate
) -> TeamResponse:
    return team_services.create_team(db, data, company_id=company_id)


@router.patch(
    "/teams/{team_id}",
    response_model=TeamResponse,
    dependencies=[Depends(require_mt_configure)],
)
def update_team(
    db: DbSession, company_id: CurrentCompany, team_id: UUID, data: TeamUpdate
) -> TeamResponse:
    return team_services.update_team(db, team_id, data, company_id=company_id)


@router.delete(
    "/teams/{team_id}", status_code=204, dependencies=[Depends(require_mt_configure)]
)
def delete_team(db: DbSession, company_id: CurrentCompany, team_id: UUID) -> None:
    team_services.delete_team(db, team_id, company_id=company_id)


@router.get(
    "/stages",
    response_model=list[StageResponse],
    dependencies=[Depends(require_mt_read)],
)
def list_stages(db: DbSession, company_id: CurrentCompany) -> list[StageResponse]:
    return stage_services.list_stages(db, company_id=company_id)


@router.post(
    "/stages",
    response_model=StageResponse,
    status_code=201,
    dependencies=[Depends(require_mt_configure)],
)
def create_stage(
    db: DbSession, company_id: CurrentCompany, data: StageCreate
) -> StageResponse:
    return stage_services.create_stage(db, data, company_id=company_id)


@router.patch(
    "/stages/{stage_id}",
    response_model=StageResponse,
    dependencies=[Depends(require_mt_configure)],
)
def update_stage(
    db: DbSession, company_id: CurrentCompany, stage_id: UUID, data: StageUpdate
) -> StageResponse:
    return stage_services.update_stage(db, stage_id, data, company_id=company_id)


@router.delete(
    "/stages/{stage_id}", status_code=204, dependencies=[Depends(require_mt_configure)]
)
def delete_stage(db: DbSession, company_id: CurrentCompany, stage_id: UUID) -> None:
    stage_services.delete_stage(db, stage_id, company_id=company_id)


# ── Settings ─────────────────────────────────────────────────────────────


@router.get(
    "/settings",
    response_model=SettingsResponse,
    dependencies=[Depends(require_mt_configure)],
)
def get_settings(db: DbSession, company_id: CurrentCompany) -> SettingsResponse:
    return SettingsResponse(
        notification_thresholds=notification_services.get_notification_thresholds(
            db, company_id=company_id
        )
    )


@router.patch(
    "/settings",
    response_model=SettingsResponse,
    dependencies=[Depends(require_mt_configure)],
)
def update_settings(
    db: DbSession, company_id: CurrentCompany, data: SettingsUpdate
) -> SettingsResponse:
    thresholds = notification_services.update_notification_thresholds(
        db, data.notification_thresholds, company_id=company_id
    )
    return SettingsResponse(notification_thresholds=thresholds)
