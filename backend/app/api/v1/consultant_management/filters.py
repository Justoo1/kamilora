from uuid import UUID

from pydantic import BaseModel, Field

from .models import ConsultantStatus


class ConsultantFilter(BaseModel):
    status: ConsultantStatus | None = None
    manager_id: UUID | None = None
    partner_id: UUID | None = None
    tag_id: UUID | None = None
    q: str | None = Field(default=None, max_length=255)
    # A column key from services.CONSULTANT_SORT_COLUMNS, "-"-prefixed for
    # descending ("-name"). Unknown/blank → the default order (name A→Z).
    sort: str | None = Field(default=None, max_length=64)
