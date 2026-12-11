"""Cost Estimate API endpoints.

ONE router, mounted at ``/pt_costing`` by ``core/module_loader.py`` purely by
directory name.

Sections, in order: catalogue (config), settings, estimates, estimate lines
(task/direct/PK×4), actions (build/quotation/revise/breakdown).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession

from . import services as svc
from .dependencies import (
    require_pt_configure,
    require_pt_create,
    require_pt_delete,
    require_pt_read,
    require_pt_update,
    user_can,
)
from .models import (
    CostEstimateState,
    CostTask,
    DirectCost,
    PkExpense,
    PkModel,
    PkProduction,
    PkSample,
    TaskPhase,
)
from .schemas import (
    CostBreakdownResponse,
    CostDirectLineCreate,
    CostDirectLineResponse,
    CostDirectLineUpdate,
    CostEstimateBulkDelete,
    CostEstimateBulkDeleteResponse,
    CostEstimateCreate,
    CostEstimateListItem,
    CostEstimateResponse,
    CostEstimateRevisionItem,
    CostEstimateUpdate,
    CostingSettingsResponse,
    CostingSettingsUpdate,
    CostPkExpenseLineCreate,
    CostPkExpenseLineResponse,
    CostPkExpenseLineUpdate,
    CostPkModelLineCreate,
    CostPkModelLineResponse,
    CostPkModelLineUpdate,
    CostPkProductionLineCreate,
    CostPkProductionLineResponse,
    CostPkProductionLineUpdate,
    CostPkSampleLineCreate,
    CostPkSampleLineResponse,
    CostPkSampleLineUpdate,
    CostTaskCreate,
    CostTaskLineCreate,
    CostTaskLineResponse,
    CostTaskLineUpdate,
    CostTaskResponse,
    CostTaskUpdate,
    CostTypeCreate,
    CostTypeResponse,
    CostTypeUpdate,
    DirectCostCreate,
    DirectCostResponse,
    DirectCostUpdate,
    LookupBulkDelete,
    LookupBulkDeleteResponse,
    PkListCreate,
    PkListResponse,
    PkListUpdate,
    PkProductionCreate,
    PkProductionResponse,
    PkProductionUpdate,
    PkSampleCreate,
    PkSampleResponse,
    PkSampleUpdate,
    TaskPhaseCreate,
    TaskPhaseResponse,
    TaskPhaseUpdate,
)

router = APIRouter()


# ── Catalogue: Cost Types, Phases (generic lookups) ─────────────────────────


@router.get(
    "/cost-types",
    response_model=list[CostTypeResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_cost_types(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, svc.SIMPLE_LOOKUPS["cost_types"], company_id=company_id)


@router.post(
    "/cost-types",
    response_model=CostTypeResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_cost_type(db: DbSession, company_id: CurrentCompany, data: CostTypeCreate):
    return svc.create_lookup(
        db, svc.SIMPLE_LOOKUPS["cost_types"], data, company_id=company_id
    )


@router.patch(
    "/cost-types/{record_id}",
    response_model=CostTypeResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_cost_type(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: CostTypeUpdate
):
    return svc.update_lookup(
        db, svc.SIMPLE_LOOKUPS["cost_types"], record_id, data, company_id=company_id
    )


@router.delete(
    "/cost-types/{record_id}",
    status_code=204,
    dependencies=[Depends(require_pt_configure)],
)
def delete_cost_type(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(
        db, svc.SIMPLE_LOOKUPS["cost_types"], record_id, company_id=company_id
    )


@router.post(
    "/cost-types/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_cost_types(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(
            db, svc.SIMPLE_LOOKUPS["cost_types"], data.ids, company_id=company_id
        )
    )


@router.get(
    "/phases",
    response_model=list[TaskPhaseResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_phases(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, TaskPhase, company_id=company_id)


@router.post(
    "/phases",
    response_model=TaskPhaseResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_phase(db: DbSession, company_id: CurrentCompany, data: TaskPhaseCreate):
    return svc.create_lookup(db, TaskPhase, data, company_id=company_id)


@router.patch(
    "/phases/{record_id}",
    response_model=TaskPhaseResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_phase(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: TaskPhaseUpdate
):
    return svc.update_lookup(db, TaskPhase, record_id, data, company_id=company_id)


@router.delete(
    "/phases/{record_id}", status_code=204, dependencies=[Depends(require_pt_configure)]
)
def delete_phase(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, TaskPhase, record_id, company_id=company_id)


@router.post(
    "/phases/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_phases(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(db, TaskPhase, data.ids, company_id=company_id)
    )


# ── Catalogue: Tasks ─────────────────────────────────────────────────────────


@router.get(
    "/tasks",
    response_model=list[CostTaskResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_tasks(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, CostTask, company_id=company_id)


@router.post(
    "/tasks",
    response_model=CostTaskResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_task(db: DbSession, company_id: CurrentCompany, data: CostTaskCreate):
    return svc.create_cost_task(db, data, company_id=company_id)


@router.patch(
    "/tasks/{record_id}",
    response_model=CostTaskResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_task(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: CostTaskUpdate
):
    return svc.update_cost_task(db, record_id, data, company_id=company_id)


@router.delete(
    "/tasks/{record_id}", status_code=204, dependencies=[Depends(require_pt_configure)]
)
def delete_task(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, CostTask, record_id, company_id=company_id)


@router.post(
    "/tasks/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_tasks(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(db, CostTask, data.ids, company_id=company_id)
    )


# ── Catalogue: Direct Costs ──────────────────────────────────────────────────


def _direct_cost_response(db, record: DirectCost) -> DirectCostResponse:
    payload = DirectCostResponse.model_validate(record)
    payload.product_name = svc.direct_cost_response_extra(db, record)
    return payload


@router.get(
    "/direct-costs",
    response_model=list[DirectCostResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_direct_costs(db: DbSession, company_id: CurrentCompany):
    records = svc.list_direct_costs(db, company_id=company_id)
    return [_direct_cost_response(db, r) for r in records]


@router.post(
    "/direct-costs",
    response_model=DirectCostResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_direct_cost(
    db: DbSession, company_id: CurrentCompany, data: DirectCostCreate
):
    record = svc.create_direct_cost(db, data, company_id=company_id)
    return _direct_cost_response(db, record)


@router.patch(
    "/direct-costs/{record_id}",
    response_model=DirectCostResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_direct_cost(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: DirectCostUpdate
):
    record = svc.update_direct_cost(db, record_id, data, company_id=company_id)
    return _direct_cost_response(db, record)


@router.delete(
    "/direct-costs/{record_id}",
    status_code=204,
    dependencies=[Depends(require_pt_configure)],
)
def delete_direct_cost(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, DirectCost, record_id, company_id=company_id)


@router.post(
    "/direct-costs/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_direct_costs(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(db, DirectCost, data.ids, company_id=company_id)
    )


# ── Catalogue: PK lists (Models, Expenses share one shape; Samples and
# Productions carry their own fields) ───────────────────────────────────────


@router.get(
    "/pk-models",
    response_model=list[PkListResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_pk_models(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, PkModel, company_id=company_id)


@router.post(
    "/pk-models",
    response_model=PkListResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_pk_model(db: DbSession, company_id: CurrentCompany, data: PkListCreate):
    return svc.create_lookup(db, PkModel, data, company_id=company_id)


@router.patch(
    "/pk-models/{record_id}",
    response_model=PkListResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_pk_model(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: PkListUpdate
):
    return svc.update_lookup(db, PkModel, record_id, data, company_id=company_id)


@router.delete(
    "/pk-models/{record_id}",
    status_code=204,
    dependencies=[Depends(require_pt_configure)],
)
def delete_pk_model(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, PkModel, record_id, company_id=company_id)


@router.post(
    "/pk-models/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_pk_models(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(db, PkModel, data.ids, company_id=company_id)
    )


@router.get(
    "/pk-expenses",
    response_model=list[PkListResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_pk_expenses(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, PkExpense, company_id=company_id)


@router.post(
    "/pk-expenses",
    response_model=PkListResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_pk_expense(db: DbSession, company_id: CurrentCompany, data: PkListCreate):
    return svc.create_lookup(db, PkExpense, data, company_id=company_id)


@router.patch(
    "/pk-expenses/{record_id}",
    response_model=PkListResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_pk_expense(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: PkListUpdate
):
    return svc.update_lookup(db, PkExpense, record_id, data, company_id=company_id)


@router.delete(
    "/pk-expenses/{record_id}",
    status_code=204,
    dependencies=[Depends(require_pt_configure)],
)
def delete_pk_expense(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, PkExpense, record_id, company_id=company_id)


@router.post(
    "/pk-expenses/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_pk_expenses(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(db, PkExpense, data.ids, company_id=company_id)
    )


@router.get(
    "/pk-samples",
    response_model=list[PkSampleResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_pk_samples(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, PkSample, company_id=company_id)


@router.post(
    "/pk-samples",
    response_model=PkSampleResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_pk_sample(db: DbSession, company_id: CurrentCompany, data: PkSampleCreate):
    return svc.create_lookup(db, PkSample, data, company_id=company_id)


@router.patch(
    "/pk-samples/{record_id}",
    response_model=PkSampleResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_pk_sample(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: PkSampleUpdate
):
    return svc.update_lookup(db, PkSample, record_id, data, company_id=company_id)


@router.delete(
    "/pk-samples/{record_id}",
    status_code=204,
    dependencies=[Depends(require_pt_configure)],
)
def delete_pk_sample(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, PkSample, record_id, company_id=company_id)


@router.post(
    "/pk-samples/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_pk_samples(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(db, PkSample, data.ids, company_id=company_id)
    )


@router.get(
    "/pk-productions",
    response_model=list[PkProductionResponse],
    dependencies=[Depends(require_pt_read)],
)
def list_pk_productions(db: DbSession, company_id: CurrentCompany):
    return svc.list_lookup(db, PkProduction, company_id=company_id)


@router.post(
    "/pk-productions",
    response_model=PkProductionResponse,
    status_code=201,
    dependencies=[Depends(require_pt_configure)],
)
def create_pk_production(
    db: DbSession, company_id: CurrentCompany, data: PkProductionCreate
):
    return svc.create_lookup(db, PkProduction, data, company_id=company_id)


@router.patch(
    "/pk-productions/{record_id}",
    response_model=PkProductionResponse,
    dependencies=[Depends(require_pt_configure)],
)
def update_pk_production(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: PkProductionUpdate
):
    return svc.update_lookup(db, PkProduction, record_id, data, company_id=company_id)


@router.delete(
    "/pk-productions/{record_id}",
    status_code=204,
    dependencies=[Depends(require_pt_configure)],
)
def delete_pk_production(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    svc.delete_lookup(db, PkProduction, record_id, company_id=company_id)


@router.post(
    "/pk-productions/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_pt_configure)],
)
def bulk_delete_pk_productions(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=svc.bulk_delete_lookup(
            db, PkProduction, data.ids, company_id=company_id
        )
    )


# ── Settings ─────────────────────────────────────────────────────────────────


@router.get(
    "/settings",
    response_model=CostingSettingsResponse,
    dependencies=[Depends(require_pt_configure)],
)
def get_settings(db: DbSession, company_id: CurrentCompany):
    return svc.get_or_create_settings(db, company_id)


@router.put(
    "/settings",
    response_model=CostingSettingsResponse,
    dependencies=[Depends(require_pt_configure)],
)
def put_settings(
    db: DbSession, company_id: CurrentCompany, data: CostingSettingsUpdate
):
    return svc.update_settings(db, data, company_id=company_id)


# ── Estimates ────────────────────────────────────────────────────────────────


def _estimate_response(
    db: DbSession, estimate, *, user_id: UUID | None
) -> CostEstimateResponse:
    data = svc.estimate_response_data(db, estimate)
    if not user_can(db, user_id, "configure"):
        data["man_hour_rate"] = None
    return CostEstimateResponse(**data)


@router.get(
    "/cost-estimates",
    response_model=Page[CostEstimateListItem],
    dependencies=[Depends(require_pt_read)],
)
def list_cost_estimates(
    db: DbSession,
    company_id: CurrentCompany,
    search: str | None = None,
    state: CostEstimateState | None = None,
    cost_type_id: UUID | None = None,
) -> Page[CostEstimateListItem]:
    query = svc.list_cost_estimates(
        db, company_id=company_id, search=search, state=state, cost_type_id=cost_type_id
    )
    items = []
    for estimate in query.all():
        cost_type = estimate.cost_type or svc.get_or_404(
            db, svc.SIMPLE_LOOKUPS["cost_types"], estimate.cost_type_id, company_id
        )
        totals = svc.compute_totals(estimate, is_pk=cost_type.is_pk)
        net_total = svc.quotation_price(totals, is_pk=cost_type.is_pk)
        items.append(
            CostEstimateListItem(
                id=estimate.id,
                name=estimate.name,
                cost_type_id=estimate.cost_type_id,
                partner_id=estimate.partner_id,
                state=estimate.state,
                is_generated=estimate.is_generated,
                is_quoted=estimate.is_quoted,
                revised=estimate.revised,
                revision_number=estimate.revision_number,
                created_at=estimate.created_at,
                net_total=net_total,
            )
        )
    return paginate(items)


@router.get(
    "/cost-estimates/{estimate_id}",
    response_model=CostEstimateResponse,
    dependencies=[Depends(require_pt_read)],
)
def get_cost_estimate(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    current_user: CurrentUser,
):
    estimate = svc.get_cost_estimate(db, estimate_id, company_id=company_id)
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.post(
    "/cost-estimates",
    response_model=CostEstimateResponse,
    status_code=201,
    dependencies=[Depends(require_pt_create)],
)
def create_cost_estimate(
    db: DbSession,
    company_id: CurrentCompany,
    data: CostEstimateCreate,
    current_user: CurrentUser,
):
    estimate = svc.create_cost_estimate(
        db, data, company_id=company_id, user_id=current_user.user_id
    )
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.patch(
    "/cost-estimates/{estimate_id}",
    response_model=CostEstimateResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_cost_estimate(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostEstimateUpdate,
    current_user: CurrentUser,
):
    estimate = svc.update_cost_estimate(
        db,
        estimate_id,
        data,
        company_id=company_id,
        can_configure=user_can(db, current_user.user_id, "configure"),
        can_adjust=user_can(db, current_user.user_id, "adjust"),
    )
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.delete(
    "/cost-estimates/{estimate_id}",
    status_code=204,
    dependencies=[Depends(require_pt_delete)],
)
def delete_cost_estimate(db: DbSession, company_id: CurrentCompany, estimate_id: UUID):
    svc.delete_cost_estimate(db, estimate_id, company_id=company_id)


@router.post(
    "/cost-estimates/bulk-delete",
    response_model=CostEstimateBulkDeleteResponse,
    dependencies=[Depends(require_pt_delete)],
)
def bulk_delete_cost_estimates(
    db: DbSession, company_id: CurrentCompany, data: CostEstimateBulkDelete
):
    return CostEstimateBulkDeleteResponse(
        deleted=svc.bulk_delete_cost_estimates(db, data.ids, company_id=company_id)
    )


# ── Estimate actions ─────────────────────────────────────────────────────────


@router.post(
    "/cost-estimates/{estimate_id}/build",
    response_model=CostEstimateResponse,
    dependencies=[Depends(require_pt_update)],
)
def build_costing(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    current_user: CurrentUser,
):
    estimate = svc.build_costing(db, estimate_id, company_id=company_id)
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.post(
    "/cost-estimates/{estimate_id}/quotation",
    response_model=CostEstimateResponse,
    dependencies=[Depends(require_pt_create)],
)
def create_quotation(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    current_user: CurrentUser,
):
    estimate = svc.create_quotation(
        db, estimate_id, company_id=company_id, actor_id=current_user.user_id
    )
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.post(
    "/cost-estimates/{estimate_id}/quotation/update",
    response_model=CostEstimateResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_quotation(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    current_user: CurrentUser,
):
    estimate = svc.update_quotation(db, estimate_id, company_id=company_id)
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.post(
    "/cost-estimates/{estimate_id}/revise",
    response_model=CostEstimateResponse,
    dependencies=[Depends(require_pt_update)],
)
def revise_cost_estimate(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    current_user: CurrentUser,
):
    estimate = svc.revise_cost_estimate(db, estimate_id, company_id=company_id)
    return _estimate_response(db, estimate, user_id=current_user.user_id)


@router.get(
    "/cost-estimates/{estimate_id}/revisions",
    response_model=list[CostEstimateRevisionItem],
    dependencies=[Depends(require_pt_read)],
)
def list_revisions(db: DbSession, company_id: CurrentCompany, estimate_id: UUID):
    return svc.list_revisions(db, estimate_id, company_id=company_id)


@router.get(
    "/cost-estimates/{estimate_id}/breakdown",
    response_model=CostBreakdownResponse,
    dependencies=[Depends(require_pt_read)],
)
def get_breakdown(db: DbSession, company_id: CurrentCompany, estimate_id: UUID):
    return svc.get_breakdown(db, estimate_id, company_id=company_id)


# ── Estimate lines: Task lines ───────────────────────────────────────────────


@router.post(
    "/cost-estimates/{estimate_id}/task-lines",
    response_model=CostTaskLineResponse,
    status_code=201,
    dependencies=[Depends(require_pt_update)],
)
def add_task_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostTaskLineCreate,
):
    line = svc.add_task_line(db, estimate_id, data, company_id=company_id)
    return CostTaskLineResponse(
        id=line.id,
        sequence=line.sequence,
        display_type=line.display_type,
        name=line.name,
        phase_id=line.phase_id,
        task_id=line.task_id,
        repeat=line.repeat,
        hour_per_repeat=line.hour_per_repeat,
        num_of_workers=line.num_of_workers,
        total_hours=svc.task_line_total_hours(line),
        current_cost_per_man_hour=line.estimate.man_hour_rate,
        total_cost=svc.task_line_total_cost(line, line.estimate.man_hour_rate),
    )


@router.patch(
    "/cost-estimates/{estimate_id}/task-lines/{line_id}",
    response_model=CostTaskLineResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_task_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    line_id: UUID,
    data: CostTaskLineUpdate,
):
    line = svc.update_task_line(db, estimate_id, line_id, data, company_id=company_id)
    return CostTaskLineResponse(
        id=line.id,
        sequence=line.sequence,
        display_type=line.display_type,
        name=line.name,
        phase_id=line.phase_id,
        task_id=line.task_id,
        repeat=line.repeat,
        hour_per_repeat=line.hour_per_repeat,
        num_of_workers=line.num_of_workers,
        total_hours=svc.task_line_total_hours(line),
        current_cost_per_man_hour=line.estimate.man_hour_rate,
        total_cost=svc.task_line_total_cost(line, line.estimate.man_hour_rate),
    )


@router.delete(
    "/cost-estimates/{estimate_id}/task-lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_pt_update)],
)
def delete_task_line(
    db: DbSession, company_id: CurrentCompany, estimate_id: UUID, line_id: UUID
):
    svc.delete_task_line(db, estimate_id, line_id, company_id=company_id)


# ── Estimate lines: Direct lines ─────────────────────────────────────────────


def _direct_line_response(line) -> CostDirectLineResponse:
    return CostDirectLineResponse(
        id=line.id,
        sequence=line.sequence,
        display_type=line.display_type,
        name=line.name,
        direct_cost_id=line.direct_cost_id,
        units=line.units,
        category_id=line.direct_cost.category_id if line.direct_cost else None,
        description=line.direct_cost.description if line.direct_cost else None,
        cost=svc.direct_line_cost(line),
        total=svc.direct_line_total(line),
    )


@router.post(
    "/cost-estimates/{estimate_id}/direct-lines",
    response_model=CostDirectLineResponse,
    status_code=201,
    dependencies=[Depends(require_pt_update)],
)
def add_direct_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostDirectLineCreate,
):
    return _direct_line_response(
        svc.add_direct_line(db, estimate_id, data, company_id=company_id)
    )


@router.patch(
    "/cost-estimates/{estimate_id}/direct-lines/{line_id}",
    response_model=CostDirectLineResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_direct_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    line_id: UUID,
    data: CostDirectLineUpdate,
):
    return _direct_line_response(
        svc.update_direct_line(db, estimate_id, line_id, data, company_id=company_id)
    )


@router.delete(
    "/cost-estimates/{estimate_id}/direct-lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_pt_update)],
)
def delete_direct_line(
    db: DbSession, company_id: CurrentCompany, estimate_id: UUID, line_id: UUID
):
    svc.delete_direct_line(db, estimate_id, line_id, company_id=company_id)


# ── Estimate lines: PK tables ────────────────────────────────────────────────


@router.post(
    "/cost-estimates/{estimate_id}/pk-model-lines",
    response_model=CostPkModelLineResponse,
    status_code=201,
    dependencies=[Depends(require_pt_update)],
)
def add_pk_model_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostPkModelLineCreate,
):
    line = svc.add_pk_model_line(db, estimate_id, data, company_id=company_id)
    return CostPkModelLineResponse(
        id=line.id,
        model_id=line.model_id,
        cost_per_animal=line.cost_per_animal,
        num_animals=line.num_animals,
        num_spares=line.num_spares,
        sub_total=svc.pk_model_sub_total(line),
    )


@router.patch(
    "/cost-estimates/{estimate_id}/pk-model-lines/{line_id}",
    response_model=CostPkModelLineResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_pk_model_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    line_id: UUID,
    data: CostPkModelLineUpdate,
):
    line = svc.update_pk_model_line(
        db, estimate_id, line_id, data, company_id=company_id
    )
    return CostPkModelLineResponse(
        id=line.id,
        model_id=line.model_id,
        cost_per_animal=line.cost_per_animal,
        num_animals=line.num_animals,
        num_spares=line.num_spares,
        sub_total=svc.pk_model_sub_total(line),
    )


@router.delete(
    "/cost-estimates/{estimate_id}/pk-model-lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_pt_update)],
)
def delete_pk_model_line(
    db: DbSession, company_id: CurrentCompany, estimate_id: UUID, line_id: UUID
):
    svc.delete_pk_model_line(db, estimate_id, line_id, company_id=company_id)


@router.post(
    "/cost-estimates/{estimate_id}/pk-expense-lines",
    response_model=CostPkExpenseLineResponse,
    status_code=201,
    dependencies=[Depends(require_pt_update)],
)
def add_pk_expense_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostPkExpenseLineCreate,
):
    line = svc.add_pk_expense_line(db, estimate_id, data, company_id=company_id)
    return CostPkExpenseLineResponse(
        id=line.id,
        expense_id=line.expense_id,
        unit_cost=line.unit_cost,
        units=line.units,
        sub_total=svc.pk_expense_sub_total(line),
    )


@router.patch(
    "/cost-estimates/{estimate_id}/pk-expense-lines/{line_id}",
    response_model=CostPkExpenseLineResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_pk_expense_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    line_id: UUID,
    data: CostPkExpenseLineUpdate,
):
    line = svc.update_pk_expense_line(
        db, estimate_id, line_id, data, company_id=company_id
    )
    return CostPkExpenseLineResponse(
        id=line.id,
        expense_id=line.expense_id,
        unit_cost=line.unit_cost,
        units=line.units,
        sub_total=svc.pk_expense_sub_total(line),
    )


@router.delete(
    "/cost-estimates/{estimate_id}/pk-expense-lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_pt_update)],
)
def delete_pk_expense_line(
    db: DbSession, company_id: CurrentCompany, estimate_id: UUID, line_id: UUID
):
    svc.delete_pk_expense_line(db, estimate_id, line_id, company_id=company_id)


@router.post(
    "/cost-estimates/{estimate_id}/pk-sample-lines",
    response_model=CostPkSampleLineResponse,
    status_code=201,
    dependencies=[Depends(require_pt_update)],
)
def add_pk_sample_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostPkSampleLineCreate,
):
    line = svc.add_pk_sample_line(db, estimate_id, data, company_id=company_id)
    return CostPkSampleLineResponse(
        id=line.id,
        sample_id=line.sample_id,
        num_samples=line.num_samples,
        time_per_sample=line.time_per_sample,
        subtotal_sample=svc.pk_sample_subtotal_sample(line),
        sub_total=svc.pk_sample_sub_total(line, line.estimate.man_hour_rate),
    )


@router.patch(
    "/cost-estimates/{estimate_id}/pk-sample-lines/{line_id}",
    response_model=CostPkSampleLineResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_pk_sample_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    line_id: UUID,
    data: CostPkSampleLineUpdate,
):
    line = svc.update_pk_sample_line(
        db, estimate_id, line_id, data, company_id=company_id
    )
    return CostPkSampleLineResponse(
        id=line.id,
        sample_id=line.sample_id,
        num_samples=line.num_samples,
        time_per_sample=line.time_per_sample,
        subtotal_sample=svc.pk_sample_subtotal_sample(line),
        sub_total=svc.pk_sample_sub_total(line, line.estimate.man_hour_rate),
    )


@router.delete(
    "/cost-estimates/{estimate_id}/pk-sample-lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_pt_update)],
)
def delete_pk_sample_line(
    db: DbSession, company_id: CurrentCompany, estimate_id: UUID, line_id: UUID
):
    svc.delete_pk_sample_line(db, estimate_id, line_id, company_id=company_id)


@router.post(
    "/cost-estimates/{estimate_id}/pk-production-lines",
    response_model=CostPkProductionLineResponse,
    status_code=201,
    dependencies=[Depends(require_pt_update)],
)
def add_pk_production_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    data: CostPkProductionLineCreate,
):
    line = svc.add_pk_production_line(db, estimate_id, data, company_id=company_id)
    return CostPkProductionLineResponse(
        id=line.id,
        production_id=line.production_id,
        est_hours=line.est_hours,
        labor_rate=line.labor_rate,
        sub_total=svc.pk_production_sub_total(line),
    )


@router.patch(
    "/cost-estimates/{estimate_id}/pk-production-lines/{line_id}",
    response_model=CostPkProductionLineResponse,
    dependencies=[Depends(require_pt_update)],
)
def update_pk_production_line(
    db: DbSession,
    company_id: CurrentCompany,
    estimate_id: UUID,
    line_id: UUID,
    data: CostPkProductionLineUpdate,
):
    line = svc.update_pk_production_line(
        db, estimate_id, line_id, data, company_id=company_id
    )
    return CostPkProductionLineResponse(
        id=line.id,
        production_id=line.production_id,
        est_hours=line.est_hours,
        labor_rate=line.labor_rate,
        sub_total=svc.pk_production_sub_total(line),
    )


@router.delete(
    "/cost-estimates/{estimate_id}/pk-production-lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_pt_update)],
)
def delete_pk_production_line(
    db: DbSession, company_id: CurrentCompany, estimate_id: UUID, line_id: UUID
):
    svc.delete_pk_production_line(db, estimate_id, line_id, company_id=company_id)
