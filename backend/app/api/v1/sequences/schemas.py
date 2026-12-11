from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from .models import SequenceImplementation, SequenceRestartPeriod


class SequenceCreate(BaseModel):
    name: str
    code: str | None = None
    implementation: SequenceImplementation = SequenceImplementation.standard
    active: bool = True
    prefix: str = ""
    suffix: str = ""
    number_next: int = 1
    number_increment: int = 1
    padding: int = 0
    company_id: UUID | None = None
    restart_number: SequenceRestartPeriod = SequenceRestartPeriod.false

    @field_validator("number_increment")
    @classmethod
    def validate_nonzero(cls, v):
        if v == 0:
            raise ValueError("number_increment must not be 0")
        return v


class SequenceUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    implementation: SequenceImplementation | None = None
    active: bool | None = None
    prefix: str | None = None
    suffix: str | None = None
    number_next: int | None = None
    number_increment: int | None = None
    padding: int | None = None
    company_id: UUID | None = None
    restart_number: SequenceRestartPeriod | None = None

    @field_validator("number_increment")
    @classmethod
    def validate_nonzero(cls, v):
        if v is not None and v == 0:
            raise ValueError("number_increment must not be 0")
        return v


class SequenceResponse(BaseModel):
    id: UUID
    name: str
    code: str | None
    implementation: SequenceImplementation
    active: bool
    prefix: str
    suffix: str
    number_next: int
    number_increment: int
    padding: int
    company_id: UUID | None
    restart_number: SequenceRestartPeriod
    next_number_preview: int | None = None
    next_number_formatted_preview: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SequenceDrawResponse(BaseModel):
    number: int
    formatted: str
