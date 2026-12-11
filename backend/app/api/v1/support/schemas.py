from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import SlackSyncStatus, SupportTicketStatus


class TicketCreate(BaseModel):
    # Trim first, so a whitespace-only subject/description gets the normal
    # "<Field> is required." message instead of saving a blank ticket.
    model_config = ConfigDict(str_strip_whitespace=True)

    # 255 = SupportTicket.subject's column length (CB-10).
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1)


class TicketListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject: str
    status: SupportTicketStatus
    slack_sync_status: SlackSyncStatus
    created_at: datetime
    updated_at: datetime


class TicketDetail(TicketListItem):
    pass


class TicketStatusUpdate(BaseModel):
    status: SupportTicketStatus


class TicketMessageCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    body: str = Field(min_length=1)


class AttachmentUploadResponse(BaseModel):
    url: str
