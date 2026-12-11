from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from api.v1.chatter.schemas import AuthorMini
from core.validators import clean_text, normalize_name

#: Free-text fields on a ``Text`` column still get a ceiling (CB-10).
LONG_TEXT = 4000


def _required_text(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _optional_text(value: Any) -> Any:
    return clean_text(value) if isinstance(value, str) else value


def _required_name(value: Any) -> Any:
    return (normalize_name(value) or "") if isinstance(value, str) else value


_Req = BeforeValidator(_required_text)
_Opt = BeforeValidator(_optional_text)
_Name = BeforeValidator(_required_name)

ReqName64 = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=64)], _Name
]
ReqName255 = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=255)], _Name
]
ReqLongText = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=LONG_TEXT)], _Req
]
OptLongText = Annotated[
    Annotated[str, StringConstraints(max_length=LONG_TEXT)] | None, _Opt
]

AccessLevel = Literal["read", "write", "manage"]
TagColor = Annotated[int, Field(ge=0, le=11)]


# ── Folders ──────────────────────────────────────────────────────────────────


class FolderCrumb(BaseModel):
    id: UUID
    name: str


class FolderCreate(BaseModel):
    #: None creates a top-level folder (Document Manager only).
    parent_id: UUID | None = None
    name: ReqName255
    description: OptLongText = None


class FolderUpdate(BaseModel):
    name: ReqName255 | None = None
    description: OptLongText = None
    #: Moving a folder. Explicit null moves it to the top level.
    parent_id: UUID | None = None


class FolderNode(BaseModel):
    """One row of the tree. ``level`` is the caller's access; None means the
    folder is shown only because something below it is readable."""

    id: UUID
    parent_id: UUID | None
    name: str
    level: AccessLevel | None
    is_system: bool
    inherit_access: bool
    study_id: UUID | None


class FolderDetail(FolderNode):
    description: str | None
    path: list[FolderCrumb]
    created_by: AuthorMini | None
    created_at: datetime | None
    subfolder_count: int
    document_count: int


class FolderAccessEntry(BaseModel):
    group_id: UUID
    level: AccessLevel


class FolderAccessUpdate(BaseModel):
    inherit_access: bool
    entries: list[FolderAccessEntry] = Field(default_factory=list, max_length=200)


class FolderAccessEntryOut(BaseModel):
    group_id: UUID
    group_name: str
    app_name: str
    level: AccessLevel


class FolderAccessResponse(BaseModel):
    inherit_access: bool
    #: Where the effective access comes from when this folder inherits.
    inherited_from: FolderCrumb | None
    #: The entries that apply to this folder (its own, or the source's).
    entries: list[FolderAccessEntryOut]


class GroupOption(BaseModel):
    id: UUID
    name: str
    app_name: str


# ── Tags ─────────────────────────────────────────────────────────────────────


class TagCreate(BaseModel):
    category_id: UUID
    name: ReqName64
    color: TagColor | None = None


class TagUpdate(BaseModel):
    name: ReqName64 | None = None
    color: TagColor | None = None


class TagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    category_id: UUID
    name: str
    color: int | None


class TagCategoryCreate(BaseModel):
    name: ReqName64
    sequence: Annotated[int, Field(ge=0, le=9999)] = 10


class TagCategoryUpdate(BaseModel):
    name: ReqName64 | None = None
    sequence: Annotated[int, Field(ge=0, le=9999)] | None = None


class TagCategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    sequence: int
    tags: list[TagResponse]


# ── Documents ────────────────────────────────────────────────────────────────


class VersionResponse(BaseModel):
    id: UUID
    version_no: int
    file_name: str
    mime_type: str
    size_bytes: int
    checksum_sha256: str
    change_note: str | None
    uploaded_by: AuthorMini | None
    uploaded_at: datetime
    purged: bool


class LinkResponse(BaseModel):
    id: UUID
    document_id: UUID
    res_model: str
    res_label: str
    res_id: UUID
    res_name: str | None
    pinned_version_no: int | None
    linked_by: AuthorMini | None
    linked_at: datetime


class DocumentListItem(BaseModel):
    id: UUID
    folder_id: UUID
    folder_name: str
    name: str
    state: str
    owner: AuthorMini | None
    tags: list[TagResponse]
    version_no: int | None
    file_name: str | None
    mime_type: str | None
    size_bytes: int | None
    updated_at: datetime | None
    locked_by: AuthorMini | None
    trashed_at: datetime | None
    trashed_by: AuthorMini | None
    trash_reason: str | None
    purgeable_at: datetime | None
    #: The retention rule that applies, in words (Configuration → Retention).
    retention_rule: str


class DocumentDetail(DocumentListItem):
    description: str | None
    path: list[FolderCrumb]
    #: The caller's level on this document; "read" through a link only.
    level: AccessLevel
    legal_hold: bool
    locked_at: datetime | None
    study_related: bool
    current_version: VersionResponse | None
    versions: list[VersionResponse]
    links: list[LinkResponse]
    created_at: datetime | None
    source: str


class DocumentUpdate(BaseModel):
    name: ReqName255 | None = None
    description: OptLongText = None
    tag_ids: list[UUID] | None = Field(default=None, max_length=50)
    owner_id: UUID | None = None


class DocumentMove(BaseModel):
    folder_id: UUID


class TrashRequest(BaseModel):
    reason: ReqLongText


class BulkMoveRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)
    folder_id: UUID


class BulkTrashRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)
    reason: ReqLongText


class BulkTagRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)
    add_tag_ids: list[UUID] = Field(default_factory=list, max_length=50)
    remove_tag_ids: list[UUID] = Field(default_factory=list, max_length=50)


class AccessLogEntry(BaseModel):
    id: UUID
    action: str
    user: AuthorMini | None
    version_no: int
    occurred_at: datetime
    ip_address: str | None
    via_res_model: str | None
    via_res_id: UUID | None
    #: The record it was opened from, as people read it ("Audit AUD-2026-0002").
    via_label: str | None = None


# ── Links ────────────────────────────────────────────────────────────────────


class LinkCreate(BaseModel):
    document_id: UUID
    res_model: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    res_id: UUID


class LinkedDocument(BaseModel):
    """A record's "Linked documents" row: the link plus what to show."""

    link_id: UUID
    document_id: UUID
    name: str
    state: str
    #: The version the record shows: pinned at signature, or the latest.
    version_id: UUID | None
    version_no: int | None
    latest_version_no: int | None
    pinned: bool
    file_name: str | None
    mime_type: str | None
    size_bytes: int | None
    uploaded_by: AuthorMini | None
    uploaded_at: datetime | None
    linked_by: AuthorMini | None
    linked_at: datetime


class RecordDocuments(BaseModel):
    """A record's "Linked documents" panel: its documents and what the caller
    may do there."""

    #: May link, unlink and upload (the record's own edit right).
    can_edit: bool
    #: Set when the record is closed or signed: links are frozen.
    locked_reason: str | None
    #: The record type files uploads into its own folder.
    can_upload: bool
    documents: list[LinkedDocument]


class RetentionSettingsUpdate(BaseModel):
    trash_retention_days: Annotated[int, Field(ge=1, le=3650)]
    #: None keeps study documents until the study is released.
    study_retention_years: Annotated[int, Field(ge=1, le=100)] | None = None


class RetentionSettingsResponse(BaseModel):
    #: The settings row (its audit trail); None until first saved.
    id: UUID | None
    trash_retention_days: int
    study_retention_years: int | None
    can_edit: bool
    updated_by: AuthorMini | None
    updated_at: datetime | None
