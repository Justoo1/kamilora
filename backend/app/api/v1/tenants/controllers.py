"""Routes for many schools on one server (Phase 15).

- ``/tenants/operator/*``: the operator console (``require_operator``).
- ``/tenants/my``: the school's own subscription (its administrators). The
  guard (``guard.py``) keeps ``/tenants/my*`` open to a read-only or
  switched-off school, so it can always pay and export.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query

from api.v1.auth.dependencies import CurrentUser, require_admin, require_operator
from core.dependencies import CurrentCompany, DbSession

from . import services
from .models import AccountState
from .schemas import (
    BulkDeleteResult,
    BulkIds,
    CoverExtend,
    HoldChange,
    MySubscription,
    PlanChange,
    PlanIn,
    PlanOut,
    SchoolDetail,
    SchoolListItem,
    SettingsIn,
    SettingsOut,
    StateChange,
)

router = APIRouter()
operator = [Depends(require_operator)]

NO_CONTENT = status.HTTP_204_NO_CONTENT


# ── Operator: schools ─────────────────────────────────────────────────────────


@router.get(
    "/operator/schools", response_model=Page[SchoolListItem], dependencies=operator
)
def list_schools(
    db: DbSession,
    q: str | None = Query(None, max_length=200),
    state: AccountState | None = None,
    plan_id: UUID | None = None,
    sort: str | None = Query(None),
):
    query = services.schools_query(db, q=q, state=state, plan_id=plan_id, sort=sort)
    return paginate_query(
        db, query, transformer=lambda rows: services.school_rows(db, rows)
    )


@router.get(
    "/operator/schools/{account_id}",
    response_model=SchoolDetail,
    dependencies=operator,
)
def get_school(db: DbSession, account_id: UUID):
    return services.school_detail(db, account_id)


@router.post(
    "/operator/schools/{account_id}/plan",
    response_model=SchoolDetail,
    dependencies=operator,
)
def change_plan(db: DbSession, user: CurrentUser, account_id: UUID, data: PlanChange):
    return services.change_plan(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/state",
    response_model=SchoolDetail,
    dependencies=operator,
)
def change_state(db: DbSession, user: CurrentUser, account_id: UUID, data: StateChange):
    return services.change_state(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/hold",
    response_model=SchoolDetail,
    dependencies=operator,
)
def change_hold(db: DbSession, user: CurrentUser, account_id: UUID, data: HoldChange):
    return services.change_hold(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/cover",
    response_model=SchoolDetail,
    dependencies=operator,
)
def extend_cover(db: DbSession, user: CurrentUser, account_id: UUID, data: CoverExtend):
    return services.extend_cover(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/run",
    response_model=SchoolDetail,
    dependencies=operator,
)
def run_lifecycle(db: DbSession, account_id: UUID):
    """Run the hourly job for this school now."""
    from .lifecycle import run

    run(db, account_ids=[account_id])
    return services.school_detail(db, account_id)


# ── Operator: plans ───────────────────────────────────────────────────────────


@router.get("/operator/plans", response_model=Page[PlanOut], dependencies=operator)
def list_plans(
    db: DbSession,
    q: str | None = Query(None, max_length=200),
    active: bool | None = None,
    sort: str | None = Query(None),
):
    query = services.plans_query(db, q=q, active=active, sort=sort)
    return paginate_query(
        db, query, transformer=lambda rows: services.plan_rows(db, rows)
    )


@router.post(
    "/operator/plans",
    response_model=PlanOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=operator,
)
def create_plan(db: DbSession, data: PlanIn):
    return services.create_plan(db, data)


@router.post(
    "/operator/plans/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=operator,
)
def bulk_delete_plans(db: DbSession, data: BulkIds):
    return services.bulk_delete_plans(db, data.ids)


@router.get("/operator/plans/{plan_id}", response_model=PlanOut, dependencies=operator)
def get_plan(db: DbSession, plan_id: UUID):
    return services.get_plan(db, plan_id)


@router.put("/operator/plans/{plan_id}", response_model=PlanOut, dependencies=operator)
def update_plan(db: DbSession, plan_id: UUID, data: PlanIn):
    return services.update_plan(db, plan_id, data)


@router.delete(
    "/operator/plans/{plan_id}", status_code=NO_CONTENT, dependencies=operator
)
def delete_plan(db: DbSession, plan_id: UUID):
    services.delete_plan(db, plan_id)
    return Response(status_code=NO_CONTENT)


# ── Operator: settings ────────────────────────────────────────────────────────


@router.get("/operator/settings", response_model=SettingsOut, dependencies=operator)
def get_settings(db: DbSession):
    return services.settings_out(db)


@router.put("/operator/settings", response_model=SettingsOut, dependencies=operator)
def update_settings(db: DbSession, data: SettingsIn):
    return services.update_settings(db, data)


# ── The school's own subscription ─────────────────────────────────────────────


@router.get("/my", response_model=MySubscription, dependencies=[Depends(require_admin)])
def my_subscription(db: DbSession, company_id: CurrentCompany):
    return services.my_subscription(db, company_id)
