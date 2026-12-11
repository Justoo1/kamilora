import re
from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .models import PartnerType


class TagSummary(BaseModel):
    id: UUID
    name: str
    color: str | None = None

    model_config = ConfigDict(from_attributes=True)


_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _validate_hex_color(value: str | None) -> str | None:
    if value is None:
        return value
    if not _HEX_COLOR.match(value):
        raise ValueError("color must be a 6-digit hex string like #22c55e")
    return value


def _validate_name(value: str | None) -> str | None:
    if value is None:
        return value
    stripped = value.strip()
    if not stripped:
        raise ValueError("name must not be blank or whitespace-only")
    return stripped


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    color: str | None = Field(default=None, max_length=7)

    @field_validator("color")
    @classmethod
    def _hex(cls, v):
        return _validate_hex_color(v)


class TagUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    color: str | None = Field(default=None, max_length=7)

    @field_validator("color")
    @classmethod
    def _hex(cls, v):
        return _validate_hex_color(v)


class TagResponse(BaseModel):
    id: UUID
    name: str
    color: str | None = None
    partner_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class PartnerSummary(BaseModel):
    id: UUID
    name: str
    partner_type: PartnerType

    model_config = ConfigDict(from_attributes=True)


class UserSummary(BaseModel):
    id: UUID
    email: EmailStr

    model_config = ConfigDict(from_attributes=True)


class PartnerBase(BaseModel):
    partner_type: PartnerType = PartnerType.individual
    name: str = Field(min_length=1, max_length=255)
    ref: str | None = Field(default=None, max_length=64)
    is_customer: bool = False
    is_vendor: bool = False
    parent_id: UUID | None = None
    job_position: str | None = Field(default=None, max_length=128)

    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=32)
    mobile: str | None = Field(default=None, max_length=32)
    website: str | None = Field(default=None, max_length=2048)

    address_line1: str | None = Field(default=None, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, max_length=100)

    currency: str = Field(default="USD", min_length=3, max_length=3)
    tax_id: str | None = Field(default=None, max_length=64)
    payment_terms: int | None = None

    user_id: UUID | None = None
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _validate_name(v)


class PartnerCreate(PartnerBase):
    # §4.14: a company's pricelist can be chosen as it is created; a child
    # contact takes its company's and may not send one.
    pricelist_id: UUID | None = None


class PartnerUpdate(BaseModel):
    partner_type: PartnerType | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)
    ref: str | None = Field(default=None, max_length=64)
    is_customer: bool | None = None
    is_vendor: bool | None = None
    parent_id: UUID | None = None
    job_position: str | None = Field(default=None, max_length=128)

    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=32)
    mobile: str | None = Field(default=None, max_length=32)
    website: str | None = Field(default=None, max_length=2048)

    address_line1: str | None = Field(default=None, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, max_length=100)

    currency: str | None = Field(default=None, min_length=3, max_length=3)
    tax_id: str | None = Field(default=None, max_length=64)
    payment_terms: int | None = None

    user_id: UUID | None = None
    notes: str | None = None
    # §4.14 (Phase 2): commercial field — parent companies only; children
    # inherit via propagation. Must reference an ACTIVE in-tenant pricelist.
    pricelist_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _validate_name(v)


class PartnerListItem(BaseModel):
    id: UUID
    partner_type: PartnerType
    name: str
    ref: str | None = None
    is_customer: bool
    is_vendor: bool
    email: EmailStr | None = None
    phone: str | None = None
    country: str | None = None
    is_active: bool
    parent: PartnerSummary | None = None
    tags: list[str] = []

    model_config = ConfigDict(from_attributes=True)


class PartnerResponse(PartnerBase):
    id: UUID
    is_active: bool
    pricelist_id: UUID | None = None  # §4.14 — stored (commercial) value
    # §5.5 resolution result (read-time; children show the parent's value).
    resolved_pricelist_id: UUID | None = None
    resolved_pricelist_name: str | None = None
    created_at: datetime
    updated_at: datetime
    parent: Optional["PartnerSummary"] = None
    children_count: int = 0
    children: list["PartnerSummary"] = []
    tags: list[TagSummary] = []
    user: UserSummary | None = None

    model_config = ConfigDict(from_attributes=True)


class ChildPartner(BaseModel):
    id: UUID
    name: str
    job_position: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    mobile: str | None = None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class LinkUserRequest(BaseModel):
    user_id: UUID


class SetTagsRequest(BaseModel):
    tag_ids: list[UUID]
