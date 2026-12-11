import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .dependencies import (
    require_sop_any,
    require_sop_archive,
    require_sop_configure,
    require_sop_create,
    require_sop_delete,
    require_sop_manage_index_snapshots,
    require_sop_manage_readings,
    require_sop_read,
    require_sop_read_report_access,
    require_sop_review,
    require_sop_submit,
    require_sop_update,
)
from .filters import DocumentFilter
from .report_contexts import (
    employee_record_pdf_ctx,
    employee_unread_pdf_ctx,
    reading_compliance_pdf_ctx,
    sop_index_pdf_ctx,
    sop_index_snapshot_pdf_ctx,
    sop_read_pdf_ctx,
    sop_version_pdf_ctx,
    version_expiration_pdf_ctx,
)
from .schemas import (
    ApproveVersionRequest,
    ArchiveDocumentRequest,
    CreateSopIndexSnapshotRequest,
    DocumentArchiveHistoryItem,
    DocumentCreate,
    DocumentListItem,
    DocumentReadStatusItem,
    DocumentResponse,
    DocumentTypeCreate,
    DocumentTypeListItem,
    DocumentTypeResponse,
    DocumentTypeSummary,
    DocumentTypeUpdate,
    DocumentUpdate,
    EmployeeHistoryItem,
    EmployeeReadingsItem,
    EmployeeReadStatusItem,
    EmployeeUnreadItem,
    ExternalUserSummary,
    LatestApprovedItem,
    MarkReadRequest,
    OwnerSignVersionRequest,
    ProcedureCreate,
    ProcedureMoveRequest,
    ProcedureNode,
    ProcedureUpdate,
    ReadingComplianceItem,
    ReadingFilter,
    ReadingGroupCreate,
    ReadingGroupListItem,
    ReadingGroupResponse,
    ReadingGroupUpdate,
    ReadingListItem,
    ReadingResponse,
    RejectUnarchiveRequest,
    RejectVersionRequest,
    RequestUnarchiveRequest,
    ReviewVersionRequest,
    SetExternalUsersRequest,
    SetGroupDocumentsRequest,
    SetGroupEmployeesRequest,
    SignatureResponse,
    SopIndexCategory,
    SopIndexSnapshotListItem,
    SopIndexSnapshotResponse,
    SubmitVersionRequest,
    UpdateVersionDocumentOwnerRequest,
    UpdateVersionOwnerRequest,
    VersionAttachmentResponse,
    VersionCreate,
    VersionEffectiveDateUpdate,
    VersionExpirationItem,
    VersionListItem,
    VersionResponse,
    VersionsCompareResponse,
    VersionUpdate,
    WordExceptionCreate,
    WordExceptionResponse,
)
from .services import attachments as attachments_service
from .services.document_types import (
    create_document_type,
    delete_document_type,
    get_document_type,
    list_document_types,
    update_document_type,
)
from .services.documents import (
    approve_unarchive_document,
    archive_document,
    compute_document_code,
    create_document,
    deactivate_document,
    fetch_latest_approved_map,
    fetch_review_status_map,
    get_document,
    list_document_archive_history,
    list_documents,
    recompute_all_codes,
    reject_unarchive_document,
    remove_document_external_user,
    request_unarchive_document,
    reset_document_revision_count,
    set_document_external_users,
    update_document,
)
from .services.procedures import (
    create_procedure,
    delete_procedure,
    list_procedure_tree,
    move_procedure,
    update_procedure,
)
from .services.read_status import (
    _load_document_for_tenant,
    _load_employee_for_tenant,
    _user_can_see_any_grid,
    list_status_for_document,
    list_status_for_employee,
)
from .services.reading_groups import (
    create_reading_group,
    delete_reading_group,
    get_reading_group,
    list_reading_groups,
    set_reading_group_documents,
    set_reading_group_employees,
    update_reading_group,
)
from .services.readings import (
    get_reading,
    list_readings_for_me,
    mark_printed,
    mark_read,
    mark_viewed,
)
from .services.reports import (
    employee_history_report,
    employee_readings_report,
    employee_unread_report,
    latest_approved_report,
    reading_compliance_report,
    sop_index_report,
    version_expiration_report,
)
from .services.sop_index_snapshots import (
    create_sop_index_snapshot,
    delete_sop_index_snapshot,
    get_sop_index_snapshot,
    list_sop_index_snapshots,
    mark_sop_index_snapshot_printed,
    regenerate_sop_index_snapshot,
)
from .services.versions import (
    approve_version,
    change_version_document_owner,
    create_version,
    enter_edit_mode,
    exit_edit_mode,
    get_version,
    get_version_signatures,
    get_versions_for_compare,
    list_versions_for_document,
    lock_version,
    owner_sign_version,
    reassign_version_owner,
    reject_version,
    resubmit_version,
    review_version,
    set_version_effective_date,
    submit_version,
    unlock_version,
    update_version,
)
from .services.word_exceptions import (
    create_word_exception,
    delete_word_exception,
    list_word_exceptions,
)

router = APIRouter()


@router.get("/document_types/", response_model=Page[DocumentTypeListItem])
def list_document_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_any),
):
    return paginate(list_document_types(db, company_id=company_id))


@router.get("/document_types/{type_id}", response_model=DocumentTypeResponse)
def get_document_type_endpoint(
    type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_any),
):
    return get_document_type(db, type_id=type_id, company_id=company_id)


@router.post("/document_types/", response_model=DocumentTypeResponse, status_code=201)
def create_document_type_endpoint(
    payload: DocumentTypeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_configure),
):
    return create_document_type(db, payload=payload, company_id=company_id)


@router.put("/document_types/{type_id}", response_model=DocumentTypeResponse)
def update_document_type_endpoint(
    type_id: UUID,
    payload: DocumentTypeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_configure),
):
    return update_document_type(
        db, type_id=type_id, payload=payload, company_id=company_id
    )


@router.delete("/document_types/{type_id}", status_code=204)
def delete_document_type_endpoint(
    type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_configure),
):
    delete_document_type(db, type_id=type_id, company_id=company_id)


def _document_to_response(
    doc, latest: tuple[UUID, int] | None, review_status=None
) -> DocumentResponse:
    version_id, rev_number = latest if latest else (None, 0)
    return DocumentResponse(
        id=doc.id,
        name=doc.name,
        type_id=doc.type_id,
        owner_id=doc.owner_id,
        type_count=doc.type_count,
        code=compute_document_code(doc, doc.type, latest_approved_rev=rev_number),
        can_modify=doc.can_modify,
        active=doc.active,
        sequence=doc.sequence,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        most_current_version_id=version_id,
        review_status=review_status,
        pending_unarchive=doc.pending_unarchive,
        type=DocumentTypeSummary.model_validate(doc.type),
        external_users=[
            ExternalUserSummary.model_validate(u) for u in doc.external_users
        ],
        pending_unarchive_reason=doc.pending_unarchive_reason,
        pending_unarchive_requested_by_id=doc.pending_unarchive_requested_by_id,
        pending_unarchive_requested_at=doc.pending_unarchive_requested_at,
        last_unarchive_rejection_reason=doc.last_unarchive_rejection_reason,
    )


def _document_to_list_item(
    doc, latest: tuple[UUID, int] | None, review_status=None
) -> DocumentListItem:
    version_id, rev_number = latest if latest else (None, 0)
    return DocumentListItem(
        id=doc.id,
        name=doc.name,
        type_id=doc.type_id,
        owner_id=doc.owner_id,
        type_count=doc.type_count,
        code=compute_document_code(doc, doc.type, latest_approved_rev=rev_number),
        can_modify=doc.can_modify,
        active=doc.active,
        sequence=doc.sequence,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        most_current_version_id=version_id,
        review_status=review_status,
        pending_unarchive=doc.pending_unarchive,
    )


def _review_status_for_doc(db, doc_id):
    """Single-document review status for the detail/create/update responses."""
    return fetch_review_status_map(db, document_ids=[doc_id]).get(doc_id)


@router.post("/documents/", response_model=DocumentResponse, status_code=201)
def create_document_endpoint(
    payload: DocumentCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_create),
):
    doc = create_document(
        db,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    db.refresh(doc)
    # ensure doc.type is loaded (refresh doesn't trigger the relationship)
    _ = doc.type
    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.get("/documents/", response_model=Page[DocumentListItem])
def list_documents_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    filter: DocumentFilter = Depends(),
    _=Depends(require_sop_any),
):
    docs, latest_map, review_map = list_documents(
        db,
        company_id=company_id,
        filter=filter,
        current_user_id=current_user.user_id,
    )
    items = [
        _document_to_list_item(d, latest_map.get(d.id), review_map.get(d.id))
        for d in docs
    ]
    return paginate(items)


@router.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    doc, latest = get_document(
        db,
        document_id=document_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.put("/documents/{document_id}", response_model=DocumentResponse)
def update_document_endpoint(
    document_id: UUID,
    payload: DocumentUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_update),
):
    doc = update_document(
        db,
        document_id=document_id,
        payload=payload,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    _ = doc.type
    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.delete("/documents/{document_id}", status_code=204)
def delete_document_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_delete),
):
    deactivate_document(db, document_id=document_id, company_id=company_id)


@router.post(
    "/documents/{document_id}/reset-revision-count", response_model=DocumentResponse
)
def reset_document_revision_count_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_delete),
):
    """Irreversible admin action: zero the revision count/number on every
    version of this document. Gated behind `delete` — the same "most
    privileged" tier the frontend's admin-or-can-delete check expects."""
    doc = reset_document_revision_count(
        db,
        document_id=document_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    _ = doc.type
    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.post("/documents/{document_id}/archive", response_model=DocumentResponse)
def archive_document_endpoint(
    document_id: UUID,
    payload: ArchiveDocumentRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_archive),
):
    """Archive (active=False) via the `archive` permission — the path the
    Document Archivist role uses (DELETE requires the stronger `delete`).
    Requires a reason; notifies + emails the document owner."""
    archive_document(
        db,
        document_id=document_id,
        reason=payload.reason,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    doc, latest = get_document(
        db,
        document_id=document_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.post("/documents/{document_id}/unarchive", response_model=DocumentResponse)
def request_unarchive_document_endpoint(
    document_id: UUID,
    payload: RequestUnarchiveRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_archive),
):
    """Files a pending unarchive request — does NOT activate the document.
    The document owner (or a platform admin) must approve it via
    /unarchive/approve below."""
    doc = request_unarchive_document(
        db,
        document_id=document_id,
        reason=payload.reason,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    _ = doc.type
    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.post(
    "/documents/{document_id}/unarchive/approve", response_model=DocumentResponse
)
def approve_unarchive_document_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # Coarse gate here; approve_unarchive_document() enforces the real rule
    # (document owner or platform admin), same shape as version approve/reject.
    _=Depends(require_sop_read),
):
    doc = approve_unarchive_document(
        db,
        document_id=document_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    _ = doc.type
    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.post(
    "/documents/{document_id}/unarchive/reject", response_model=DocumentResponse
)
def reject_unarchive_document_endpoint(
    document_id: UUID,
    payload: RejectUnarchiveRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_read),
):
    doc = reject_unarchive_document(
        db,
        document_id=document_id,
        reason=payload.reason,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    _ = doc.type
    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return _document_to_response(doc, latest, _review_status_for_doc(db, doc.id))


@router.get(
    "/documents/{document_id}/archive-history",
    response_model=Page[DocumentArchiveHistoryItem],
)
def document_archive_history_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_read),
):
    rows = list_document_archive_history(
        db, document_id=document_id, company_id=company_id
    )
    return paginate([DocumentArchiveHistoryItem.model_validate(r) for r in rows])


@router.post(
    "/documents/{document_id}/external_users",
    response_model=list[ExternalUserSummary],
)
def set_document_external_users_endpoint(
    document_id: UUID,
    payload: SetExternalUsersRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_update),
):
    doc = set_document_external_users(
        db,
        document_id=document_id,
        user_ids=payload.user_ids,
        company_id=company_id,
    )
    return [ExternalUserSummary.model_validate(u) for u in doc.external_users]


@router.delete(
    "/documents/{document_id}/external_users/{user_id}",
    status_code=204,
)
def remove_document_external_user_endpoint(
    document_id: UUID,
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_update),
):
    remove_document_external_user(
        db,
        document_id=document_id,
        user_id=user_id,
        company_id=company_id,
    )


def _version_to_response(
    version, doc, type_, *, db=None, include_diff: bool = False
) -> VersionResponse:
    """Build a VersionResponse. Set include_diff=True to populate the diff
    field (requires a db session). db is also needed to look up signature ids."""
    from api.v1.sop_tracker.models import Signature, SignatureKind

    from .services.versions import compute_version_diff

    submitter_sig_id = None
    approver_sig_id = None
    submitter_sig_image = None
    approver_sig_image = None
    reviewer_sig_id = None
    reviewer_sig_image = None
    signed_at = {}
    diff = None
    if db is not None:
        sigs = db.query(Signature).filter(Signature.version_id == version.id).all()
        for sig in sigs:
            signed_at[sig.kind] = sig.signed_at
            if sig.kind == SignatureKind.submitter:
                submitter_sig_id = sig.id
                submitter_sig_image = sig.image_base64
            elif sig.kind == SignatureKind.approver:
                approver_sig_id = sig.id
                approver_sig_image = sig.image_base64
            elif sig.kind == SignatureKind.reviewer:
                reviewer_sig_id = sig.id
                reviewer_sig_image = sig.image_base64
        if include_diff:
            diff = compute_version_diff(db, version)

    return VersionResponse(
        id=version.id,
        document_id=version.document_id,
        state=version.state.value if hasattr(version.state, "value") else version.state,
        owner_id=version.owner_id,
        document_owner_id=version.document_owner_id,
        approver_id=version.approver_id,
        revision_count=version.revision_count,
        rev_number=version.rev_number,
        datetime_approved=version.datetime_approved,
        date_effective=version.date_effective,
        is_effective=version.is_effective,
        duration=version.duration.value
        if hasattr(version.duration, "value")
        else version.duration,
        is_archived=version.is_archived,
        created_at=version.created_at,
        updated_at=version.updated_at,
        reason_for_change=version.reason_for_change,
        reason_for_reject=version.reason_for_reject,
        is_rejected=version.is_rejected,
        is_master_reject=version.is_master_reject,
        can_edit=version.can_edit,
        locked=version.locked,
        content=version.content,
        definitions=version.definitions,
        safety=version.safety,
        equipment_and_materials=version.equipment_and_materials,
        references=version.references,
        attachments_appendices=version.attachments_appendices,
        code=compute_document_code(doc, type_, latest_approved_rev=version.rev_number),
        submitter_signature_id=submitter_sig_id,
        approver_signature_id=approver_sig_id,
        submitter_signature_image=submitter_sig_image,
        approver_signature_image=approver_sig_image,
        reviewer_signature_id=reviewer_sig_id,
        reviewer_signature_image=reviewer_sig_image,
        submitter_signed_at=signed_at.get(SignatureKind.submitter),
        approver_signed_at=signed_at.get(SignatureKind.approver),
        reviewer_signed_at=signed_at.get(SignatureKind.reviewer),
        diff=diff,
    )


@router.post(
    "/documents/{document_id}/versions/",
    response_model=VersionResponse,
    status_code=201,
)
def create_version_endpoint(
    document_id: UUID,
    payload: VersionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    version = create_version(
        db,
        document_id=document_id,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    # Reload the doc + type so we can compute `code` correctly.
    doc, _latest = get_document(db, document_id=document_id, company_id=company_id)
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/submit",
    response_model=VersionResponse,
)
def submit_version_endpoint(
    version_id: UUID,
    payload: SubmitVersionRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    version = submit_version(
        db,
        version_id=version_id,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/owner-sign",
    response_model=VersionResponse,
)
def owner_sign_version_endpoint(
    version_id: UUID,
    payload: OwnerSignVersionRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # Any SOP participant may reach this; owner_sign_version() admits only
    # the document's owner.
    _=Depends(require_sop_read),
):
    version = owner_sign_version(
        db,
        version_id=version_id,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/review",
    response_model=VersionResponse,
)
def review_version_endpoint(
    version_id: UUID,
    payload: ReviewVersionRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # Pool-based, like approve: any holder of `review` may sign off any
    # version awaiting review. review_version() itself 404s when the region
    # hasn't enabled FEATURE_SOP_REVIEWER.
    _=Depends(require_sop_review),
):
    version = review_version(
        db,
        version_id=version_id,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/approve",
    response_model=VersionResponse,
)
def approve_version_endpoint(
    version_id: UUID,
    payload: ApproveVersionRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # Any sop_tracker participant may reach this endpoint; approve_version()
    # enforces the approve right (SOP Approver, or a platform admin).
    _=Depends(require_sop_read),
):
    version = approve_version(
        db,
        version_id=version_id,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/reject",
    response_model=VersionResponse,
)
def reject_version_endpoint(
    version_id: UUID,
    payload: RejectVersionRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # Mirrors approve: reject_version() enforces the approve right.
    _=Depends(require_sop_read),
):
    version = reject_version(
        db,
        version_id=version_id,
        reason=payload.reason,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/resubmit",
    response_model=VersionResponse,
)
def resubmit_version_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    version = resubmit_version(
        db,
        version_id=version_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/enter_edit",
    response_model=VersionResponse,
)
def enter_edit_mode_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    version = enter_edit_mode(
        db,
        version_id=version_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/exit_edit",
    response_model=VersionResponse,
)
def exit_edit_mode_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    version = exit_edit_mode(
        db,
        version_id=version_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/unlock",
    response_model=VersionResponse,
)
def unlock_version_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_read),
):
    version = unlock_version(
        db,
        version_id=version_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/lock",
    response_model=VersionResponse,
)
def lock_version_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_read),
):
    version = lock_version(
        db,
        version_id=version_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/owner",
    response_model=VersionResponse,
)
def reassign_version_owner_endpoint(
    version_id: UUID,
    payload: UpdateVersionOwnerRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_read),
):
    version = reassign_version_owner(
        db,
        version_id=version_id,
        new_owner_id=payload.owner_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/document-owner",
    response_model=VersionResponse,
)
def change_version_document_owner_endpoint(
    version_id: UUID,
    payload: UpdateVersionDocumentOwnerRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # Any SOP participant may reach this; the service admits the version's
    # document owner, the document's owner and SOP administrators.
    _=Depends(require_sop_read),
):
    version = change_version_document_owner(
        db,
        version_id=version_id,
        new_owner_id=payload.document_owner_id,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.post(
    "/versions/{version_id}/effective-date",
    response_model=VersionResponse,
)
def set_version_effective_date_endpoint(
    version_id: UUID,
    payload: VersionEffectiveDateUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_delete),
):
    """Admin override of an approved version's effective date — e.g. to test
    the grace period, or correct a mis-set date. Gated behind `delete` — the
    same "most privileged" tier reset_document_revision_count uses."""
    version = set_version_effective_date(
        db,
        version_id=version_id,
        company_id=company_id,
        date_effective=payload.date_effective,
        current_user_id=current_user.user_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.get(
    "/versions/{version_id}",
    response_model=VersionResponse,
)
def get_version_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    version = get_version(db, version_id=version_id, company_id=company_id)
    from .services.documents import get_document

    # Passing current_user_id applies the document row rule, so a scoped reader
    # gets a 404 for a version of a document they may not see.
    doc, _latest = get_document(
        db,
        document_id=version.document_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return _version_to_response(version, doc, doc.type, db=db, include_diff=True)


@router.get("/versions/{version_id}/pdf")
async def get_version_pdf_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    inline: bool = Query(default=True),
    _=Depends(require_sop_any),
):
    version = get_version(db, version_id=version_id, company_id=company_id)
    from .services.documents import get_document

    # Passing current_user_id applies the document row rule, so a scoped
    # reader gets a 404 for a version of a document they may not see —
    # matching get_version_endpoint's visibility check above.
    get_document(
        db,
        document_id=version.document_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    ctx = await asyncio.to_thread(
        sop_version_pdf_ctx, db, company_id=company_id, version_id=version_id
    )
    pdf = await asyncio.to_thread(render_pdf, "sop_tracker/sop_version.html", ctx)
    return pdf_response(pdf, f"{ctx['document']['code']}.pdf", inline=inline)


@router.get(
    "/versions/{version_id_a}/compare/{version_id_b}",
    response_model=VersionsCompareResponse,
)
def compare_versions_endpoint(
    version_id_a: UUID,
    version_id_b: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_read),
):
    from .services.versions import compute_versions_diff

    older, newer = get_versions_for_compare(
        db,
        version_id_a=version_id_a,
        version_id_b=version_id_b,
        company_id=company_id,
    )
    return VersionsCompareResponse(diff=compute_versions_diff(db, older, newer))


# ── Version attachments (Odoo: "Attached Files") ─────────────────────────────
# Files belong to a revision. Reading follows the document's row rule; adding
# and removing follow update_version's (draft/edit, owner or SOP admin) — both
# enforced in services/attachments.py, so the gates here are only the floor.


@router.get(
    "/versions/{version_id}/attachments",
    response_model=list[VersionAttachmentResponse],
)
def list_version_attachments_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    return attachments_service.list_attachments(
        db,
        version_id=version_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.post(
    "/versions/{version_id}/attachments",
    response_model=VersionAttachmentResponse,
    status_code=201,
)
def upload_version_attachment_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    _=Depends(require_sop_submit),
):
    return attachments_service.upload_attachment(
        db,
        version_id=version_id,
        file=file,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.get("/attachments/{attachment_id}/download")
def download_version_attachment_endpoint(
    attachment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    row, stream = attachments_service.open_attachment(
        db,
        attachment_id=attachment_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return StreamingResponse(
        stream,
        media_type=row.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": attachments_service.content_disposition(row.name),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/attachments/{attachment_id}", status_code=204)
def delete_version_attachment_endpoint(
    attachment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    attachments_service.delete_attachment(
        db,
        attachment_id=attachment_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.put("/versions/{version_id}", response_model=VersionResponse)
def update_version_endpoint(
    version_id: UUID,
    payload: VersionUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    """Edit the content sections of a draft / in-edit version (owner or admin)."""
    version = update_version(
        db,
        version_id=version_id,
        payload=payload,
        current_user_id=current_user.user_id,
        company_id=company_id,
    )
    from .services.documents import get_document

    doc, _latest = get_document(
        db, document_id=version.document_id, company_id=company_id
    )
    return _version_to_response(version, doc, doc.type, db=db)


@router.get(
    "/versions/{version_id}/signatures",
    response_model=list[SignatureResponse],
)
def get_version_signatures_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    """Return the submitter/approver signature rows (incl. the image bytes) for
    a version, so the UI can render the actual signatures."""
    from .services.documents import assert_document_readable

    version = get_version(db, version_id=version_id, company_id=company_id)
    assert_document_readable(
        db,
        document_id=version.document_id,
        current_user_id=current_user.user_id,
        detail="Version not found",
    )
    sigs = get_version_signatures(db, version_id=version_id, company_id=company_id)
    return [
        SignatureResponse(
            id=s.id,
            version_id=s.version_id,
            kind=s.kind.value,
            image_base64=s.image_base64,
            signed_by_user_id=s.signed_by_user_id,
            created_at=s.created_at,
        )
        for s in sigs
    ]


@router.get(
    "/documents/{document_id}/versions/",
    response_model=Page[VersionListItem],
)
def list_versions_for_document_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    # Verify the document exists in the caller's tenant AND that the caller may
    # see it (404 if either fails).
    from .services.documents import get_document

    get_document(
        db,
        document_id=document_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    versions = list_versions_for_document(
        db, document_id=document_id, company_id=company_id
    )
    items = [VersionListItem.model_validate(v) for v in versions]
    return paginate(items)


@router.post(
    "/versions/{version_id}/procedures/",
    response_model=ProcedureNode,
    status_code=201,
)
def create_procedure_endpoint(
    version_id: UUID,
    payload: ProcedureCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    proc = create_procedure(
        db,
        version_id=version_id,
        payload=payload,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return ProcedureNode(
        id=proc.id,
        version_id=proc.version_id,
        parent_id=proc.parent_id,
        name=proc.name,
        content=proc.content,
        sequence=proc.sequence,
        depth=proc.depth,
        children=[],
    )


@router.get(
    "/versions/{version_id}/procedures/",
    response_model=list[ProcedureNode],
)
def list_procedures_endpoint(
    version_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    from .services.documents import assert_document_readable

    version = get_version(db, version_id=version_id, company_id=company_id)
    assert_document_readable(
        db,
        document_id=version.document_id,
        current_user_id=current_user.user_id,
        detail="Version not found",
    )
    tree = list_procedure_tree(db, version_id=version_id, company_id=company_id)
    return [ProcedureNode.model_validate(node) for node in tree]


@router.put(
    "/procedures/{procedure_id}",
    response_model=ProcedureNode,
)
def update_procedure_endpoint(
    procedure_id: UUID,
    payload: ProcedureUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    proc = update_procedure(
        db,
        procedure_id=procedure_id,
        payload=payload,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return ProcedureNode(
        id=proc.id,
        version_id=proc.version_id,
        parent_id=proc.parent_id,
        name=proc.name,
        content=proc.content,
        sequence=proc.sequence,
        depth=proc.depth,
        children=[],
    )


@router.delete(
    "/procedures/{procedure_id}",
    status_code=204,
)
def delete_procedure_endpoint(
    procedure_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    delete_procedure(
        db,
        procedure_id=procedure_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.post(
    "/procedures/{procedure_id}/move",
    response_model=ProcedureNode,
)
def move_procedure_endpoint(
    procedure_id: UUID,
    payload: ProcedureMoveRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_submit),
):
    proc = move_procedure(
        db,
        procedure_id=procedure_id,
        new_parent_id=payload.new_parent_id,
        new_sequence=payload.new_sequence,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )
    return ProcedureNode(
        id=proc.id,
        version_id=proc.version_id,
        parent_id=proc.parent_id,
        name=proc.name,
        content=proc.content,
        sequence=proc.sequence,
        depth=proc.depth,
        children=[],
    )


def _reading_group_to_response(rg) -> ReadingGroupResponse:
    return ReadingGroupResponse(
        id=rg.id,
        name=rg.name,
        employee_count=len(rg.employees),
        document_count=len(rg.documents),
        employee_ids=[e.id for e in rg.employees],
        document_ids=[d.id for d in rg.documents],
        created_at=rg.created_at,
        updated_at=rg.updated_at,
    )


@router.get(
    "/reading_groups/",
    response_model=Page[ReadingGroupListItem],
)
def list_reading_groups_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    items = [
        _reading_group_to_response(rg)
        for rg in list_reading_groups(db, company_id=company_id)
    ]
    return paginate(items)


@router.get(
    "/reading_groups/{reading_group_id}",
    response_model=ReadingGroupResponse,
)
def get_reading_group_endpoint(
    reading_group_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    rg = get_reading_group(db, reading_group_id=reading_group_id, company_id=company_id)
    return _reading_group_to_response(rg)


@router.post(
    "/reading_groups/",
    response_model=ReadingGroupResponse,
    status_code=201,
)
def create_reading_group_endpoint(
    payload: ReadingGroupCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    rg = create_reading_group(db, payload=payload, company_id=company_id)
    return _reading_group_to_response(rg)


@router.put(
    "/reading_groups/{reading_group_id}",
    response_model=ReadingGroupResponse,
)
def update_reading_group_endpoint(
    reading_group_id: UUID,
    payload: ReadingGroupUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    rg = update_reading_group(
        db,
        reading_group_id=reading_group_id,
        payload=payload,
        company_id=company_id,
    )
    return _reading_group_to_response(rg)


@router.post(
    "/reading_groups/{reading_group_id}/employees",
    response_model=ReadingGroupResponse,
)
def set_reading_group_employees_endpoint(
    reading_group_id: UUID,
    payload: SetGroupEmployeesRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    rg = set_reading_group_employees(
        db,
        reading_group_id=reading_group_id,
        employee_ids=payload.employee_ids,
        company_id=company_id,
    )
    return _reading_group_to_response(rg)


@router.post(
    "/reading_groups/{reading_group_id}/documents",
    response_model=ReadingGroupResponse,
)
def set_reading_group_documents_endpoint(
    reading_group_id: UUID,
    payload: SetGroupDocumentsRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    rg = set_reading_group_documents(
        db,
        reading_group_id=reading_group_id,
        document_ids=payload.document_ids,
        company_id=company_id,
    )
    return _reading_group_to_response(rg)


@router.delete(
    "/reading_groups/{reading_group_id}",
    status_code=204,
)
def delete_reading_group_endpoint(
    reading_group_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_readings),
):
    delete_reading_group(db, reading_group_id=reading_group_id, company_id=company_id)


@router.get(
    "/readings/me/",
    response_model=Page[ReadingListItem],
)
def list_my_readings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    filter: ReadingFilter = Depends(),
    _=Depends(require_sop_any),
):
    items = list_readings_for_me(
        db,
        user_id=current_user.user_id,
        company_id=company_id,
        filter=filter,
    )
    return paginate([ReadingListItem.model_validate(r) for r in items])


@router.get(
    "/readings/{reading_id}",
    response_model=ReadingResponse,
)
def get_reading_endpoint(
    reading_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    from .services.readings import _user_can_see_any_reading

    row = get_reading(db, reading_id=reading_id, company_id=company_id)
    if row.user_id != current_user.user_id and not _user_can_see_any_reading(
        db, current_user.user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own readings",
        )
    return ReadingResponse.model_validate(row)


@router.post(
    "/readings/{reading_id}/mark-printed",
    response_model=ReadingResponse,
)
def mark_printed_endpoint(
    reading_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    row = mark_printed(
        db,
        reading_id=reading_id,
        user_id=current_user.user_id,
        company_id=company_id,
    )
    return ReadingResponse.model_validate(row)


@router.post(
    "/readings/{reading_id}/mark-viewed",
    response_model=ReadingResponse,
)
def mark_viewed_endpoint(
    reading_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    row = mark_viewed(
        db,
        reading_id=reading_id,
        user_id=current_user.user_id,
        company_id=company_id,
    )
    return ReadingResponse.model_validate(row)


@router.post(
    "/readings/{reading_id}/mark-read",
    response_model=ReadingResponse,
)
def mark_read_endpoint(
    reading_id: UUID,
    payload: MarkReadRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    row = mark_read(
        db,
        reading_id=reading_id,
        payload=payload,
        user_id=current_user.user_id,
        company_id=company_id,
    )
    return ReadingResponse.model_validate(row)


@router.get(
    "/employees/{employee_id}/read-status",
    response_model=Page[EmployeeReadStatusItem],
)
def employee_read_status_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    # Self = the user whose user_id == emp.user_id. Admin bypass otherwise.
    is_self = emp.user_id == current_user.user_id
    if not is_self and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own read-status grid",
        )
    items = list_status_for_employee(db, employee=emp, company_id=company_id)
    return paginate([EmployeeReadStatusItem.model_validate(i) for i in items])


@router.get(
    "/documents/{document_id}/read-status",
    response_model=Page[DocumentReadStatusItem],
)
def document_read_status_endpoint(
    document_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    doc = _load_document_for_tenant(db, document_id=document_id, company_id=company_id)
    is_owner = doc.owner_id == current_user.user_id
    if not is_owner and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view read-status grids for documents you own",
        )
    items = list_status_for_document(db, document_id=document_id, company_id=company_id)
    return paginate([DocumentReadStatusItem.model_validate(i) for i in items])


@router.get("/word_exceptions/", response_model=list[WordExceptionResponse])
def list_word_exceptions_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_configure),
):
    return list_word_exceptions(db, company_id=company_id)


@router.post("/word_exceptions/", response_model=WordExceptionResponse, status_code=201)
def create_word_exception_endpoint(
    payload: WordExceptionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_configure),
):
    return create_word_exception(db, payload=payload, company_id=company_id)


@router.delete("/word_exceptions/{exception_id}", status_code=204)
def delete_word_exception_endpoint(
    exception_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_configure),
):
    delete_word_exception(db, exception_id=exception_id, company_id=company_id)


@router.post("/admin/recompute-codes")
def recompute_codes_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_delete),
):
    return recompute_all_codes(db, company_id=company_id)


# ---------------------------------------------------------------------------
# Sprint 5 — Reports (SOP-700..705)
# ---------------------------------------------------------------------------


@router.get(
    "/reports/reading-compliance",
    response_model=Page[ReadingComplianceItem],
)
def reading_compliance_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_updated: bool = False,
    user_id: UUID | None = None,
    include_business_procedures: bool = False,
    _=Depends(require_sop_manage_readings),
):
    items = reading_compliance_report(
        db,
        company_id=company_id,
        include_updated=include_updated,
        user_id=user_id,
        include_business_procedures=include_business_procedures,
    )
    return paginate([ReadingComplianceItem.model_validate(i) for i in items])


@router.get("/reports/reading-compliance/pdf")
async def reading_compliance_report_pdf_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_updated: bool = False,
    user_id: UUID | None = None,
    include_business_procedures: bool = False,
    inline: bool = Query(default=True),
    _=Depends(require_sop_manage_readings),
):
    ctx = await asyncio.to_thread(
        reading_compliance_pdf_ctx,
        db,
        company_id=company_id,
        include_updated=include_updated,
        user_id=user_id,
        include_business_procedures=include_business_procedures,
    )
    pdf = await asyncio.to_thread(
        render_pdf, "sop_tracker/reading_compliance.html", ctx
    )
    return pdf_response(pdf, "sop-reading-compliance.pdf", inline=inline)


@router.get(
    "/reports/version-expiration",
    response_model=Page[VersionExpirationItem],
)
def version_expiration_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    month: int = 6,
    include_overdue: bool = False,
    _=Depends(require_sop_read),
):
    items = version_expiration_report(
        db,
        company_id=company_id,
        month=month,
        include_overdue=include_overdue,
    )
    return paginate([VersionExpirationItem.model_validate(i) for i in items])


@router.get("/reports/version-expiration/pdf")
async def version_expiration_report_pdf_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    month: int = 6,
    include_overdue: bool = False,
    inline: bool = Query(default=True),
    _=Depends(require_sop_read),
):
    ctx = await asyncio.to_thread(
        version_expiration_pdf_ctx,
        db,
        company_id=company_id,
        month=month,
        include_overdue=include_overdue,
    )
    pdf = await asyncio.to_thread(
        render_pdf, "sop_tracker/version_expiration.html", ctx
    )
    return pdf_response(pdf, "sop-version-expiration.pdf", inline=inline)


@router.get(
    "/reports/latest-approved",
    response_model=Page[LatestApprovedItem],
)
def latest_approved_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_read),
):
    items = latest_approved_report(db, company_id=company_id)
    return paginate([LatestApprovedItem.model_validate(i) for i in items])


@router.get(
    "/reports/sop-index",
    response_model=list[SopIndexCategory],
)
def sop_index_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_internal: bool = False,
    _=Depends(require_sop_read),
):
    items = sop_index_report(
        db, company_id=company_id, include_internal=include_internal
    )
    return [SopIndexCategory.model_validate(c) for c in items]


@router.get("/reports/sop-index/pdf")
async def sop_index_report_pdf_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_internal: bool = False,
    inline: bool = Query(default=True),
    _=Depends(require_sop_read),
):
    ctx = await asyncio.to_thread(
        sop_index_pdf_ctx, db, company_id=company_id, include_internal=include_internal
    )
    pdf = await asyncio.to_thread(render_pdf, "sop_tracker/sop_index.html", ctx)
    return pdf_response(pdf, "sop-index.pdf", inline=inline)


@router.get(
    "/reports/sop-index-snapshots",
    response_model=Page[SopIndexSnapshotListItem],
)
def list_sop_index_snapshots_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_read),
):
    items = list_sop_index_snapshots(db, company_id=company_id)
    return paginate([SopIndexSnapshotListItem.model_validate(i) for i in items])


@router.post(
    "/reports/sop-index-snapshots",
    response_model=SopIndexSnapshotResponse,
    status_code=201,
)
def create_sop_index_snapshot_endpoint(
    payload: CreateSopIndexSnapshotRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_manage_index_snapshots),
):
    snapshot = create_sop_index_snapshot(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        name=payload.name,
        include_internal=payload.include_internal,
    )
    return SopIndexSnapshotResponse.model_validate(snapshot)


@router.get(
    "/reports/sop-index-snapshots/{snapshot_id}",
    response_model=SopIndexSnapshotResponse,
)
def get_sop_index_snapshot_endpoint(
    snapshot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_read),
):
    snapshot = get_sop_index_snapshot(
        db, snapshot_id=snapshot_id, company_id=company_id
    )
    return SopIndexSnapshotResponse.model_validate(snapshot)


@router.post(
    "/reports/sop-index-snapshots/{snapshot_id}/regenerate",
    response_model=SopIndexSnapshotResponse,
)
def regenerate_sop_index_snapshot_endpoint(
    snapshot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_index_snapshots),
):
    snapshot = regenerate_sop_index_snapshot(
        db, snapshot_id=snapshot_id, company_id=company_id
    )
    return SopIndexSnapshotResponse.model_validate(snapshot)


@router.post(
    "/reports/sop-index-snapshots/{snapshot_id}/mark-printed",
    response_model=SopIndexSnapshotResponse,
)
def mark_sop_index_snapshot_printed_endpoint(
    snapshot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_read),
):
    snapshot = mark_sop_index_snapshot_printed(
        db, snapshot_id=snapshot_id, company_id=company_id
    )
    return SopIndexSnapshotResponse.model_validate(snapshot)


@router.get("/reports/sop-index-snapshots/{snapshot_id}/pdf")
async def sop_index_snapshot_pdf_endpoint(
    snapshot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_sop_read),
):
    await asyncio.to_thread(
        mark_sop_index_snapshot_printed,
        db,
        snapshot_id=snapshot_id,
        company_id=company_id,
    )
    ctx = await asyncio.to_thread(
        sop_index_snapshot_pdf_ctx, db, company_id=company_id, snapshot_id=snapshot_id
    )
    pdf = await asyncio.to_thread(render_pdf, "sop_tracker/sop_index.html", ctx)
    return pdf_response(pdf, f"sop-index-{snapshot_id}.pdf", inline=inline)


@router.delete(
    "/reports/sop-index-snapshots/{snapshot_id}",
    status_code=204,
)
def delete_sop_index_snapshot_endpoint(
    snapshot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_sop_manage_index_snapshots),
):
    delete_sop_index_snapshot(db, snapshot_id=snapshot_id, company_id=company_id)


@router.get(
    "/reports/employee-readings/{employee_id}",
    response_model=Page[EmployeeReadingsItem],
)
def employee_readings_report_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    is_self = emp.user_id == current_user.user_id
    if not is_self and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own reading report",
        )
    items = employee_readings_report(db, employee=emp, company_id=company_id)
    return paginate([EmployeeReadingsItem.model_validate(i) for i in items])


@router.get(
    "/reports/employee-history/{employee_id}",
    response_model=Page[EmployeeHistoryItem],
)
def employee_history_report_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    is_self = emp.user_id == current_user.user_id
    if not is_self and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own reading history",
        )
    items = employee_history_report(db, employee=emp, company_id=company_id)
    return paginate([EmployeeHistoryItem.model_validate(i) for i in items])


@router.get(
    "/reports/employee-unread/{employee_id}",
    response_model=Page[EmployeeUnreadItem],
)
def employee_unread_report_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_sop_any),
):
    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    is_self = emp.user_id == current_user.user_id
    if not is_self and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own reading report",
        )
    items = employee_unread_report(db, employee=emp, company_id=company_id)
    return paginate([EmployeeUnreadItem.model_validate(i) for i in items])


@router.get("/reports/employee-record/{employee_id}/pdf")
async def employee_record_pdf_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    inline: bool = Query(default=True),
    section: str = Query(default="readings", pattern="^(readings|history)$"),
    _=Depends(require_sop_any),
):
    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    is_self = emp.user_id == current_user.user_id
    if not is_self and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own SOP record",
        )
    ctx = await asyncio.to_thread(
        employee_record_pdf_ctx,
        db,
        company_id=company_id,
        employee_id=employee_id,
        section=section,
    )
    pdf = await asyncio.to_thread(render_pdf, "sop_tracker/employee_record.html", ctx)
    return pdf_response(
        pdf, f"employee-record-{ctx['employee']['name']}.pdf", inline=inline
    )


@router.get("/reports/sop-read/{employee_id}/pdf")
async def sop_read_pdf_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_sop_read_report_access),
):
    ctx = await asyncio.to_thread(
        sop_read_pdf_ctx, db, company_id=company_id, employee_id=employee_id
    )
    pdf = await asyncio.to_thread(render_pdf, "sop_tracker/sop_read.html", ctx)
    return pdf_response(pdf, f"sops-read-{ctx['employee']['name']}.pdf", inline=inline)


@router.get("/reports/employee-unread/{employee_id}/pdf")
async def employee_unread_pdf_endpoint(
    employee_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    inline: bool = Query(default=True),
    _=Depends(require_sop_any),
):
    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    is_self = emp.user_id == current_user.user_id
    if not is_self and not _user_can_see_any_grid(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own SOP record",
        )
    ctx = await asyncio.to_thread(
        employee_unread_pdf_ctx, db, company_id=company_id, employee_id=employee_id
    )
    pdf = await asyncio.to_thread(render_pdf, "sop_tracker/employee_unread.html", ctx)
    return pdf_response(
        pdf, f"sops-unread-{ctx['employee']['name']}.pdf", inline=inline
    )
