from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from api.v1.chatter.schemas import AuthorMini


class AttachmentResponse(BaseModel):
    id: UUID
    res_model: str
    res_id: UUID
    res_name: str | None = None
    file_name: str
    mime_type: str
    size_bytes: int
    uploaded_by: AuthorMini | None = None
    created_at: datetime


class BulkDeleteAttachmentsRequest(BaseModel):
    ids: list[UUID]


class AttachmentDetailResponse(AttachmentResponse):
    """Every column on the row -- the Settings → Technical admin form view.
    The list/per-record endpoints stay on the narrower ``AttachmentResponse``;
    the storage internals here are only ever shown to a platform admin."""

    updated_at: datetime
    storage_backend: str
    storage_key: str
    checksum_sha256: str
