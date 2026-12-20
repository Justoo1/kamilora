from uuid import UUID

from pydantic import BaseModel, field_validator


class SecurityGroupResponse(BaseModel):
    id: UUID
    name: str
    app_name: str
    permissions: list[str]
    # A built-in group (from the apps themselves): shared, can't be changed.
    built_in: bool = False

    model_config = {"from_attributes": True}

    @field_validator("permissions", mode="before")
    def normalize_permissions(cls, v: str | list[str]):
        """Allow permissions to be stored as a comma-separated string in the DB."""
        if isinstance(v, str):
            return [p.strip() for p in v.split(",") if p.strip()]
        return v


class CreateSecurityGroupRequest(BaseModel):
    name: str
    app_name: str
    permissions: list[str]


class UpdateSecurityGroupRequest(BaseModel):
    name: str | None = None
    app_name: str | None = None
    permissions: list[str] | None = None
