from enum import Enum
from uuid import UUID

from pydantic import BaseModel, Field

from .models import PartnerType


class PartnerSortField(str, Enum):
    name_asc = "name_asc"
    name_desc = "name_desc"
    created_at_asc = "created_at_asc"
    created_at_desc = "created_at_desc"


class PartnerFilter(BaseModel):
    type: PartnerType | None = None
    is_customer: bool | None = None
    is_vendor: bool | None = None
    is_active: bool | None = None
    include_inactive: bool = False
    country: str | None = Field(default=None, max_length=100)
    tag_id: UUID | None = None
    q: str | None = Field(default=None, max_length=255)
    sort: PartnerSortField = PartnerSortField.name_asc
