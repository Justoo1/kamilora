from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class CallIn(BaseModel):
    # Who to ring: one person (``callee_id``) or several (``callee_ids``, up to nine) - owner, 2026-12-02.
    callee_id: UUID | None = None
    callee_ids: list[UUID] = Field(default_factory=list, max_length=20)
    tab_id: str = Field(min_length=1, max_length=64)
    video: bool = False  # a video call: the caller's camera is on from the start

    @model_validator(mode="after")
    def _who(self):
        if self.callee_id is not None and self.callee_id not in self.callee_ids:
            self.callee_ids = [self.callee_id, *self.callee_ids]
        return self


class InviteIn(BaseModel):
    user_ids: list[UUID] = Field(min_length=1, max_length=20)
    video: bool = False


class AnswerIn(BaseModel):
    tab_id: str = Field(min_length=1, max_length=64)


class EndIn(BaseModel):
    # hangup: leave the call; decline: say no when rung; cancel: the caller stops it ringing;
    # no_answer: nobody answered in time; failed: the connection could not be made or was lost.
    reason: Literal["hangup", "decline", "cancel", "no_answer", "failed"]
    # The tab leaving: ignored when another tab of the same person holds the call (services.end).
    tab_id: str | None = Field(None, max_length=64)


class BeatIn(BaseModel):
    tab_id: str = Field(min_length=1, max_length=64)


class SignalIn(BaseModel):
    # Who it is for (another person on the call). Left out only for "state", which goes to everyone.
    to: UUID | None = None
    # state: {"video": bool, "screen": bool, "muted": bool} - camera, screen sharing, microphone
    kind: Literal["offer", "answer", "ice", "state"]
    data: dict[str, Any]
