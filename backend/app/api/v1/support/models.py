"""Support tickets — in-app issue reports that sync to a shared Slack channel.

A ticket's conversation is a plain Chatter thread (see ``api.v1.chatter``); this
module only owns ticket identity/status and the Slack-sync bookkeeping. Every
region runs its own Slack app/bot against the same shared private channel (all
4 bots are members), so every region's copy of the Slack Events webhook
receives every reply — ``(slack_channel_id, slack_thread_ts)`` is what lets a
region recognise a ticket it actually owns and ignore the rest.
"""

import enum

from sqlalchemy import (
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel


class SupportTicketStatus(str, enum.Enum):
    open = "open"
    resolved = "resolved"
    closed = "closed"


class SlackSyncStatus(str, enum.Enum):
    pending = "pending"
    posted = "posted"
    failed = "failed"


class SupportTicket(Chattered, BaseModel):
    __tablename__ = "support_tickets"
    __chatter_model__ = "support_tickets"
    # Free automatic "Status: open → resolved" thread entry on every status change.
    __chatter_track__: dict[str, str] = {"status": "Status"}

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    subject = Column(String(255), nullable=False)
    status = Column(
        Enum(SupportTicketStatus, name="support_ticket_status"),
        nullable=False,
        default=SupportTicketStatus.open,
    )
    # Chatter has no ownership concept — this column is what "own tickets only"
    # filters on. SET NULL (not CASCADE) so a departed user's ticket history survives.
    # Indexed via __table_args__ below (not index=True here, to avoid a duplicate).
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    slack_channel_id = Column(String(32), nullable=True)
    slack_thread_ts = Column(String(32), nullable=True)
    slack_sync_status = Column(
        Enum(SlackSyncStatus, name="support_slack_sync_status"),
        nullable=False,
        default=SlackSyncStatus.pending,
    )
    # Last Slack error, for logs/debugging only — never shown to the end user.
    slack_sync_error = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "slack_channel_id", "slack_thread_ts", name="uq_support_ticket_slack_thread"
        ),
        Index("ix_support_tickets_created_by", "created_by"),
    )


class SupportSlackInboundEvent(BaseModel):
    """Idempotency log for inbound Slack Events — every region receives every
    channel event, and Slack itself may redeliver, so every processed event_id
    is recorded exactly once regardless of what it resolved to."""

    __tablename__ = "support_slack_inbound_events"

    slack_event_id = Column(String(64), nullable=False, unique=True, index=True)
    ticket_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_tickets.id", ondelete="SET NULL"),
        nullable=True,
    )
    processed_at = Column(DateTime(timezone=True), nullable=True)


class SupportSlackUserCache(BaseModel):
    """Caches a Slack user's display name so a reply doesn't call users.info
    on every single message."""

    __tablename__ = "support_slack_user_cache"

    slack_user_id = Column(String(32), nullable=False, unique=True, index=True)
    display_name = Column(String(255), nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=True)


register_chatter_model(SupportTicket, app_name="support", title_field="subject")
