import asyncio
from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from api.v1.company.models import Company
from api.v1.users.models import User
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf
from core.validators import company_today, field_error

from . import report_contexts
from .dependencies import (
    held_verbs,
    require_dvt_capa_manage,
    require_dvt_configure,
    require_dvt_deviation_investigate,
    require_dvt_deviation_report,
    require_dvt_read,
)
from .domain.state_machine import (
    CapaState,
    DeviationDepartment,
    DeviationFunctionalArea,
    DeviationState,
)
from .schemas import (
    CapaActionCreate,
    CapaActionResponse,
    CapaActionUpdate,
    CapaListItem,
    CapaResponse,
    CapaTransitionRequest,
    CapaUpdate,
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    DashboardResponse,
    DeviationCreate,
    DeviationListItem,
    DeviationResponse,
    DeviationResponsibleUpdate,
    DeviationTransitionRequest,
    DeviationUpdate,
    GlpSubsectionCreate,
    GlpSubsectionResponse,
    GlpSubsectionUpdate,
    SignatureResponse,
    TrendBucket,
)
from .services import analytics as analytics_service
from .services import capa as capa_service
from .services import dashboard as dashboard_service
from .services import deviations as deviations_service
from .services import esignature as esignature_service
from .services import exports as exports_service
from .services import lookups as lookups_service

router = APIRouter()

#: Default lookback window for the analytics endpoints when the caller
#: doesn't pick a custom range — matches the dashboard's own default.
_DEFAULT_ANALYTICS_WINDOW_DAYS = 90

_SEARCH_MAX = 200

_SORT_DESCRIPTION = (
    "Column key to sort by (click-a-heading sorting); prefix with '-' for "
    "descending. Unknown keys fall back to the default order."
)


def _check_range(date_from: date | None, date_to: date | None) -> None:
    """A from/to filter pair can't be reversed (CB-01)."""
    if date_from is not None and date_to is not None and date_to < date_from:
        raise field_error("date_to", "To date must be on or after From date.")


def _company_date_format(db, company_id) -> str:
    fmt = db.query(Company.date_format).filter(Company.id == company_id).scalar()
    return fmt or "MM/DD/YYYY"


_EXPORT_MIME_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


# ── Category (ERP-602) ───────────────────────────────────────────────────


@router.post(
    "/categories",
    response_model=CategoryResponse,
    dependencies=[Depends(require_dvt_configure)],
)
def create_category(db: DbSession, company_id: CurrentCompany, data: CategoryCreate):
    return lookups_service.create_category(
        db, company_id=company_id, **data.model_dump()
    )


@router.get(
    "/categories",
    response_model=list[CategoryResponse],
    dependencies=[Depends(require_dvt_read)],
)
def list_categories(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(
        default=None,
        max_length=_SEARCH_MAX,
        description="Search the category code, name and description.",
    ),
):
    return lookups_service.list_categories(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get(
    "/categories/{category_id}",
    response_model=CategoryResponse,
    dependencies=[Depends(require_dvt_read)],
)
def get_category(db: DbSession, company_id: CurrentCompany, category_id: UUID):
    return lookups_service.get_category(db, category_id, company_id=company_id)


@router.patch(
    "/categories/{category_id}",
    response_model=CategoryResponse,
    dependencies=[Depends(require_dvt_configure)],
)
def update_category(
    db: DbSession, company_id: CurrentCompany, category_id: UUID, data: CategoryUpdate
):
    return lookups_service.update_category(
        db, category_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )


# ── GLP Subsection (ERP-602) ─────────────────────────────────────────────


@router.post(
    "/glp-subsections",
    response_model=GlpSubsectionResponse,
    dependencies=[Depends(require_dvt_configure)],
)
def create_glp_subsection(
    db: DbSession, company_id: CurrentCompany, data: GlpSubsectionCreate
):
    return lookups_service.create_glp_subsection(
        db, company_id=company_id, **data.model_dump()
    )


@router.get(
    "/glp-subsections",
    response_model=list[GlpSubsectionResponse],
    dependencies=[Depends(require_dvt_read)],
)
def list_glp_subsections(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(
        default=None,
        max_length=_SEARCH_MAX,
        description="Search the GLP subsection code, name and description.",
    ),
):
    return lookups_service.list_glp_subsections(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get(
    "/glp-subsections/{glp_subsection_id}",
    response_model=GlpSubsectionResponse,
    dependencies=[Depends(require_dvt_read)],
)
def get_glp_subsection(
    db: DbSession, company_id: CurrentCompany, glp_subsection_id: UUID
):
    return lookups_service.get_glp_subsection(
        db, glp_subsection_id, company_id=company_id
    )


@router.patch(
    "/glp-subsections/{glp_subsection_id}",
    response_model=GlpSubsectionResponse,
    dependencies=[Depends(require_dvt_configure)],
)
def update_glp_subsection(
    db: DbSession,
    company_id: CurrentCompany,
    glp_subsection_id: UUID,
    data: GlpSubsectionUpdate,
):
    return lookups_service.update_glp_subsection(
        db,
        glp_subsection_id,
        company_id=company_id,
        **data.model_dump(exclude_unset=True),
    )


# ── Deviation / NCR (ERP-603 — no transition endpoint yet, see ERP-605) ──


@router.post(
    "/deviations",
    response_model=DeviationResponse,
    dependencies=[Depends(require_dvt_deviation_report)],
)
def create_deviation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: DeviationCreate,
):
    fields = data.model_dump(exclude={"record_type", "description"})
    return deviations_service.create_deviation(
        db,
        company_id=company_id,
        actor_id=current_user.user_id,
        record_type=data.record_type,
        description=data.description,
        **fields,
    )


@router.get(
    "/deviations",
    response_model=Page[DeviationListItem],
    dependencies=[Depends(require_dvt_read)],
)
def list_deviations(
    db: DbSession,
    company_id: CurrentCompany,
    state: DeviationState | None = Query(default=None),
    severity: str | None = Query(default=None),
    functional_area: DeviationFunctionalArea | None = Query(default=None),
    department_impacted: DeviationDepartment | None = Query(default=None),
    category_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    active_only: bool = Query(default=False),
    overdue_only: bool = Query(default=False),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    q: str | None = Query(
        default=None,
        max_length=_SEARCH_MAX,
        description="Search the deviation/NCR number, description and the "
        "protocol/facility deviation numbers.",
    ),
    sort: str | None = Query(
        default=None, max_length=64, description=_SORT_DESCRIPTION
    ),
):
    _check_range(date_from, date_to)
    rows = deviations_service.list_deviations(
        db,
        company_id=company_id,
        state=state,
        severity=severity,
        functional_area=functional_area,
        department_impacted=department_impacted,
        category_id=category_id,
        include_inactive=include_inactive,
        active_only=active_only,
        overdue_only=overdue_only,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )
    return paginate(rows)


@router.get("/deviations/export", dependencies=[Depends(require_dvt_read)])
def export_deviations(
    db: DbSession,
    company_id: CurrentCompany,
    fmt: str = Query(default="csv", pattern="^(csv|xlsx)$"),
    state: DeviationState | None = Query(default=None),
    severity: str | None = Query(default=None),
    functional_area: DeviationFunctionalArea | None = Query(default=None),
    department_impacted: DeviationDepartment | None = Query(default=None),
    category_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    active_only: bool = Query(default=False),
    overdue_only: bool = Query(default=False),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    q: str | None = Query(default=None, max_length=_SEARCH_MAX),
    sort: str | None = Query(default=None, max_length=64),
):
    """Same filters as ``GET /deviations`` — the export is always of what the
    list view is currently showing, never a separate unfiltered dump.

    Registered BEFORE ``/deviations/{deviation_id}`` on purpose: Starlette
    matches path patterns in registration order, and a single-segment literal
    route (``/deviations/export``) and a single-segment param route
    (``/deviations/{deviation_id}``) structurally conflict — whichever is
    registered first wins the match. Declared after it, this endpoint would
    be silently unreachable (every request would hit ``get_deviation`` with
    ``deviation_id="export"`` and 422 on UUID parsing instead) — a real bug
    caught by inspecting ``router.routes`` directly, not by curling a URL.
    """
    _check_range(date_from, date_to)
    rows = deviations_service.list_deviations(
        db,
        company_id=company_id,
        state=state,
        severity=severity,
        functional_area=functional_area,
        department_impacted=department_impacted,
        category_id=category_id,
        include_inactive=include_inactive,
        active_only=active_only,
        overdue_only=overdue_only,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )
    payload = exports_service.export_deviations(
        rows, fmt=fmt, date_format=_company_date_format(db, company_id)
    )
    filename = f"deviations.{fmt}"
    return Response(
        content=payload,
        media_type=_EXPORT_MIME_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/deviations/{deviation_id}",
    response_model=DeviationResponse,
    dependencies=[Depends(require_dvt_read)],
)
def get_deviation(db: DbSession, company_id: CurrentCompany, deviation_id: UUID):
    return deviations_service.get_deviation(db, deviation_id, company_id=company_id)


@router.patch(
    "/deviations/{deviation_id}",
    response_model=DeviationResponse,
    dependencies=[Depends(require_dvt_read)],
)
def update_deviation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    deviation_id: UUID,
    data: DeviationUpdate,
):
    """Severity edit restriction (ERP-612) — one check, in one place: no
    second copy of this logic lives in the service layer, unlike the legacy
    module's duplicated write()-guard + computed-field pair that could drift
    out of sync. ``is_active`` (archive/unarchive) is gated the same way,
    one verb check alongside it."""
    fields = data.model_dump(exclude_unset=True)
    if "severity" in fields and "deviation_edit_severity" not in held_verbs(
        db, current_user.user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to change a deviation's severity.",
        )
    if "is_active" in fields and "archive" not in held_verbs(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to archive or unarchive a deviation.",
        )
    return deviations_service.update_deviation(
        db, deviation_id, company_id=company_id, **fields
    )


@router.get(
    "/deviations/{deviation_id}/responsible",
    response_model=list[UUID],
    dependencies=[Depends(require_dvt_read)],
)
def list_deviation_responsible(
    db: DbSession, company_id: CurrentCompany, deviation_id: UUID
):
    return deviations_service.list_responsible_users(
        db, deviation_id, company_id=company_id
    )


@router.put(
    "/deviations/{deviation_id}/responsible",
    response_model=list[UUID],
    dependencies=[Depends(require_dvt_deviation_investigate)],
)
def set_deviation_responsible(
    db: DbSession,
    company_id: CurrentCompany,
    deviation_id: UUID,
    data: DeviationResponsibleUpdate,
):
    return deviations_service.set_responsible_users(
        db, deviation_id, company_id=company_id, user_ids=data.user_ids
    )


@router.post(
    "/deviations/{deviation_id}/transition",
    response_model=DeviationResponse,
    dependencies=[Depends(require_dvt_read)],
)
def transition_deviation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    deviation_id: UUID,
    data: DeviationTransitionRequest,
):
    """Move a deviation/NCR through its lifecycle.

    Guarded by ``read`` rather than a specific verb — the transition table
    names the verb each move needs, and the service enforces it per move
    (same reasoning as qadm's own transition endpoints).
    """
    return deviations_service.transition_deviation(
        db,
        deviation_id,
        company_id=company_id,
        target=data.target,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
        pin=data.pin,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        signature_image_base64=data.signature_image,
    )


@router.get(
    "/deviations/{deviation_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_dvt_read)],
)
def list_deviation_signatures(
    db: DbSession, company_id: CurrentCompany, deviation_id: UUID
):
    return esignature_service.list_signatures(
        db,
        company_id=company_id,
        entity_type=deviations_service.ENTITY_TYPE,
        entity_id=deviation_id,
    )


# ── CAPA (Sprint 3 — ERP-608/609/610) ────────────────────────────────────


@router.post(
    "/deviations/{deviation_id}/convert-to-capa",
    response_model=CapaResponse,
    dependencies=[Depends(require_dvt_capa_manage)],
)
def convert_deviation_to_capa(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    deviation_id: UUID,
):
    return capa_service.spawn_capa_from_deviation(
        db, deviation_id, company_id=company_id, actor_id=current_user.user_id
    )


@router.get(
    "/capas",
    response_model=Page[CapaListItem],
    dependencies=[Depends(require_dvt_read)],
)
def list_capas(
    db: DbSession,
    company_id: CurrentCompany,
    state: CapaState | None = Query(default=None),
    q: str | None = Query(
        default=None,
        max_length=_SEARCH_MAX,
        description="Search the CAPA number and problem description.",
    ),
    sort: str | None = Query(
        default=None, max_length=64, description=_SORT_DESCRIPTION
    ),
    deviation_id: UUID | None = Query(
        default=None, description="Only this deviation's CAPAs."
    ),
):
    rows = capa_service.list_capas(
        db,
        company_id=company_id,
        state=state,
        q=q,
        sort=sort,
        deviation_id=deviation_id,
    )
    return paginate(rows)


@router.get("/capas/export", dependencies=[Depends(require_dvt_read)])
def export_capas(
    db: DbSession,
    company_id: CurrentCompany,
    fmt: str = Query(default="csv", pattern="^(csv|xlsx)$"),
    state: CapaState | None = Query(default=None),
    q: str | None = Query(default=None, max_length=_SEARCH_MAX),
    sort: str | None = Query(default=None, max_length=64),
):
    """Registered before ``/capas/{capa_id}`` for the same routing reason
    documented on ``export_deviations`` above."""
    rows = capa_service.list_capas(
        db, company_id=company_id, state=state, q=q, sort=sort
    )
    owner_ids = {c.owner_id for c in rows if c.owner_id is not None}
    owner_names = {
        u.id: str((u.profile.full_name if u.profile else None) or u.email)
        for u in (
            db.query(User).filter(User.id.in_(owner_ids)).all() if owner_ids else []
        )
    }
    payload = exports_service.export_capas(
        rows,
        fmt=fmt,
        owner_names=owner_names,
        date_format=_company_date_format(db, company_id),
    )
    filename = f"capas.{fmt}"
    return Response(
        content=payload,
        media_type=_EXPORT_MIME_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/capas/{capa_id}",
    response_model=CapaResponse,
    dependencies=[Depends(require_dvt_read)],
)
def get_capa(db: DbSession, company_id: CurrentCompany, capa_id: UUID):
    return capa_service.get_capa(db, capa_id, company_id=company_id)


@router.patch(
    "/capas/{capa_id}",
    response_model=CapaResponse,
    dependencies=[Depends(require_dvt_read)],
)
def update_capa(
    db: DbSession, company_id: CurrentCompany, capa_id: UUID, data: CapaUpdate
):
    return capa_service.update_capa(
        db, capa_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )


@router.post(
    "/capas/{capa_id}/transition",
    response_model=CapaResponse,
    dependencies=[Depends(require_dvt_read)],
)
def transition_capa(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    capa_id: UUID,
    data: CapaTransitionRequest,
):
    """Move a CAPA through its lifecycle.

    Guarded by ``read`` rather than a specific verb — the transition table
    names the verb each move needs, and the service enforces it per move.
    """
    return capa_service.transition_capa(
        db,
        capa_id,
        company_id=company_id,
        target=data.target,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
        pin=data.pin,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        signature_image_base64=data.signature_image,
    )


@router.get(
    "/capas/{capa_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_dvt_read)],
)
def list_capa_signatures(db: DbSession, company_id: CurrentCompany, capa_id: UUID):
    return esignature_service.list_signatures(
        db,
        company_id=company_id,
        entity_type=capa_service.ENTITY_TYPE,
        entity_id=capa_id,
    )


@router.post(
    "/capas/{capa_id}/actions",
    response_model=CapaActionResponse,
    dependencies=[Depends(require_dvt_capa_manage)],
)
def create_capa_action(
    db: DbSession, company_id: CurrentCompany, capa_id: UUID, data: CapaActionCreate
):
    return capa_service.create_capa_action(
        db,
        capa_id,
        company_id=company_id,
        description=data.description,
        owner_id=data.owner_id,
        due_date=data.due_date,
    )


@router.get(
    "/capas/{capa_id}/actions",
    response_model=list[CapaActionResponse],
    dependencies=[Depends(require_dvt_read)],
)
def list_capa_actions(db: DbSession, company_id: CurrentCompany, capa_id: UUID):
    return capa_service.list_capa_actions(db, capa_id, company_id=company_id)


@router.patch(
    "/capas/{capa_id}/actions/{action_id}",
    response_model=CapaActionResponse,
    dependencies=[Depends(require_dvt_read)],
)
def update_capa_action(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    capa_id: UUID,
    action_id: UUID,
    data: CapaActionUpdate,
):
    """Row-scoped: a bare 'CAPA Action Owner' may only update their own row.

    Guarded by ``read`` rather than ``capa_action_update`` directly, because
    the service also accepts a ``capa_manage`` holder acting on any row — the
    service is where the real check (ownership + verb) happens.
    """
    return capa_service.update_capa_action(
        db,
        capa_id,
        action_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        **data.model_dump(exclude_unset=True),
    )


# ── Analytics & Dashboard (Sprint 5 — ERP-615/616) ────────────────────────


@router.get(
    "/deviations/analytics/trend",
    response_model=list[TrendBucket],
    dependencies=[Depends(require_dvt_read)],
)
def get_deviation_trend(
    db: DbSession,
    company_id: CurrentCompany,
    group_by: str = Query(
        ...,
        pattern="^(functional_area|department_impacted|category_id|severity|month|quarter)$",
    ),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
):
    _check_range(date_from, date_to)
    date_to = date_to or company_today(db, company_id)
    date_from = date_from or (date_to - timedelta(days=_DEFAULT_ANALYTICS_WINDOW_DAYS))
    return analytics_service.get_deviation_trend(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        group_by=group_by,
    )


@router.get(
    "/deviations/analytics/top-problem-areas",
    response_model=list[TrendBucket],
    dependencies=[Depends(require_dvt_read)],
)
def get_top_problem_areas(
    db: DbSession,
    company_id: CurrentCompany,
    dimension: str = Query(
        ..., pattern="^(functional_area|department_impacted|category_id|severity)$"
    ),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=20),
):
    _check_range(date_from, date_to)
    date_to = date_to or company_today(db, company_id)
    date_from = date_from or (date_to - timedelta(days=_DEFAULT_ANALYTICS_WINDOW_DAYS))
    return analytics_service.get_top_problem_areas(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        dimension=dimension,
        limit=limit,
    )


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    dependencies=[Depends(require_dvt_read)],
)
def get_dashboard(db: DbSession, company_id: CurrentCompany):
    return dashboard_service.get_dashboard(
        db, company_id=company_id, today=company_today(db, company_id)
    )


# ── Reports (Sprint 6 — ERP-618/619) ──────────────────────────────────────


@router.get("/deviations/{deviation_id}/pdf", dependencies=[Depends(require_dvt_read)])
async def get_deviation_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    deviation_id: UUID,
    inline: bool = Query(default=True),
):
    deviation = deviations_service.get_deviation(
        db, deviation_id, company_id=company_id
    )
    ctx = await asyncio.to_thread(
        report_contexts.deviation_report_pdf_ctx,
        db,
        company_id=company_id,
        deviation_id=deviation_id,
    )
    pdf = await asyncio.to_thread(
        render_pdf, "deviation_tracker/deviation_report.html", ctx
    )
    return pdf_response(pdf, f"{deviation.deviation_number}.pdf", inline=inline)


@router.get("/capas/{capa_id}/pdf", dependencies=[Depends(require_dvt_read)])
async def get_capa_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    capa_id: UUID,
    inline: bool = Query(default=True),
):
    capa = capa_service.get_capa(db, capa_id, company_id=company_id)
    ctx = await asyncio.to_thread(
        report_contexts.capa_report_pdf_ctx, db, company_id=company_id, capa_id=capa_id
    )
    pdf = await asyncio.to_thread(render_pdf, "deviation_tracker/capa_report.html", ctx)
    return pdf_response(pdf, f"{capa.capa_number}.pdf", inline=inline)
