"""Chatter — Odoo-``mail``-style record-attached discussion threads.

This is *infrastructure*, not an end-user app: any business record (a partner, an
invoice, an employee…) opts into a Chatter thread and gets followers, manual
comments/notes, and automatic field-change tracking ("Status: Draft → Posted").

Four tables, all extending ``BaseModel`` (so each carries ``company_id`` +
timestamps):

- ``Message``          — one entry in a record's thread (comment / note / tracking).
- ``MessageTrackingValue`` — the per-field old→new rows of a ``tracking`` message.
- ``Follower``         — a user following a record (drives who gets notified).
- ``MessageNotification`` — one row per recipient of a message; powers the Synapse inbox.

**Polymorphic target, on purpose cascade-free.** A message points at its parent
record by ``(res_model, res_id)`` *strings/uuid* with **no** foreign key. Deleting
the parent record therefore never deletes its thread — the discussion history is
preserved for audit, matching the platform-wide "no cascade deletes on domain
records" rule. The only ``CASCADE`` here is from a ``Message`` to the rows it *owns*
(its tracking values and notifications), mirroring Synapse's owned-children pattern.
``author_id`` keeps ``SET NULL`` so a message survives its author being removed.
"""

import enum

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class MessageType(str, enum.Enum):
    comment = "comment"  # a user-visible message (the default in the composer)
    note = "note"  # an internal log note (not sent to non-follower customers)
    tracking = "tracking"  # auto-generated "Field: old → new" system entry


def _current_via() -> str | None:
    from core.context import current_actor_via

    return current_actor_via.get()


class Message(BaseModel):
    __tablename__ = "chatter_messages"
    __table_args__ = (
        Index("ix_chatter_messages_record", "res_model", "res_id", "created_at"),
    )

    # Polymorphic target — intentionally NOT a foreign key (see module docstring).
    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)

    # Null for system-authored (e.g. tracking) messages with no acting user.
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    message_type = Column(
        Enum(MessageType, name="chatter_message_type"),
        nullable=False,
        default=MessageType.comment,
    )
    body = Column(Text, nullable=True)  # null for pure tracking messages
    # Internal notes/log entries are hidden from non-internal (customer) viewers.
    is_internal = Column(Boolean, nullable=False, default=False)
    # Written by a module's own code as its audit trail ("Version 2 uploaded",
    # "State: Draft → QA Review"), not typed by a person. Never deletable, by
    # its author or an admin (QA rule CB-26) — a person's own comment or note
    # stays theirs to delete.
    is_system = Column(Boolean, nullable=False, default=False, server_default="false")
    # "ai_assistant" when the change behind this entry was made through the AI
    # assistant (the author is still the user who approved it); null for the
    # ordinary UI. Filled from core.context.current_actor_via at insert.
    via = Column(String(32), nullable=True, default=_current_via)

    tracking_values = relationship(
        "MessageTrackingValue",
        back_populates="message",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    notifications = relationship(
        "MessageNotification",
        back_populates="message",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )


class MessageTrackingValue(BaseModel):
    __tablename__ = "chatter_tracking_values"

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chatter_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    field_name = Column(String(128), nullable=False)
    field_label = Column(String(255), nullable=False)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    field_type = Column(String(32), nullable=True)

    message = relationship("Message", back_populates="tracking_values")


class Follower(BaseModel):
    __tablename__ = "chatter_followers"
    __table_args__ = (
        UniqueConstraint("res_model", "res_id", "user_id", name="uq_chatter_follower"),
        Index("ix_chatter_followers_record", "res_model", "res_id"),
    )

    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class MessageNotification(BaseModel):
    __tablename__ = "chatter_notifications"
    __table_args__ = (Index("ix_chatter_notifications_user", "user_id", "is_read"),)

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chatter_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_read = Column(Boolean, nullable=False, default=False)
    is_starred = Column(Boolean, nullable=False, default=False)

    message = relationship("Message", back_populates="notifications")


# ── Scheduled activities (2026-10, CRM rebuild stage B) ──────────────────────
#
# Odoo's ``mail.activity``: a next step with a due date, on any record that
# has a thread — a call to make, an email to send, a meeting, a to-do — for
# one person. Opt-in per page: the backend serves them for every registered
# model; a page shows the panel only when it passes ``activities`` to the
# shared <Chatter>. Done and cancelled activities leave a note on the thread
# (the way Odoo's "Activities done" subtype did) and stay here for the
# analysis; the panel shows the open ones.


class ActivityStatus(str, enum.Enum):
    planned = "planned"
    done = "done"
    cancelled = "cancelled"


class ChatterActivityType(BaseModel):
    """Call / Email / Meeting / To-do, seeded per company (``seed.py``);
    managers may add their own. ``icon`` is a lucide icon name the panel
    knows; anything else falls back to a generic one."""

    __tablename__ = "chatter_activity_types"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_chatter_activity_type_name"),
    )

    name = Column(String(64), nullable=False)
    icon = Column(String(32), nullable=True)
    sequence = Column(Integer, nullable=False, default=0, server_default=text("0"))
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class ChatterActivity(BaseModel):
    __tablename__ = "chatter_activities"
    __table_args__ = (
        Index("ix_chatter_activities_record", "res_model", "res_id", "status"),
        Index("ix_chatter_activities_assignee", "assignee_id", "status", "due_on"),
    )

    # Polymorphic target, as for messages: no FK, no cascade from the record.
    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)

    activity_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chatter_activity_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    summary = Column(String(255), nullable=True)
    note = Column(Text, nullable=True)
    #: The day it is due; the state (overdue / today / planned) is read off it.
    due_on = Column(Date, nullable=False)
    assignee_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status = Column(
        Enum(ActivityStatus, name="chatter_activity_status"),
        nullable=False,
        default=ActivityStatus.planned,
        server_default=ActivityStatus.planned.value,
    )
    done_at = Column(DateTime(timezone=True), nullable=True)
    done_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    feedback = Column(Text, nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    #: The last day the reminder task told the assignee about it — once on the
    #: due day, then every third day while it stays open (``tasks.py``).
    reminded_on = Column(Date, nullable=True)

    activity_type = relationship(ChatterActivityType, lazy="joined")
    assignee = relationship("User", foreign_keys=[assignee_id], lazy="joined")
    created_by = relationship("User", foreign_keys=[created_by_id], lazy="joined")
