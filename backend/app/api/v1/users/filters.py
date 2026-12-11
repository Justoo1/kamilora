from pydantic import BaseModel, EmailStr


class UserFilterParams(BaseModel):
    email: EmailStr | None
    username: str | None
    is_active: bool | None
    is_email_verified: bool | None
