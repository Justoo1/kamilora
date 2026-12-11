"""Document Library HTTP API, mounted at ``/document_library``.

Every endpoint needs ``document_library: read``; what the caller may do from
there is decided per folder (``services/access.py``) or, for a record's
links, by the record's own permissions (``services/links.py``).
"""

from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import require_permission
from core.dependencies import CurrentCompany, CurrentUser, DbSession
from core.utils import get_client_ip
from core.validators import clean_text, field_error, normalize_name

from .schemas import (
    LONG_TEXT,
    AccessLogEntry,
    BulkMoveRequest,
    BulkTagRequest,
    BulkTrashRequest,
    DocumentDetail,
    DocumentListItem,
    DocumentMove,
    DocumentUpdate,
    FolderAccessResponse,
    FolderAccessUpdate,
    FolderCreate,
    FolderDetail,
    FolderNode,
    FolderUpdate,
    GroupOption,
    LinkCreate,
    LinkResponse,
    RecordDocuments,
    RetentionSettingsResponse,
    RetentionSettingsUpdate,
    TagCategoryCreate,
    TagCategoryResponse,
    TagCategoryUpdate,
    TagCreate,
    TagResponse,
    TagUpdate,
    TrashRequest,
)
from .services import documents, folders, links, retention, tags
from .services.access import APP, Viewer, load_viewer
from .services.files import ALLOWED_LABEL, MAX_FILE_BYTES

router = APIRouter()


def get_viewer(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _allowed=Depends(require_permission(APP, ["read"])),
) -> Viewer:
    return load_viewer(db, user_id=current_user.user_id, company_id=company_id)


ViewerDep = Annotated[Viewer, Depends(get_viewer)]


def _disposition(kind: str, name: str) -> str:
    fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name
    )
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


def _form_name(value: str | None, *, label: str, max_length: int) -> str | None:
    cleaned = normalize_name(value)
    if cleaned is not None and len(cleaned) > max_length:
        raise field_error(label, f"Name must be {max_length} characters or fewer.")
    return cleaned


# ── Folders ──────────────────────────────────────────────────────────────────


@router.get("/folders/tree", response_model=list[FolderNode])
def folder_tree_endpoint(db: DbSession, viewer: ViewerDep):
    return folders.tree(db, viewer)


@router.post(
    "/folders", response_model=FolderDetail, status_code=status.HTTP_201_CREATED
)
def create_folder_endpoint(data: FolderCreate, db: DbSession, viewer: ViewerDep):
    return folders.create_folder(db, viewer, data)


@router.get("/folders/{folder_id}", response_model=FolderDetail)
def folder_detail_endpoint(folder_id: UUID, db: DbSession, viewer: ViewerDep):
    return folders.folder_detail(db, viewer, folder_id)


@router.patch("/folders/{folder_id}", response_model=FolderDetail)
def update_folder_endpoint(
    folder_id: UUID, data: FolderUpdate, db: DbSession, viewer: ViewerDep
):
    return folders.update_folder(
        db, viewer, folder_id, data.model_dump(exclude_unset=True)
    )


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_folder_endpoint(folder_id: UUID, db: DbSession, viewer: ViewerDep):
    folders.delete_folder(db, viewer, folder_id)


@router.get("/folders/{folder_id}/access", response_model=FolderAccessResponse)
def folder_access_endpoint(folder_id: UUID, db: DbSession, viewer: ViewerDep):
    return folders.get_access(db, viewer, folder_id)


@router.put("/folders/{folder_id}/access", response_model=FolderAccessResponse)
def set_folder_access_endpoint(
    folder_id: UUID, data: FolderAccessUpdate, db: DbSession, viewer: ViewerDep
):
    return folders.set_access(db, viewer, folder_id, data)


@router.get("/groups/options", response_model=list[GroupOption])
def group_options_endpoint(
    db: DbSession,
    viewer: ViewerDep,
    q: str | None = Query(None, max_length=255),
):
    return folders.group_options(db, viewer, q)


# ── Tags ─────────────────────────────────────────────────────────────────────


@router.get("/tag-categories", response_model=list[TagCategoryResponse])
def list_tag_categories_endpoint(db: DbSession, viewer: ViewerDep):
    return tags.list_categories(db, viewer)


@router.post(
    "/tag-categories",
    response_model=TagCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_tag_category_endpoint(
    data: TagCategoryCreate, db: DbSession, viewer: ViewerDep
):
    return tags.create_category(db, viewer, data)


@router.patch("/tag-categories/{category_id}", response_model=TagCategoryResponse)
def update_tag_category_endpoint(
    category_id: UUID, data: TagCategoryUpdate, db: DbSession, viewer: ViewerDep
):
    return tags.update_category(
        db, viewer, category_id, data.model_dump(exclude_unset=True)
    )


@router.delete("/tag-categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag_category_endpoint(category_id: UUID, db: DbSession, viewer: ViewerDep):
    tags.delete_category(db, viewer, category_id)


@router.post("/tags", response_model=TagResponse, status_code=status.HTTP_201_CREATED)
def create_tag_endpoint(data: TagCreate, db: DbSession, viewer: ViewerDep):
    return tags.create_tag(db, viewer, data)


@router.patch("/tags/{tag_id}", response_model=TagResponse)
def update_tag_endpoint(
    tag_id: UUID, data: TagUpdate, db: DbSession, viewer: ViewerDep
):
    return tags.update_tag(db, viewer, tag_id, data.model_dump(exclude_unset=True))


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag_endpoint(tag_id: UUID, db: DbSession, viewer: ViewerDep):
    tags.delete_tag(db, viewer, tag_id)


# ── Documents ────────────────────────────────────────────────────────────────


@router.get("/documents", response_model=Page[DocumentListItem])
def list_documents_endpoint(
    db: DbSession,
    viewer: ViewerDep,
    folder_id: UUID | None = Query(None),
    recursive: bool = Query(False),
    q: str | None = Query(None, max_length=255),
    tag_id: UUID | None = Query(None),
    state: Literal["active", "trashed"] = Query("active"),
    sort: str | None = Query(
        None,
        description="name, file_name, size_bytes, updated_at, created_at, "
        "trashed_at; '-' prefix for descending.",
    ),
):
    query = documents.list_query(
        db,
        viewer,
        folder_id=folder_id,
        recursive=recursive,
        q=q,
        tag_id=tag_id,
        state=state,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: documents.list_items(db, rows)
    )


@router.post(
    "/documents", response_model=DocumentDetail, status_code=status.HTTP_201_CREATED
)
def create_document_endpoint(
    db: DbSession,
    viewer: ViewerDep,
    folder_id: UUID = Form(...),
    file: UploadFile = File(...),
    name: str | None = Form(None),
    description: str | None = Form(None),
    tag_ids: list[UUID] = Form([]),
):
    return documents.create_document(
        db,
        viewer,
        folder_id=folder_id,
        file=file,
        name=_form_name(name, label="name", max_length=255),
        description=clean_text(description),
        tag_ids=tag_ids,
    )


@router.post("/documents/bulk-move")
def bulk_move_endpoint(data: BulkMoveRequest, db: DbSession, viewer: ViewerDep):
    return {"count": documents.bulk_move(db, viewer, data.ids, data.folder_id)}


@router.post("/documents/bulk-trash")
def bulk_trash_endpoint(data: BulkTrashRequest, db: DbSession, viewer: ViewerDep):
    return {"count": documents.bulk_trash(db, viewer, data.ids, data.reason)}


@router.post("/documents/bulk-tag")
def bulk_tag_endpoint(data: BulkTagRequest, db: DbSession, viewer: ViewerDep):
    return {
        "count": documents.bulk_tag(
            db, viewer, data.ids, data.add_tag_ids, data.remove_tag_ids
        )
    }


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def document_detail_endpoint(document_id: UUID, db: DbSession, viewer: ViewerDep):
    return documents.document_detail(db, viewer, document_id)


@router.patch("/documents/{document_id}", response_model=DocumentDetail)
def update_document_endpoint(
    document_id: UUID, data: DocumentUpdate, db: DbSession, viewer: ViewerDep
):
    return documents.update_document(
        db, viewer, document_id, data.model_dump(exclude_unset=True)
    )


@router.post("/documents/{document_id}/move", response_model=DocumentDetail)
def move_document_endpoint(
    document_id: UUID, data: DocumentMove, db: DbSession, viewer: ViewerDep
):
    return documents.move_document(db, viewer, document_id, data.folder_id)


@router.post(
    "/documents/{document_id}/versions",
    response_model=DocumentDetail,
    status_code=status.HTTP_201_CREATED,
)
def add_version_endpoint(
    document_id: UUID,
    db: DbSession,
    viewer: ViewerDep,
    file: UploadFile = File(...),
    change_note: str | None = Form(None),
):
    note = clean_text(change_note)
    if note is not None and len(note) > LONG_TEXT:
        raise field_error(
            "change_note", f"Change note must be {LONG_TEXT} characters or fewer."
        )
    return documents.add_version(db, viewer, document_id, file=file, change_note=note)


def _open(
    request: Request,
    db: DbSession,
    viewer: Viewer,
    document_id: UUID,
    version_id: UUID,
    action: str,
    via_res_model: str | None,
    via_res_id: UUID | None,
) -> Response:
    version, data, media_type = documents.open_version(
        db,
        viewer,
        document_id,
        version_id,
        action=action,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
        via_res_model=via_res_model,
        via_res_id=via_res_id,
    )
    # A Word/Excel preview is a PDF made from the file: name it as one.
    shown_name = version.file_name
    if media_type != version.mime_type:
        shown_name = f"{shown_name.rsplit('.', 1)[0]}.pdf"
    headers = {
        "Content-Disposition": _disposition(
            "inline" if action == "preview" else "attachment", shown_name
        ),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    if action == "preview":
        # Shown in the browser: nothing in it may run script or reach out.
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return Response(content=data, media_type=media_type, headers=headers)


@router.get("/documents/{document_id}/versions/{version_id}/download")
def download_version_endpoint(
    document_id: UUID,
    version_id: UUID,
    request: Request,
    db: DbSession,
    viewer: ViewerDep,
    via_res_model: str | None = Query(None, max_length=64),
    via_res_id: UUID | None = Query(None),
):
    return _open(
        request,
        db,
        viewer,
        document_id,
        version_id,
        "download",
        via_res_model,
        via_res_id,
    )


@router.get("/documents/{document_id}/versions/{version_id}/preview")
def preview_version_endpoint(
    document_id: UUID,
    version_id: UUID,
    request: Request,
    db: DbSession,
    viewer: ViewerDep,
    via_res_model: str | None = Query(None, max_length=64),
    via_res_id: UUID | None = Query(None),
):
    return _open(
        request,
        db,
        viewer,
        document_id,
        version_id,
        "preview",
        via_res_model,
        via_res_id,
    )


@router.get("/documents/{document_id}/access-log", response_model=Page[AccessLogEntry])
def access_log_endpoint(document_id: UUID, db: DbSession, viewer: ViewerDep):
    query = documents.access_log_query(db, viewer, document_id)
    return paginate_query(
        db, query, transformer=lambda rows: documents.access_log_items(db, rows)
    )


@router.post("/documents/{document_id}/lock", response_model=DocumentDetail)
def lock_document_endpoint(document_id: UUID, db: DbSession, viewer: ViewerDep):
    return documents.lock_document(db, viewer, document_id)


@router.post("/documents/{document_id}/unlock", response_model=DocumentDetail)
def unlock_document_endpoint(document_id: UUID, db: DbSession, viewer: ViewerDep):
    return documents.unlock_document(db, viewer, document_id)


@router.post("/documents/{document_id}/trash", response_model=DocumentDetail)
def trash_document_endpoint(
    document_id: UUID, data: TrashRequest, db: DbSession, viewer: ViewerDep
):
    return documents.trash_document(db, viewer, document_id, data.reason)


@router.post("/documents/{document_id}/restore", response_model=DocumentDetail)
def restore_document_endpoint(document_id: UUID, db: DbSession, viewer: ViewerDep):
    return documents.restore_document(db, viewer, document_id)


@router.post("/documents/{document_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
def purge_document_endpoint(document_id: UUID, db: DbSession, viewer: ViewerDep):
    documents.purge_document(db, viewer, document_id)


# ── Links ────────────────────────────────────────────────────────────────────


@router.get("/links", response_model=RecordDocuments)
def record_links_endpoint(
    db: DbSession,
    viewer: ViewerDep,
    res_model: str = Query(..., max_length=64),
    res_id: UUID = Query(...),
):
    """A record's "Linked documents" panel."""
    return links.list_for_record(db, viewer, res_model, res_id)


@router.post(
    "/links/upload", response_model=RecordDocuments, status_code=status.HTTP_201_CREATED
)
def upload_to_record_endpoint(
    db: DbSession,
    viewer: ViewerDep,
    res_model: str = Form(..., max_length=64),
    res_id: UUID = Form(...),
    file: UploadFile = File(...),
    name: str | None = Form(None),
    description: str | None = Form(None),
    tag_ids: list[UUID] = Form([]),
):
    """Upload into the record's own folder and link it, in one step."""
    return links.upload_to_record(
        db,
        viewer,
        res_model=res_model,
        res_id=res_id,
        file=file,
        name=_form_name(name, label="name", max_length=255),
        description=clean_text(description),
        tag_ids=tag_ids,
    )


@router.post("/links", response_model=LinkResponse, status_code=status.HTTP_201_CREATED)
def create_link_endpoint(data: LinkCreate, db: DbSession, viewer: ViewerDep):
    return links.create_link(db, viewer, data)


@router.delete("/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_link_endpoint(link_id: UUID, db: DbSession, viewer: ViewerDep):
    links.delete_link(db, viewer, link_id)


@router.get("/limits")
def limits_endpoint(viewer: ViewerDep):
    """What the upload form should tell people before they try."""
    return {"max_file_bytes": MAX_FILE_BYTES, "allowed_types": ALLOWED_LABEL}


# ── Retention settings ───────────────────────────────────────────────────────


@router.get("/settings", response_model=RetentionSettingsResponse)
def retention_settings_endpoint(db: DbSession, viewer: ViewerDep):
    """The company's retention periods; anyone in the library may read them."""
    return retention.get_settings(db, viewer)


@router.put("/settings", response_model=RetentionSettingsResponse)
def update_retention_settings_endpoint(
    data: RetentionSettingsUpdate, db: DbSession, viewer: ViewerDep
):
    """Document Admins (``manage_retention``) only; every change is logged."""
    return retention.update_settings(db, viewer, data)
