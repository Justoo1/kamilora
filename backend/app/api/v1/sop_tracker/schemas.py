from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .filters import ReviewStatus


class DocumentTypeBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code_prefix: str = Field(min_length=1, max_length=32)
    excluded_index: bool = False
    is_internal: bool = False


class DocumentTypeCreate(DocumentTypeBase):
    pass


class DocumentTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    code_prefix: str | None = Field(default=None, min_length=1, max_length=32)
    excluded_index: bool | None = None
    is_internal: bool | None = None


class DocumentTypeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    code_prefix: str
    is_internal: bool


class DocumentTypeListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    code_prefix: str
    excluded_index: bool
    is_internal: bool
    last_type_count: int
    created_at: datetime
    updated_at: datetime


class DocumentTypeResponse(DocumentTypeListItem):
    pass


class DocumentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    type_id: UUID
    owner_id: UUID | None = None  # defaults to current user if omitted
    sequence: int | None = None  # admin-only; enforced in the service layer


class DocumentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    owner_id: UUID | None = None
    can_modify: bool | None = None
    # `active` intentionally not settable here — archive/unarchive require a
    # reason and (for unarchive) owner approval, via the dedicated endpoints
    # below. Letting PUT flip it directly would bypass all of that.
    sequence: int | None = None  # admin-only; enforced in the service layer


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    code: str


class DocumentListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    type_id: UUID
    owner_id: UUID
    type_count: int
    code: str
    can_modify: bool
    active: bool
    sequence: int
    created_at: datetime
    updated_at: datetime
    # Latest approved version (None if the document has no approved version yet).
    most_current_version_id: UUID | None = None
    # Review timing derived from the latest approved version's effective date.
    review_status: ReviewStatus | None = None
    # True while an unarchive request is awaiting the owner's (or an admin's)
    # approval — the document is still inactive (active=False) until then.
    pending_unarchive: bool = False


class ExternalUserSummary(BaseModel):
    """Minimal user view returned by the external-users endpoints."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str


class DocumentResponse(DocumentListItem):
    type: DocumentTypeSummary
    external_users: list[ExternalUserSummary] = []
    pending_unarchive_reason: str | None = None
    pending_unarchive_requested_by_id: UUID | None = None
    pending_unarchive_requested_at: datetime | None = None
    # The reason from the most recently REJECTED unarchive request — display
    # only, cleared as soon as a new request is filed or one is approved.
    last_unarchive_rejection_reason: str | None = None


class WordExceptionCreate(BaseModel):
    word: str = Field(min_length=1, max_length=64)


class WordExceptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    word: str
    created_at: datetime
    updated_at: datetime


class VersionCreate(BaseModel):
    content: str = Field(min_length=1)
    definitions: str = Field(min_length=1)
    safety: str = Field(min_length=1)
    equipment_and_materials: str = Field(min_length=1)
    references: str = Field(min_length=1)
    attachments_appendices: str = Field(min_length=1)
    reason_for_change: str | None = None


class VersionUpdate(BaseModel):
    """Partial update of a draft/in-edit version's content. All fields
    optional; omitted fields are left untouched."""

    content: str | None = Field(default=None, min_length=1)
    definitions: str | None = Field(default=None, min_length=1)
    safety: str | None = Field(default=None, min_length=1)
    equipment_and_materials: str | None = Field(default=None, min_length=1)
    references: str | None = Field(default=None, min_length=1)
    attachments_appendices: str | None = Field(default=None, min_length=1)
    reason_for_change: str | None = Field(default=None)


class VersionListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    state: str
    # The submitter: whoever raised the revision.
    owner_id: UUID
    # The document's owner when the version was prepared ("Prepared by").
    document_owner_id: UUID | None = None
    approver_id: UUID | None
    revision_count: int
    rev_number: int
    datetime_approved: datetime | None
    date_effective: datetime | None
    is_effective: bool
    duration: str
    is_archived: bool = False
    created_at: datetime
    updated_at: datetime
    reason_for_change: str | None = None


class VersionResponse(VersionListItem):
    reason_for_change: str | None
    reason_for_reject: str | None
    is_rejected: bool
    is_master_reject: bool
    can_edit: bool
    locked: bool
    content: str | None
    definitions: str | None
    safety: str | None
    equipment_and_materials: str | None
    references: str | None
    attachments_appendices: str | None
    code: str
    submitter_signature_id: UUID | None = None
    approver_signature_id: UUID | None = None
    submitter_signature_image: str | None = None
    approver_signature_image: str | None = None
    # Reviewer sign-off — only ever set when FEATURE_SOP_REVIEWER is on for
    # this region; null everywhere else.
    reviewer_signature_id: UUID | None = None
    reviewer_signature_image: str | None = None
    # When each signature was made: the print shows it beside the signature.
    submitter_signed_at: datetime | None = None
    approver_signed_at: datetime | None = None
    reviewer_signed_at: datetime | None = None
    diff: str | None = None  # NEW — populated only on detail GET, null elsewhere


class VersionsCompareResponse(BaseModel):
    diff: str


class SignatureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    version_id: UUID
    kind: str
    image_base64: str
    signed_by_user_id: UUID | None = None
    created_at: datetime


class VersionAttachmentResponse(BaseModel):
    """A file attached to an SOP revision. The bytes come from
    ``GET /sop_tracker/attachments/{id}/download``, never a storage URL."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version_id: UUID
    name: str
    mime_type: str | None = None
    size_bytes: int
    checksum_sha256: str | None = None
    uploaded_by_id: UUID | None = None
    # Set by the service (transient attribute), so the panel shows a name.
    uploaded_by_name: str | None = None
    # True when the file came forward from the previous revision rather than
    # being uploaded to this one.
    carried_forward: bool = False
    created_at: datetime


class SubmitVersionRequest(BaseModel):
    # Needed only when the submitter owns the document: their signature is
    # then the author signature. Anyone else submits with the PIN alone and
    # the document owner signs next.
    signature_image: str | None = Field(default=None, min_length=1)
    pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")


class OwnerSignVersionRequest(BaseModel):
    signature_image: str = Field(min_length=1)
    pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")


class ApproveVersionRequest(BaseModel):
    signature_image: str = Field(min_length=1)
    pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")


class RejectVersionRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class ReviewVersionRequest(BaseModel):
    signature_image: str = Field(min_length=1)
    pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")


class ArchiveDocumentRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class RequestUnarchiveRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class RejectUnarchiveRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class DocumentArchiveHistoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    document_id: UUID
    action: str
    reason: str | None
    actor_id: UUID | None
    created_at: datetime


class UpdateVersionOwnerRequest(BaseModel):
    owner_id: UUID


class UpdateVersionDocumentOwnerRequest(BaseModel):
    document_owner_id: UUID


class VersionEffectiveDateUpdate(BaseModel):
    """Admin override of an approved version's effective date.

    A bare ``YYYY-MM-DD`` (the date picker) is a calendar day; the service
    makes it the start of that day in the company's time zone. A full
    timestamp is taken as given."""

    date_effective: datetime | date

    @field_validator("date_effective", mode="before")
    @classmethod
    def _date_only_is_a_day(cls, value):
        # Pin the date-only form explicitly: left to the union, pydantic reads
        # "2026-11-06" as a date from JSON but as UTC midnight from a dict.
        if isinstance(value, str) and len(value) == 10:
            return date.fromisoformat(value)
        return value


class ProcedureCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str | None = None
    parent_id: UUID | None = None
    sequence: int | None = None


class ProcedureUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    content: str | None = None
    sequence: int | None = None


class ProcedureNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version_id: UUID
    parent_id: UUID | None
    name: str
    content: str | None
    sequence: int
    depth: int
    children: list["ProcedureNode"] = []


ProcedureNode.model_rebuild()


class ProcedureMoveRequest(BaseModel):
    new_parent_id: UUID | None = None
    new_sequence: int = Field(ge=0)


class ReadingGroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class ReadingGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)


class ReadingGroupListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    employee_count: int = 0
    document_count: int = 0
    created_at: datetime
    updated_at: datetime


class ReadingGroupResponse(ReadingGroupListItem):
    employee_ids: list[UUID] = []
    document_ids: list[UUID] = []


class SetGroupEmployeesRequest(BaseModel):
    employee_ids: list[UUID]


class SetGroupDocumentsRequest(BaseModel):
    document_ids: list[UUID]


class ReadingListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    version_id: UUID
    document_id: UUID
    # Denormalised so My Readings can label a row without a per-row
    # /documents/{id} fetch. That fetch swallowed its errors, so a document the
    # row rule refused rendered as the literal word "Document" and the row
    # linked to a page saying the document could not be found.
    document_name: str | None = None
    version_code: str | None
    status: str  # str-enum value
    read_status: str  # str-enum value
    date_read: datetime | None
    is_printed: bool
    has_viewed: bool
    viewed_at: datetime | None
    active: bool
    created_at: datetime
    updated_at: datetime
    # Files attached to the version being read (Odoo showed them on the
    # reading record). Set by list_readings_for_me; 0 elsewhere.
    attachment_count: int = 0


class ReadingResponse(ReadingListItem):
    pass


class ReadingFilter(BaseModel):
    read_status: str | None = None  # 'unread' | 'updated' | 'read'
    document_id: UUID | None = None
    active: bool | None = None
    # My Readings search: the version code ("QA:001:02") or the document name.
    q: str | None = Field(default=None, max_length=255)
    # My Readings filter: one document type (QA, Vet, …).
    type_id: UUID | None = None


class MarkReadRequest(BaseModel):
    signature_image: str = Field(min_length=1)
    pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")


class EmployeeReadStatusItem(BaseModel):
    """One row from GET /employees/{employee_id}/read-status."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_name: str
    document_code: str | None
    version_id: UUID
    reading_id: UUID | None
    read_status: str
    date_read: datetime | None


class DocumentReadStatusItem(BaseModel):
    """One row from GET /documents/{document_id}/read-status."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    employee_id: UUID | None
    employee_display_name: str | None
    version_id: UUID
    reading_id: UUID | None
    read_status: str
    date_read: datetime | None


class SetExternalUsersRequest(BaseModel):
    user_ids: list[UUID]


class ReadingComplianceItem(BaseModel):
    """One row in the reading-compliance report."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    user_email: str
    document_id: UUID
    document_name: str
    document_code: str | None
    version_id: UUID
    date_effective: datetime
    days_overdue: int
    read_status: str


class VersionExpirationItem(BaseModel):
    """One row in the version-expiration report."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_name: str
    document_code: str | None
    owner_id: UUID
    version_id: UUID
    rev_number: int
    date_effective: datetime
    next_review_date: date
    days_until_due: int
    review_status: str  # "current" | "due_soon" | "overdue"


class LatestApprovedItem(BaseModel):
    """One row in the latest-approved report — current approved version per document."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_name: str
    document_code: str | None
    version_id: UUID
    rev_number: int
    datetime_approved: datetime | None
    date_effective: datetime | None
    is_effective: bool
    owner_id: UUID
    owner_email: str


class SopIndexDocument(BaseModel):
    """A document entry inside a SOP index category."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    code: str | None


class SopIndexCategory(BaseModel):
    """A category (DocumentType) entry in the SOP index."""

    model_config = ConfigDict(from_attributes=True)

    type_id: UUID
    type_name: str
    code_prefix: str
    is_internal: bool
    documents: list[SopIndexDocument]


class SopIndexSnapshotDocumentItem(BaseModel):
    """A frozen document entry inside a snapshot category."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID | None
    name: str
    code: str | None


class SopIndexSnapshotCategoryItem(BaseModel):
    """A frozen category entry inside a SOP index snapshot."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type_id: UUID | None
    type_name: str
    code_prefix: str
    is_internal: bool
    documents: list[SopIndexSnapshotDocumentItem]


class SopIndexSnapshotListItem(BaseModel):
    """One row in the SOP index snapshots list — counts only, no categories."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    include_internal: bool
    category_count: int
    document_count: int
    generated_by_id: UUID | None
    last_printed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SopIndexSnapshotResponse(BaseModel):
    """Full snapshot detail, including frozen categories/documents."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    include_internal: bool
    generated_by_id: UUID | None
    last_printed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    categories: list[SopIndexSnapshotCategoryItem]


class CreateSopIndexSnapshotRequest(BaseModel):
    """`name` is optional — omit it to auto-name the snapshot from the
    current month/year (e.g. "August 2026 SOP Index"), matching the old
    Odoo generator's behavior of not prompting for a name."""

    name: str | None = Field(default=None, max_length=255)
    include_internal: bool = False


class EmployeeReadingsItem(BaseModel):
    """SOP-704: every current reading assignment for this employee, whether
    read or not."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_name: str
    document_code: str | None
    version_id: UUID
    version_code: str | None
    date_read: datetime | None
    is_printed: bool


class EmployeeUnreadItem(BaseModel):
    """Versions assigned to this employee that have not yet been read."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_name: str
    document_code: str | None
    version_id: UUID
    version_code: str | None
    read_status: str  # 'unread' | 'updated'
    date_effective: datetime | None
    days_overdue: int | None


class EmployeeHistoryItem(BaseModel):
    """SOP-705: full history including status='old' readings."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_name: str
    document_code: str | None
    version_id: UUID
    version_code: str | None
    status: str  # 'new' | 'update' | 'old'
    read_status: str  # 'unread' | 'updated' | 'read'
    date_read: datetime | None
    is_printed: bool
    active: bool
