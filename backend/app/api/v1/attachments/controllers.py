"""Generic attachments HTTP API.

Every endpoint inherits the target record's RBAC, exactly like Chatter's own
controllers: ``res_model`` resolves to its registered ``app_name`` (404 if
unknown) and ``require_permission(app_name, [...])`` runs imperatively (the
app_name is dynamic, so it cannot be a static ``Depends``). Listing and
downloading need one of the target's own ``read_actions``; uploading needs
``create`` and deleting needs ``delete`` on that same app — this platform's
real verb set, rather than Odoo's own two-mode (read/write) ``check()``,
which this module's design otherwise follows (see the package docstring).
"""

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from fastapi_pagination import Page, paginate
from starlette import status

from api.v1.auth.dependencies import require_admin, require_permission
from api.v1.chatter.registry import ChatterModelMeta
from api.v1.chatter.services import resolve_meta
from core.dependencies import CurrentCompany, CurrentUser, DbSession

from . import services
from .registry import moved_message
from .schemas import (
    AttachmentDetailResponse,
    AttachmentResponse,
    BulkDeleteAttachmentsRequest,
)

router = APIRouter()


async def _authorize(
    *,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    res_model: str,
    res_id: UUID | None,
    action: str | None = None,
) -> ChatterModelMeta:
    """Resolve res_model → app_name (404 if unknown), then enforce that app's
    RBAC and — for row-scoped models — that this particular record is
    visible. ``action=None`` means "a read", checked against ANY of the
    target's own ``read_actions`` (see the module docstring); a specific
    ``action`` (``"create"``/``"delete"``) is checked as itself."""
    meta = resolve_meta(res_model)
    actions = (action,) if action is not None else meta.read_actions

    allowed = False
    denied: HTTPException | None = None
    for app_name in (meta.app_name, *meta.also_apps):
        for action in actions:
            checker = require_permission(app_name, [action])
            try:
                await checker(request=request, current_user=current_user, db=db)
                allowed = True
                break
            except HTTPException as exc:
                denied = denied or exc
        if allowed:
            break
    if not allowed and denied is not None:
        raise denied

    # 404 rather than 403: a record you may not see should not be
    # distinguishable from one that does not exist.
    if (
        res_id is not None
        and meta.visible_to is not None
        and not meta.visible_to(db, res_id, current_user.user_id)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")

    return meta


@router.get("", response_model=list[AttachmentResponse])
async def list_attachments_endpoint(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    res_model: str = Query(..., max_length=64),
    res_id: UUID = Query(...),
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return services.list_attachments(
        db, res_model=res_model, res_id=res_id, company_id=company_id
    )


@router.get("/admin", response_model=Page[AttachmentResponse])
def list_all_attachments_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=255),
    sort: str | None = Query(
        None,
        description="file_name, res_model, res_name, size_bytes, created_at; "
        "'-' prefix for descending.",
    ),
    _admin=Depends(require_admin),
):
    """Every attachment in the company, across every record — Settings →
    Technical's admin view. Platform-admin only: unlike every other endpoint
    here, this does not delegate to a record's own RBAC (there is no single
    app to delegate to when the list spans all of them)."""
    return paginate(
        services.list_all_attachments(db, company_id=company_id, q=q, sort=sort)
    )


@router.get("/admin/{attachment_id}", response_model=AttachmentDetailResponse)
def get_attachment_detail_endpoint(
    attachment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _admin=Depends(require_admin),
):
    """The admin form view: every column on the row."""
    return services.get_attachment_detail(db, attachment_id, company_id)


@router.post("/admin/bulk-delete", status_code=status.HTTP_204_NO_CONTENT)
def bulk_delete_attachments_endpoint(
    data: BulkDeleteAttachmentsRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _admin=Depends(require_admin),
):
    services.bulk_delete_attachments(
        db, ids=data.ids, company_id=company_id, user_id=current_user.user_id
    )


@router.post("", response_model=AttachmentResponse, status_code=status.HTTP_201_CREATED)
async def create_attachment_endpoint(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    res_model: str = Form(..., max_length=64),
    res_id: UUID = Form(...),
    file: UploadFile = File(...),
):
    # Before the permission check: on a record type whose files moved, the
    # answer is "put it there", whoever asks — not "you may not".
    moved = moved_message(res_model)
    if moved:
        raise HTTPException(status.HTTP_409_CONFLICT, moved)
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
        action="create",
    )
    return services.create_attachment(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        uploaded_by_id=current_user.user_id,
        file=file,
    )


@router.get("/{attachment_id}/download")
async def download_attachment_endpoint(
    attachment_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    row = services.get_attachment_or_404(db, attachment_id, company_id)
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=row.res_model,
        res_id=row.res_id,
    )
    row, stream = services.open_attachment(row=row)
    return StreamingResponse(
        stream,
        media_type=row.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": services.content_disposition(row.file_name),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment_endpoint(
    attachment_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    row = services.get_attachment_or_404(db, attachment_id, company_id)
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=row.res_model,
        res_id=row.res_id,
        action="delete",
    )
    services.delete_attachment(
        db, row=row, company_id=company_id, user_id=current_user.user_id
    )
