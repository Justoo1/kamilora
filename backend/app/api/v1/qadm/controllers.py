import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from . import report_contexts
from .dependencies import (
    held_verbs,
    require_qadm_archive,
    require_qadm_capa_manage,
    require_qadm_configure,
    require_qadm_create_audit,
    require_qadm_delete_audit,
    require_qadm_deviation_report,
    require_qadm_manage_findings,
    require_qadm_read,
    require_qadm_report_dm_action,
    require_qadm_update_audit,
)
from .domain.state_machine import (
    AuditState,
    CapaState,
    DeviationRecordType,
    DeviationState,
    DocumentFormatState,
    FindingDispositionOutcome,
)
from .schemas import (
    AuditCreate,
    AuditListItem,
    AuditResponse,
    AuditTransitionRequest,
    AuditTypeCreate,
    AuditTypeResponse,
    AuditTypeUpdate,
    AuditUpdate,
    BulkDeleteRequest,
    BulkDeleteResult,
    CapaActionCreate,
    CapaActionResponse,
    CapaActionUpdate,
    CapaCreate,
    CapaListItem,
    CapaResponse,
    CapaTransitionRequest,
    CapaUpdate,
    CatalogImportRequest,
    CatalogImportResult,
    DeviationCreate,
    DeviationListItem,
    DeviationResponse,
    DeviationTransitionRequest,
    DeviationUpdate,
    DocumentFormatActionCreate,
    DocumentFormatActionResponse,
    DocumentFormatActionUpdate,
    DocumentFormatCreate,
    DocumentFormatListItem,
    DocumentFormatResponse,
    DocumentFormatTaskResponse,
    DocumentFormatTaskTemplateCreate,
    DocumentFormatTaskTemplateResponse,
    DocumentFormatTaskTemplateUpdate,
    DocumentFormatTaskUpdate,
    DocumentFormatTransitionRequest,
    DocumentFormatTypeCreate,
    DocumentFormatTypeResponse,
    DocumentFormatTypeUpdate,
    DocumentFormatUpdate,
    FindingCreate,
    FindingResponse,
    FindingTransitionRequest,
    FormatTaskTransitionRequest,
    InLifeAuditTypeCreate,
    InLifeAuditTypeResponse,
    InLifeAuditTypeUpdate,
    QadmDashboardResponse,
    ReportOwnerLookupItem,
    RoomLookupItem,
    SignatureResponse,
    StudyLookupItem,
    TransitionOption,
)
from .services import audit_types as audit_types_service
from .services import audits as audits_service
from .services import bulk as bulk_service
from .services import capa as capa_service
from .services import dashboard as dashboard_service
from .services import deviations as deviations_service
from .services import document_format as document_format_service
from .services import esignature as esignature_service
from .services import findings as findings_service
from .services import guards as guards_service
from .services import lookups as lookups_service

router = APIRouter()

#: Free-text search (``?q=``) — matched with ``core/search.py::ilike_any``,
#: so ``%`` and ``_`` are literal characters, not wildcards (CB-15).
SearchQuery = Query(default=None, max_length=200)
#: Column sort (``?sort=key`` / ``?sort=-key``), resolved against a per-entity
#: whitelist in the service; an unknown key falls back to the default order.
SortQuery = Query(default=None, max_length=64)


# ── Bulk delete / catalog import ────────────────────────────────────────
#
# Declared ahead of the ``/{id}`` routes so a literal ``bulk-delete`` or
# ``import`` segment is never read as an id. Each endpoint returns 200 even
# when every id is skipped — per-record reasons are in the body.


def _bulk_delete_route(path: str, resource: str, guard, summary: str):
    def endpoint(
        db: DbSession,
        company_id: CurrentCompany,
        current_user: CurrentUser,
        data: BulkDeleteRequest,
    ):
        return bulk_service.bulk_delete(
            db,
            resource,
            company_id=company_id,
            actor_id=current_user.user_id,
            ids=data.ids,
        )

    endpoint.__name__ = f"bulk_delete_{resource.replace('-', '_')}"
    router.add_api_route(
        path,
        endpoint,
        methods=["POST"],
        response_model=BulkDeleteResult,
        dependencies=[Depends(guard)],
        summary=summary,
    )


def _import_route(path: str, resource: str):
    def endpoint(db: DbSession, company_id: CurrentCompany, data: CatalogImportRequest):
        return bulk_service.import_catalog(
            db, resource, company_id=company_id, rows=data.rows, dry_run=data.dry_run
        )

    endpoint.__name__ = f"import_{resource.replace('-', '_')}"
    router.add_api_route(
        path,
        endpoint,
        methods=["POST"],
        response_model=CatalogImportResult,
        dependencies=[Depends(require_qadm_configure)],
        summary=f"Import {resource} (dry_run previews without writing)",
    )


_bulk_delete_route(
    "/audits/bulk-delete",
    "audits",
    require_qadm_delete_audit,
    "Bulk delete draft audits",
)
_bulk_delete_route(
    "/capas/bulk-delete", "capas", require_qadm_archive, "Bulk delete draft CAPAs"
)
_bulk_delete_route(
    "/deviations/bulk-delete",
    "deviations",
    require_qadm_archive,
    "Bulk delete draft deviations",
)
_bulk_delete_route(
    "/document-formats/bulk-delete",
    "document-formats",
    require_qadm_archive,
    "Bulk delete draft document formats",
)
for _resource in ("audit-types", "in-life-audit-types", "document-format-types"):
    _bulk_delete_route(
        f"/{_resource}/bulk-delete",
        _resource,
        require_qadm_configure,
        f"Bulk delete {_resource}",
    )
    _import_route(f"/{_resource}/import", _resource)


# ── Lookups ─────────────────────────────────────────────────────────────


@router.get(
    "/studies/lookup",
    response_model=list[StudyLookupItem],
    dependencies=[Depends(require_qadm_read)],
)
def search_studies(
    db: DbSession, company_id: CurrentCompany, q: str | None = SearchQuery
):
    return lookups_service.search_studies(db, company_id=company_id, q=q)


@router.get(
    "/rooms/lookup",
    response_model=list[RoomLookupItem],
    dependencies=[Depends(require_qadm_read)],
)
def search_rooms(
    db: DbSession, company_id: CurrentCompany, q: str | None = SearchQuery
):
    return lookups_service.search_rooms(db, company_id=company_id, q=q)


@router.get(
    "/rooms/{room_id}",
    response_model=RoomLookupItem,
    dependencies=[Depends(require_qadm_read)],
)
def get_room(db: DbSession, company_id: CurrentCompany, room_id: UUID):
    room = lookups_service.get_room(db, company_id=company_id, room_id=room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    return room


@router.get(
    "/document-formats/owners/lookup",
    response_model=list[ReportOwnerLookupItem],
    dependencies=[Depends(require_qadm_read)],
)
def search_report_owners(db: DbSession, company_id: CurrentCompany, role: str):
    """`role` is `dm`, `qa`, or `sd` — narrows the list to users who
    currently hold that role's review permission."""
    return lookups_service.search_report_owners(db, company_id=company_id, role=role)


# ── Audits ──────────────────────────────────────────────────────────────


@router.post(
    "/audits",
    response_model=AuditResponse,
    dependencies=[Depends(require_qadm_create_audit)],
)
def create_audit(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: AuditCreate,
):
    return audits_service.create_audit(
        db,
        company_id=company_id,
        actor_id=current_user.user_id,
        audit_type=data.audit_type,
        in_life_audit_type=data.in_life_audit_type,
        study_id=data.study_id,
        room_id=data.room_id,
        scope_description=data.scope_description,
        lead_auditor_id=data.lead_auditor_id,
        scheduled_date=data.scheduled_date,
        priority=data.priority,
    )


@router.patch(
    "/audits/{audit_id}",
    response_model=AuditResponse,
    dependencies=[Depends(require_qadm_update_audit)],
)
def update_audit(
    db: DbSession, company_id: CurrentCompany, audit_id: UUID, data: AuditUpdate
):
    """Audit Type/Study/Room are additionally Draft-only — enforced in the
    service, not here, same split as Document Format's scope fields."""
    return audits_service.update_audit(
        db, audit_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )


@router.get(
    "/audits",
    response_model=Page[AuditListItem],
    dependencies=[Depends(require_qadm_read)],
)
def list_audits(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = SearchQuery,
    state: AuditState | None = None,
    sort: str | None = SortQuery,
):
    query = audits_service.list_audits_query(
        db, company_id=company_id, q=q, state=state, sort=sort
    )
    return paginate(db, query)


@router.get(
    "/audits/{audit_id}",
    response_model=AuditResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_audit(db: DbSession, company_id: CurrentCompany, audit_id: UUID):
    return audits_service.get_audit(db, audit_id, company_id=company_id)


@router.post(
    "/audits/{audit_id}/transition",
    response_model=AuditResponse,
    dependencies=[Depends(require_qadm_read)],
)
def transition_audit(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    audit_id: UUID,
    data: AuditTransitionRequest,
):
    """Move an audit through its lifecycle.

    Guarded by ``read`` rather than a specific verb because the verb depends
    on the transition — the transition table names it, and the service
    enforces it per move.
    """
    return audits_service.transition_audit(
        db,
        audit_id,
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


@router.post(
    "/audits/{audit_id}/resume",
    response_model=AuditResponse,
    dependencies=[Depends(require_qadm_read)],
)
def resume_audit(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    audit_id: UUID,
):
    return audits_service.resume_audit(
        db,
        audit_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
    )


@router.get(
    "/audits/{audit_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_audit_signatures(db: DbSession, company_id: CurrentCompany, audit_id: UUID):
    return esignature_service.list_signatures(
        db,
        company_id=company_id,
        entity_type=audits_service.ENTITY_TYPE,
        entity_id=audit_id,
    )


# ── Audit Type / In-Life Audit Type config (configurable catalogs) ──────


@router.post(
    "/audit-types",
    response_model=AuditTypeResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def create_audit_type(db: DbSession, company_id: CurrentCompany, data: AuditTypeCreate):
    return audit_types_service.create_audit_type(
        db,
        company_id=company_id,
        code=data.code,
        name=data.name,
        sequence=data.sequence,
        description=data.description,
        is_in_life=data.is_in_life,
    )


@router.get(
    "/audit-types",
    response_model=list[AuditTypeResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_audit_types(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = SearchQuery,
):
    return audit_types_service.list_audit_types(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get(
    "/audit-types/{audit_type_id}",
    response_model=AuditTypeResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_audit_type(db: DbSession, company_id: CurrentCompany, audit_type_id: UUID):
    return audit_types_service.get_audit_type(db, audit_type_id, company_id=company_id)


@router.patch(
    "/audit-types/{audit_type_id}",
    response_model=AuditTypeResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def update_audit_type(
    db: DbSession,
    company_id: CurrentCompany,
    audit_type_id: UUID,
    data: AuditTypeUpdate,
):
    return audit_types_service.update_audit_type(
        db, audit_type_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )


@router.post(
    "/in-life-audit-types",
    response_model=InLifeAuditTypeResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def create_in_life_audit_type(
    db: DbSession, company_id: CurrentCompany, data: InLifeAuditTypeCreate
):
    return audit_types_service.create_in_life_audit_type(
        db,
        company_id=company_id,
        code=data.code,
        name=data.name,
        sequence=data.sequence,
        description=data.description,
    )


@router.get(
    "/in-life-audit-types",
    response_model=list[InLifeAuditTypeResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_in_life_audit_types(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = SearchQuery,
):
    return audit_types_service.list_in_life_audit_types(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get(
    "/in-life-audit-types/{in_life_audit_type_id}",
    response_model=InLifeAuditTypeResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_in_life_audit_type(
    db: DbSession, company_id: CurrentCompany, in_life_audit_type_id: UUID
):
    return audit_types_service.get_in_life_audit_type(
        db, in_life_audit_type_id, company_id=company_id
    )


@router.patch(
    "/in-life-audit-types/{in_life_audit_type_id}",
    response_model=InLifeAuditTypeResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def update_in_life_audit_type(
    db: DbSession,
    company_id: CurrentCompany,
    in_life_audit_type_id: UUID,
    data: InLifeAuditTypeUpdate,
):
    return audit_types_service.update_in_life_audit_type(
        db,
        in_life_audit_type_id,
        company_id=company_id,
        **data.model_dump(exclude_unset=True),
    )


# ── Findings ────────────────────────────────────────────────────────────


@router.post(
    "/audits/{audit_id}/findings",
    response_model=FindingResponse,
    dependencies=[Depends(require_qadm_manage_findings)],
)
def create_finding(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    audit_id: UUID,
    data: FindingCreate,
):
    return findings_service.create_finding(
        db,
        company_id=company_id,
        actor_id=current_user.user_id,
        audit_id=audit_id,
        title=data.title,
        description=data.description,
        severity=data.severity,
        classification=data.classification,
        assignee_id=data.assignee_id,
        due_date=data.due_date,
    )


@router.get(
    "/audits/{audit_id}/findings",
    response_model=list[FindingResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_findings(db: DbSession, company_id: CurrentCompany, audit_id: UUID):
    return findings_service.list_findings_for_audit(db, audit_id, company_id=company_id)


@router.get(
    "/findings/{finding_id}",
    response_model=FindingResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_finding(db: DbSession, company_id: CurrentCompany, finding_id: UUID):
    return findings_service.get_finding(db, finding_id, company_id=company_id)


@router.post(
    "/findings/{finding_id}/transition",
    response_model=FindingResponse,
    dependencies=[Depends(require_qadm_read)],
)
def transition_finding(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    finding_id: UUID,
    data: FindingTransitionRequest,
):
    return findings_service.transition_finding(
        db,
        finding_id,
        company_id=company_id,
        target=data.target,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
        pin=data.pin,
        disposition_outcome=data.disposition_outcome,
        disposition_reason=data.disposition_reason,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        signature_image_base64=data.signature_image,
    )


@router.get(
    "/findings/{finding_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_finding_signatures(
    db: DbSession, company_id: CurrentCompany, finding_id: UUID
):
    return esignature_service.list_signatures(
        db,
        company_id=company_id,
        entity_type=findings_service.ENTITY_TYPE,
        entity_id=finding_id,
    )


@router.post(
    "/findings/{finding_id}/convert-to-capa",
    response_model=CapaResponse,
    dependencies=[Depends(require_qadm_capa_manage)],
)
def convert_finding_to_capa(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    finding_id: UUID,
):
    """Atomically create a CAPA from this finding and link both directions.

    One server action rather than a client-filled form, so the traceability
    link can never be dropped by an abandoned form.
    """
    return capa_service.spawn_capa_from_finding(
        db, finding_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Deviation / NCR ──────────────────────────────────────────────────────


@router.post(
    "/deviations",
    response_model=DeviationResponse,
    dependencies=[Depends(require_qadm_deviation_report)],
)
def create_deviation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: DeviationCreate,
):
    return deviations_service.create_deviation(
        db,
        company_id=company_id,
        actor_id=current_user.user_id,
        record_type=data.record_type,
        description=data.description,
        study_id=data.study_id,
        room_id=data.room_id,
        reported_by_id=data.reported_by_id,
    )


@router.get(
    "/deviations",
    response_model=Page[DeviationListItem],
    dependencies=[Depends(require_qadm_read)],
)
def list_deviations(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = SearchQuery,
    record_type: DeviationRecordType | None = None,
    state: DeviationState | None = None,
    sort: str | None = SortQuery,
):
    query = deviations_service.list_deviations_query(
        db,
        company_id=company_id,
        q=q,
        record_type=record_type,
        state=state,
        sort=sort,
    )
    return paginate(db, query)


@router.get(
    "/deviations/{deviation_id}",
    response_model=DeviationResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_deviation(db: DbSession, company_id: CurrentCompany, deviation_id: UUID):
    return deviations_service.get_deviation(db, deviation_id, company_id=company_id)


@router.patch(
    "/deviations/{deviation_id}",
    response_model=DeviationResponse,
    dependencies=[Depends(require_qadm_read)],
)
def update_deviation(
    db: DbSession,
    company_id: CurrentCompany,
    deviation_id: UUID,
    data: DeviationUpdate,
):
    """Guarded by ``read`` — same reasoning as CAPA's PATCH: this only sets
    free-text/disposition fields, never moves ``state`` (that happens through
    ``/transition``, which does enforce a specific verb per move)."""
    return deviations_service.update_deviation(
        db, deviation_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )


@router.post(
    "/deviations/{deviation_id}/transition",
    response_model=DeviationResponse,
    dependencies=[Depends(require_qadm_read)],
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

    Guarded by ``read`` rather than a specific verb — same reasoning as every
    other QADM transition endpoint: the transition table names the verb each
    move needs, and the service enforces it per move.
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
    )


@router.get(
    "/deviations/{deviation_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_qadm_read)],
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


@router.post(
    "/deviations/{deviation_id}/convert-to-capa",
    response_model=CapaResponse,
    dependencies=[Depends(require_qadm_capa_manage)],
)
def convert_deviation_to_capa(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    deviation_id: UUID,
):
    """Atomically create a CAPA from this deviation/NCR and link both
    directions — mirrors ``convert_finding_to_capa`` exactly."""
    return capa_service.spawn_capa_from_deviation(
        db, deviation_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Document Format config (format types + task templates) ──────────────


@router.post(
    "/document-format-types",
    response_model=DocumentFormatTypeResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def create_document_format_type(
    db: DbSession, company_id: CurrentCompany, data: DocumentFormatTypeCreate
):
    return document_format_service.create_format_type(
        db,
        company_id=company_id,
        name=data.name,
        standard_time_frame_days=data.standard_time_frame_days,
    )


@router.get(
    "/document-format-types",
    response_model=list[DocumentFormatTypeResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_document_format_types(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = SearchQuery,
):
    return document_format_service.list_format_types(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get(
    "/document-format-types/{format_type_id}",
    response_model=DocumentFormatTypeResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_document_format_type(
    db: DbSession, company_id: CurrentCompany, format_type_id: UUID
):
    return document_format_service.get_format_type(
        db, format_type_id, company_id=company_id
    )


@router.patch(
    "/document-format-types/{format_type_id}",
    response_model=DocumentFormatTypeResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def update_document_format_type(
    db: DbSession,
    company_id: CurrentCompany,
    format_type_id: UUID,
    data: DocumentFormatTypeUpdate,
):
    return document_format_service.update_format_type(
        db,
        format_type_id,
        company_id=company_id,
        **data.model_dump(exclude_unset=True),
    )


@router.post(
    "/document-format-types/{format_type_id}/tasks",
    response_model=DocumentFormatTaskTemplateResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def create_document_format_task_template(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    format_type_id: UUID,
    data: DocumentFormatTaskTemplateCreate,
):
    return document_format_service.create_task_template(
        db,
        format_type_id,
        company_id=company_id,
        name=data.name,
        sequence=data.sequence,
        is_required=data.is_required,
        actor_id=current_user.user_id,
    )


@router.patch(
    "/document-format-task-templates/{template_id}",
    response_model=DocumentFormatTaskTemplateResponse,
    dependencies=[Depends(require_qadm_configure)],
)
def update_document_format_task_template(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    template_id: UUID,
    data: DocumentFormatTaskTemplateUpdate,
):
    return document_format_service.update_task_template(
        db,
        template_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        **data.model_dump(exclude_unset=True),
    )


# ── Document Format ──────────────────────────────────────────────────────


@router.post(
    "/document-formats",
    response_model=DocumentFormatResponse,
    dependencies=[Depends(require_qadm_report_dm_action)],
)
def create_document_format(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: DocumentFormatCreate,
):
    return document_format_service.create_document_format(
        db,
        company_id=company_id,
        actor_id=current_user.user_id,
        study_id=data.study_id,
        format_type_id=data.format_type_id,
        dm_owner_id=data.dm_owner_id,
        qa_owner_id=data.qa_owner_id,
        sd_owner_id=data.sd_owner_id,
        task_template_ids=data.task_template_ids,
    )


@router.get(
    "/document-formats",
    response_model=Page[DocumentFormatListItem],
    dependencies=[Depends(require_qadm_read)],
)
def list_document_formats(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = SearchQuery,
    state: DocumentFormatState | None = None,
    sort: str | None = SortQuery,
):
    query = document_format_service.list_document_formats_query(
        db, company_id=company_id, q=q, state=state, sort=sort
    )
    return paginate(db, query)


@router.get(
    "/document-formats/{production_id}",
    response_model=DocumentFormatResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_document_format(db: DbSession, company_id: CurrentCompany, production_id: UUID):
    return document_format_service.get_document_format(
        db, production_id, company_id=company_id
    )


@router.patch(
    "/document-formats/{production_id}",
    response_model=DocumentFormatResponse,
    dependencies=[Depends(require_qadm_read)],
)
def update_document_format(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
    data: DocumentFormatUpdate,
):
    """Guarded by ``read`` at the route level — ``file_location`` is plain
    free-text metadata anyone with read may edit, same reasoning as the
    deviation PATCH. Changing Study/Format Type/Owners needs a review verb
    and Draft state; the service enforces that distinction field-by-field."""
    return document_format_service.update_document_format(
        db,
        production_id,
        company_id=company_id,
        held_permissions=held_verbs(db, current_user.user_id),
        **data.model_dump(exclude_unset=True),
    )


@router.post(
    "/document-formats/{production_id}/transition",
    response_model=DocumentFormatResponse,
    dependencies=[Depends(require_qadm_read)],
)
def transition_document_format(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    production_id: UUID,
    data: DocumentFormatTransitionRequest,
):
    """Move a document format through its lifecycle.

    Guarded by ``read`` rather than a specific verb — same reasoning as the
    audit transition endpoint: the transition table names the verb each move
    needs, and the service enforces it per move.
    """
    return document_format_service.transition_document_format(
        db,
        production_id,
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


@router.post(
    "/document-formats/{production_id}/resume",
    response_model=DocumentFormatResponse,
    dependencies=[Depends(require_qadm_read)],
)
def resume_document_format(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
):
    return document_format_service.resume_document_format(
        db,
        production_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
    )


@router.get(
    "/document-formats/{production_id}/tasks",
    response_model=list[DocumentFormatTaskResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_document_format_tasks(
    db: DbSession, company_id: CurrentCompany, production_id: UUID
):
    return document_format_service.checklist_for_display(
        db, production_id, company_id=company_id
    )


@router.post(
    "/document-formats/{production_id}/tasks/{task_id}/transition",
    response_model=DocumentFormatTaskResponse,
    dependencies=[Depends(require_qadm_read)],
)
def transition_document_format_task(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
    task_id: UUID,
    data: FormatTaskTransitionRequest,
):
    return document_format_service.transition_format_task(
        db,
        production_id,
        task_id,
        company_id=company_id,
        target=data.target,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
    )


@router.patch(
    "/document-formats/{production_id}/tasks/{task_id}",
    response_model=DocumentFormatTaskResponse,
    dependencies=[Depends(require_qadm_read)],
)
def update_document_format_task(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
    task_id: UUID,
    data: DocumentFormatTaskUpdate,
):
    """Who a checklist task is assigned to — separate from
    ``/transition``, which only moves its state."""
    return document_format_service.update_format_task_assignee(
        db,
        production_id,
        task_id,
        company_id=company_id,
        held_permissions=held_verbs(db, current_user.user_id),
        assignee_id=data.assignee_id,
    )


@router.get(
    "/document-formats/{production_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_document_format_signatures(
    db: DbSession, company_id: CurrentCompany, production_id: UUID
):
    return esignature_service.list_signatures(
        db,
        company_id=company_id,
        entity_type=document_format_service.ENTITY_TYPE,
        entity_id=production_id,
    )


@router.post(
    "/document-formats/{production_id}/actions",
    response_model=DocumentFormatActionResponse,
    dependencies=[Depends(require_qadm_read)],
)
def create_document_format_action(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
    data: DocumentFormatActionCreate,
):
    """Guarded by ``read`` — the service enforces the real rule (holding any
    DM/QA/SD review verb), same pattern as the CAPA action endpoints."""
    return document_format_service.create_production_action(
        db,
        production_id,
        company_id=company_id,
        held_permissions=held_verbs(db, current_user.user_id),
        title=data.title,
        description=data.description,
        assignee_id=data.assignee_id,
        due_date=data.due_date,
    )


@router.get(
    "/document-formats/{production_id}/actions",
    response_model=list[DocumentFormatActionResponse],
    dependencies=[Depends(require_qadm_read)],
)
def list_document_format_actions(
    db: DbSession, company_id: CurrentCompany, production_id: UUID
):
    return document_format_service.list_production_actions(
        db, production_id, company_id=company_id
    )


@router.patch(
    "/document-formats/{production_id}/actions/{action_id}",
    response_model=DocumentFormatActionResponse,
    dependencies=[Depends(require_qadm_read)],
)
def update_document_format_action(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
    action_id: UUID,
    data: DocumentFormatActionUpdate,
):
    """Row-scoped: a bare assignee may only update their own row — see
    ``services/document_format.py::update_production_action``."""
    return document_format_service.update_production_action(
        db,
        production_id,
        action_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        **data.model_dump(exclude_unset=True),
    )


# ── CAPA ────────────────────────────────────────────────────────────────────


@router.post(
    "/capas",
    response_model=CapaResponse,
    dependencies=[Depends(require_qadm_capa_manage)],
)
def create_capa(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: CapaCreate,
):
    """Direct creation for sources with no row of their own (management
    review, customer complaint, trend analysis). A finding routes in through
    ``POST /findings/{id}/convert-to-capa`` instead."""
    return capa_service.create_capa(
        db,
        company_id=company_id,
        actor_id=current_user.user_id,
        source_type=data.source_type,
        problem_description=data.problem_description,
        owner_id=data.owner_id,
        due_date=data.due_date,
    )


@router.get(
    "/capas",
    response_model=Page[CapaListItem],
    dependencies=[Depends(require_qadm_read)],
)
def list_capas(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = SearchQuery,
    state: CapaState | None = None,
    sort: str | None = SortQuery,
):
    query = capa_service.list_capas_query(
        db, company_id=company_id, q=q, state=state, sort=sort
    )
    return paginate(db, query)


@router.get(
    "/capas/{capa_id}",
    response_model=CapaResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_capa(db: DbSession, company_id: CurrentCompany, capa_id: UUID):
    return capa_service.get_capa(db, capa_id, company_id=company_id)


@router.patch(
    "/capas/{capa_id}",
    response_model=CapaResponse,
    dependencies=[Depends(require_qadm_capa_manage)],
)
def update_capa(
    db: DbSession,
    company_id: CurrentCompany,
    capa_id: UUID,
    data: CapaUpdate,
):
    return capa_service.update_capa(
        db, capa_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )


@router.post(
    "/capas/{capa_id}/transition",
    response_model=CapaResponse,
    dependencies=[Depends(require_qadm_read)],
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

    Guarded by ``read`` rather than a specific verb — same reasoning as the
    audit/document-format transition endpoints: the transition table names
    the verb each move needs, and the service enforces it per move.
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
    )


@router.get(
    "/capas/{capa_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_qadm_read)],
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
    dependencies=[Depends(require_qadm_capa_manage)],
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
    dependencies=[Depends(require_qadm_read)],
)
def list_capa_actions(db: DbSession, company_id: CurrentCompany, capa_id: UUID):
    return capa_service.list_capa_actions(db, capa_id, company_id=company_id)


@router.patch(
    "/capas/{capa_id}/actions/{action_id}",
    response_model=CapaActionResponse,
    dependencies=[Depends(require_qadm_read)],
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
    the service also accepts a `capa_manage` holder acting on any row — the
    same "service enforces the real rule" pattern as the transition endpoints.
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


# ── Transition guards (which moves are open, and why not) ───────────────
#
# Asked before a button opens any reason or signature dialog — see
# services/guards.py. Advisory only: /transition re-checks everything.


@router.get(
    "/audits/{audit_id}/transitions",
    response_model=list[TransitionOption],
    dependencies=[Depends(require_qadm_read)],
)
def audit_transition_options(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, audit_id: UUID
):
    return guards_service.audit_options(
        db,
        audit_id,
        company_id=company_id,
        held=held_verbs(db, current_user.user_id),
    )


@router.get(
    "/findings/{finding_id}/transitions",
    response_model=list[TransitionOption],
    dependencies=[Depends(require_qadm_read)],
)
def finding_transition_options(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    finding_id: UUID,
    disposition_outcome: FindingDispositionOutcome | None = None,
):
    return guards_service.finding_options(
        db,
        finding_id,
        company_id=company_id,
        held=held_verbs(db, current_user.user_id),
        disposition_outcome=disposition_outcome,
    )


@router.get(
    "/capas/{capa_id}/transitions",
    response_model=list[TransitionOption],
    dependencies=[Depends(require_qadm_read)],
)
def capa_transition_options(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, capa_id: UUID
):
    return guards_service.capa_options(
        db, capa_id, company_id=company_id, held=held_verbs(db, current_user.user_id)
    )


@router.get(
    "/deviations/{deviation_id}/transitions",
    response_model=list[TransitionOption],
    dependencies=[Depends(require_qadm_read)],
)
def deviation_transition_options(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    deviation_id: UUID,
):
    return guards_service.deviation_options(
        db,
        deviation_id,
        company_id=company_id,
        held=held_verbs(db, current_user.user_id),
    )


@router.get(
    "/document-formats/{production_id}/transitions",
    response_model=list[TransitionOption],
    dependencies=[Depends(require_qadm_read)],
)
def document_format_transition_options(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    production_id: UUID,
):
    return guards_service.document_format_options(
        db,
        production_id,
        company_id=company_id,
        held=held_verbs(db, current_user.user_id),
    )


# ── Quality Dashboard ────────────────────────────────────────────────────


@router.get(
    "/dashboard",
    response_model=QadmDashboardResponse,
    dependencies=[Depends(require_qadm_read)],
)
def get_dashboard(db: DbSession, company_id: CurrentCompany):
    return dashboard_service.get_dashboard(db, company_id=company_id)


# ── PDF Reports ──────────────────────────────────────────────────────────
#
# Route paths end in a bare "/pdf" segment, never a ".pdf" extension — see
# core/report_engine.py::pdf_response's docstring for why (a download
# manager's browser hook hijacks any URL ending in a real .pdf extension).


@router.get("/audits/{audit_id}/pdf", dependencies=[Depends(require_qadm_read)])
async def get_audit_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    audit_id: UUID,
    inline: bool = Query(default=True),
):
    audit = audits_service.get_audit(db, audit_id, company_id=company_id)
    ctx = await asyncio.to_thread(
        report_contexts.audit_report_pdf_ctx,
        db,
        company_id=company_id,
        audit_id=audit_id,
    )
    pdf = await asyncio.to_thread(render_pdf, "qadm/audit_report.html", ctx)
    return pdf_response(pdf, f"{audit.audit_number}.pdf", inline=inline)


@router.get("/capas/{capa_id}/pdf", dependencies=[Depends(require_qadm_read)])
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
    pdf = await asyncio.to_thread(render_pdf, "qadm/capa_report.html", ctx)
    return pdf_response(pdf, f"{capa.capa_number}.pdf", inline=inline)


@router.get("/deviations/{deviation_id}/pdf", dependencies=[Depends(require_qadm_read)])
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
    pdf = await asyncio.to_thread(render_pdf, "qadm/deviation_report.html", ctx)
    return pdf_response(pdf, f"{deviation.deviation_number}.pdf", inline=inline)


@router.get(
    "/document-formats/{production_id}/pdf", dependencies=[Depends(require_qadm_read)]
)
async def get_document_format_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    production_id: UUID,
    inline: bool = Query(default=True),
):
    production = document_format_service.get_document_format(
        db, production_id, company_id=company_id
    )
    ctx = await asyncio.to_thread(
        report_contexts.document_format_checklist_pdf_ctx,
        db,
        company_id=company_id,
        production_id=production_id,
    )
    pdf = await asyncio.to_thread(
        render_pdf, "qadm/document_format_checklist.html", ctx
    )
    return pdf_response(pdf, f"{production.production_number}.pdf", inline=inline)
