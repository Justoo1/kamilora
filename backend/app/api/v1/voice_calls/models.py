"""Call log (prefix ``vc_``). No audio or video is ever stored."""

from __future__ import annotations

from sqlalchemy import Column, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from core.model import BaseModel


class VoiceCall(BaseModel):
    """One call of the same company: two people, or a group of up to ten (owner, 2026-12-02).
    ``caller_id`` started it; ``callee_id`` is the first person rung (who is on the call is in
    ``VoiceParticipant``)."""

    __tablename__ = "vc_calls"

    caller_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    callee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # ringing (nobody has answered yet) | answered (in progress) | ended | declined | missed | cancelled | failed
    status = Column(String(16), nullable=False, server_default="ringing")
    answered_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    ended_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class VoiceParticipant(BaseModel):
    """One person on a call: rung, on it, or no longer."""

    __tablename__ = "vc_participants"

    call_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vc_calls.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # ringing | joined | declined | missed | left | cancelled (the call ended while it rang)
    status = Column(String(16), nullable=False, server_default="ringing")
    invited_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    rung_at = Column(DateTime(timezone=True), nullable=True)
    joined_at = Column(DateTime(timezone=True), nullable=True)
    left_at = Column(DateTime(timezone=True), nullable=True)
    # The browser tab that holds this person's place on the call, and when it last checked in
    # (``services.beat``). Only that tab can leave for them while it is still checking in.
    tab_id = Column(String(64), nullable=True)
    seen_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("call_id", "user_id", name="uq_vc_participant"),)
