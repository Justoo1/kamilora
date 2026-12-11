from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class DocumentSortField(str, Enum):
    name_asc = "name_asc"
    name_desc = "name_desc"
    created_at_asc = "created_at_asc"
    created_at_desc = "created_at_desc"
    code_asc = "code_asc"


class ReviewStatus(str, Enum):
    current = "current"
    due_soon = "due_soon"  # review window open: due within 3 months
    overdue = "overdue"  # review due date (effective + 2 years) has passed
    no_review_date = "no_review_date"  # no approved version with an effective date


class CustomFilterField(str, Enum):
    name = "name"
    type_id = "type_id"
    owner_id = "owner_id"
    review_status = "review_status"
    active = "active"
    created_at = "created_at"
    effective_date = "effective_date"


class CustomFilterOperator(str, Enum):
    equals = "equals"
    not_equals = "not_equals"
    contains = "contains"
    not_contains = "not_contains"
    before = "before"
    after = "after"
    is_empty = "is_empty"
    is_not_empty = "is_not_empty"


class CustomFilterCondition(BaseModel):
    field: CustomFilterField
    operator: CustomFilterOperator
    # Generic string value — parsed per the field's real type (UUID/bool/date)
    # when the condition is evaluated. Not required for is_empty/is_not_empty.
    value: str | None = None


class CustomFilterPayload(BaseModel):
    conditions: list[CustomFilterCondition] = Field(default_factory=list)
    combinator: Literal["and", "or"] = "and"


class DocumentFilter(BaseModel):
    type_id: UUID | None = None
    owner_id: UUID | None = None
    active: bool | None = None
    is_internal: bool | None = None
    q: str | None = Field(default=None, max_length=255)
    review_status: ReviewStatus | None = None
    sort: DocumentSortField = DocumentSortField.name_asc
    # JSON-encoded CustomFilterPayload — a nested list doesn't fit query
    # params cleanly, and this stays a GET endpoint (Depends()-driven).
    custom_filter: str | None = None
