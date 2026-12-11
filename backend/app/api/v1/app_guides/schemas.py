from datetime import datetime

from pydantic import BaseModel


class AppUserGuideResponse(BaseModel):
    app_name: str
    file_name: str | None = None
    uploaded_at: datetime | None = None
    uploaded_by_email: str | None = None

    class Config:
        from_attributes = True
