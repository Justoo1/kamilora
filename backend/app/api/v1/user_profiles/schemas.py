from uuid import UUID

from pydantic import BaseModel, Field


class UserProfileBase(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)


class UserProfileCreate(UserProfileBase):
    user_id: UUID


class UserProfileUpdate(UserProfileBase):
    pass


class UserProfileResponse(UserProfileBase):
    id: UUID
    picture: str | None

    class Config:
        from_attributes = True
