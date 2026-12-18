"""Admissions API, mounted at /api/v1/admissions.

Two halves, as in the website. ``/public`` is the form on a school's site:
no sign-in, the school found from the request's hostname, rate limited per
network address. Everything else is the office's, behind the ``admissions``
permissions.

Static paths (``/applications/counts``, ``/applications/bulk-delete``) are
declared before the ``/{id}`` routes they share a prefix with.
"""

import datetime as dt
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette import status
from starlette.datastructures import UploadFile as StarletteUpload

from api.v1.attachments.services import content_disposition
from api.v1.auth.dependencies import (
    CurrentUser,
    check_permission_now,
    require_permission,
)
from api.v1.online_payments.schemas import StartOut
from api.v1.website.services.public import site_for_host
from api.v1.website.sources import register_block_source
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.utils import get_client_ip

from . import online as fee_services
from .models import (
    DOC_KEY_LEN,
    DOC_LABEL_LEN,
    ApplicationSource,
    ApplicationStatus,
    FeeState,
)
from .schemas import (
    ApplicationCreate,
    ApplicationListItem,
    ApplicationOut,
    ApplicationUpdate,
    BulkIds,
    BulkResult,
    BulkStatus,
    ClassOption,
    Enrol,
    EnrolResult,
    Options,
    PublicApplication,
    PublicApplyResult,
    PublicInfo,
    PublicPayIn,
    PublicStatus,
    Ref,
    SettingsIn,
    SettingsOut,
    StatusChange,
    StatusCount,
    WaiveFeeIn,
)
from .services import applications as services
from .services import enrol as enrol_services
from .services import public as public_services

APP = "admissions"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_update = Depends(require_permission(APP, ["update"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_enrol = Depends(require_permission(APP, ["enrol"]))
can_configure = Depends(require_permission(APP, ["configure"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT
#: A whole application with its files, plus room for the form's own text.
MAX_APPLY_BYTES = services.MAX_DOCUMENTS * services.MAX_DOCUMENT_BYTES + 1024 * 1024


def _has(db, current_user, request: Request):
    """``has(verb)`` for a route whose steps need different verbs."""

    def has(verb: str) -> bool:
        try:
            check_permission_now(db, current_user, request, APP, [verb])
        except HTTPException:
            return False
        return True

    return has


# ══ The public form ═══════════════════════════════════════════════════════════


# A rate-limited route takes ``response``: the limiter writes its headers
# there, and without it a route that returns plain data fails once the
# limiter is on (it is off in tests; tests/core/test_public_rate_limits.py
# runs these with it on).


def _host(request: Request) -> str | None:
    return request.headers.get("x-site-host") or request.headers.get("host")


@router.get("/public/info", response_model=PublicInfo)
@limiter.limit("60/minute")
def public_info(request: Request, response: Response, db: DbSession):
    site = site_for_host(db, _host(request))
    return public_services.info(db, site)


@router.post("/public/apply", response_model=PublicApplyResult)
@limiter.limit("5/minute;20/day")
async def public_apply(request: Request, response: Response, db: DbSession):
    """A multipart form: ``payload`` is the application as JSON, and each
    document is a file field named ``doc_<key>``."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_APPLY_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "The application is too large. Send smaller files.",
        )
    form = await request.form()
    payload = form.get("payload")
    if not isinstance(payload, str):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "The application is missing."
        )
    try:
        data = PublicApplication.model_validate_json(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    files: dict[str, UploadFile] = {}
    for name, value in form.multi_items():
        if not isinstance(value, StarletteUpload) or not name.startswith("doc_"):
            continue
        key = name[4:]
        if key in files:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "message": "Send one file for each document.",
                    "fields": {name: "Send one file for this document."},
                },
            )
        files[key] = value
    host, ip = _host(request), get_client_ip(request)

    def work() -> PublicApplyResult:
        site = site_for_host(db, host)
        return public_services.apply(db, site, data, files, ip_address=ip)

    return await run_in_threadpool(work)


@router.get("/public/status", response_model=PublicStatus)
@limiter.limit("30/minute")
def public_status(
    request: Request,
    response: Response,
    db: DbSession,
    ref: str = Query(max_length=64),
    token: str = Query(max_length=128),
    payment: str | None = Query(None, max_length=40),
):
    """``payment``: the online payment the family is coming back from; it is
    checked with the gateway."""
    site = site_for_host(db, _host(request))
    return public_services.status(db, site, ref, token, payment)


@router.post("/public/pay", response_model=StartOut)
@limiter.limit("10/minute;50/day")
def public_pay(request: Request, response: Response, db: DbSession, data: PublicPayIn):
    """Start paying the application fee: answers the gateway's page."""
    site = site_for_host(db, _host(request))
    return fee_services.start_public(db, site, data)


# ══ The office ════════════════════════════════════════════════════════════════

# ── Settings and pick-lists ───────────────────────────────────────────────────


@router.get("/settings", response_model=SettingsOut, dependencies=[can_read])
def get_settings(db: DbSession, company_id: CurrentCompany):
    return services.settings_out(db, company_id)


@router.put("/settings", response_model=SettingsOut, dependencies=[can_configure])
def save_settings(db: DbSession, company_id: CurrentCompany, data: SettingsIn):
    return services.save_settings(db, data, company_id=company_id)


@router.post("/settings/fee-account", response_model=Ref, dependencies=[can_configure])
def setup_fee_account(db: DbSession, company_id: CurrentCompany):
    """The application fees income account (4180), added if the chart has
    none; the form fills it in and saves it with the rest."""
    return services.setup_fee_account(db, company_id=company_id)


@router.get("/options", response_model=Options, dependencies=[can_read])
def get_options(db: DbSession, company_id: CurrentCompany):
    return services.options(db, company_id)


@router.get("/classes", response_model=list[ClassOption], dependencies=[can_read])
def list_classes(
    db: DbSession,
    company_id: CurrentCompany,
    academic_year_id: UUID | None = Query(None),
):
    return services.class_options(db, company_id, academic_year_id=academic_year_id)


# ── Applications ──────────────────────────────────────────────────────────────


@router.get(
    "/applications", response_model=Page[ApplicationListItem], dependencies=[can_read]
)
def list_applications(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    status: ApplicationStatus | None = Query(None),
    grade_level_id: UUID | None = Query(None),
    source: ApplicationSource | None = Query(None),
    fee_state: FeeState | None = Query(None),
    sort: str | None = Query(None),
):
    query = services.applications_query(
        db,
        company_id=company_id,
        q=q,
        status=status,
        grade_level_id=grade_level_id,
        source=source,
        fee_state=fee_state,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: services.decorate(db, list(rows))
    )


@router.get(
    "/applications/counts", response_model=list[StatusCount], dependencies=[can_read]
)
def application_counts(db: DbSession, company_id: CurrentCompany):
    return services.status_counts(db, company_id)


@router.post(
    "/applications",
    response_model=ApplicationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_application(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ApplicationCreate,
):
    return services.create_application(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/applications/bulk-delete", response_model=BulkResult, dependencies=[can_delete]
)
def bulk_delete_applications(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return services.bulk_delete(db, data.ids, company_id=company_id)


@router.post(
    "/applications/bulk-status", response_model=BulkResult, dependencies=[can_update]
)
def bulk_status(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: BulkStatus,
):
    return services.bulk_status(
        db,
        data.ids,
        data.status,
        data.note,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        has=_has(db, current_user, request),
    )


@router.post(
    "/applications/{application_id}/waive-fee",
    response_model=ApplicationOut,
    dependencies=[Depends(require_permission(APP, ["decide"]))],
)
def waive_fee(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    application_id: UUID,
    data: WaiveFeeIn,
):
    row = services.get_application(db, application_id, company_id)
    fee_services.waive_fee(db, row, data, actor_id=current_user.get_uuid())
    db.refresh(row)
    return services.application_out(db, row)


@router.get(
    "/applications/{application_id}",
    response_model=ApplicationOut,
    dependencies=[can_read],
)
def get_application(db: DbSession, company_id: CurrentCompany, application_id: UUID):
    return services.application_out(
        db, services.get_application(db, application_id, company_id)
    )


@router.patch(
    "/applications/{application_id}",
    response_model=ApplicationOut,
    dependencies=[can_update],
)
def update_application(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    application_id: UUID,
    data: ApplicationUpdate,
):
    return services.update_application(
        db,
        application_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.post(
    "/applications/{application_id}/status",
    response_model=ApplicationOut,
    dependencies=[can_update],
)
def change_status(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    application_id: UUID,
    data: StatusChange,
):
    """Each step names the verb it needs (``TRANSITIONS``): a decision needs
    ``decide``, the rest ``update``."""
    return services.change_status(
        db,
        application_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        has=_has(db, current_user, request),
    )


@router.post(
    "/applications/{application_id}/enrol",
    response_model=EnrolResult,
    dependencies=[can_enrol],
)
def enrol_application(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    application_id: UUID,
    data: Enrol,
):
    return enrol_services.enrol(
        db,
        application_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.delete(
    "/applications/{application_id}",
    status_code=NO_CONTENT,
    dependencies=[can_delete],
)
def delete_application(db: DbSession, company_id: CurrentCompany, application_id: UUID):
    services.delete_application(db, application_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Documents ─────────────────────────────────────────────────────────────────


@router.post(
    "/applications/{application_id}/documents",
    response_model=ApplicationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_update],
)
def add_document(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    application_id: UUID,
    file: UploadFile = File(...),
    doc_key: str | None = Form(None, max_length=DOC_KEY_LEN),
    label: str | None = Form(None, max_length=DOC_LABEL_LEN),
):
    return services.add_document(
        db,
        application_id,
        file,
        doc_key=doc_key,
        label=label,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.get(
    "/applications/{application_id}/documents/{document_id}/download",
    dependencies=[can_read],
)
def download_document(
    db: DbSession, company_id: CurrentCompany, application_id: UUID, document_id: UUID
):
    doc = services.get_document(db, application_id, document_id, company_id)
    return StreamingResponse(
        services.open_document(doc),
        media_type=doc.mime_type,
        headers={
            "Content-Disposition": content_disposition(doc.file_name),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/applications/{application_id}/documents/{document_id}",
    response_model=ApplicationOut,
    dependencies=[can_update],
)
def delete_document(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    application_id: UUID,
    document_id: UUID,
):
    return services.delete_document(
        db,
        application_id,
        document_id,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


# ══ The "Apply now" panel on the school's site ════════════════════════════════


def _apply_panel(db: Session, company_id: UUID) -> dict:
    settings = services.find_settings(db, company_id)
    is_open, _, _ = services.accepting(db, company_id)

    def iso(day: dt.date | None) -> str | None:
        return day.isoformat() if day else None

    return {
        "open": is_open,
        "intake": settings.intake_label if settings else None,
        "opens_on": iso(settings.opens_on) if settings else None,
        "closes_on": iso(settings.closes_on) if settings else None,
        "instructions": settings.instructions if settings and is_open else None,
        "apply_path": "/apply",
    }


register_block_source(
    "admissions.apply",
    label="Apply now",
    description="Whether applications are open, with a button to the form.",
    # Admissions is part of the School app: there is no card of its own.
    app="school",
    fetch=_apply_panel,
)
