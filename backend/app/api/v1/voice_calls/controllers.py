"""Calls API (``/voice_calls/...``). Like the chat, every signed-in user may call people in their own
company; there are no extra permission groups."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query
from starlette import status

from core.dependencies import CurrentCompany, CurrentUser, DbSession

from . import services
from .schemas import AnswerIn, BeatIn, CallIn, EndIn, InviteIn, SignalIn

router = APIRouter()


@router.get("/ice")
def ice(user: CurrentUser):
    """Where the browsers look for a route to each other (STUN / the company's TURN relay)."""
    return services.ice_servers(user.user_id)


@router.get("/people")
def people(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    q: str | None = Query(None, max_length=100),
    ids: list[UUID] | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
):
    """People who could be called: online first; whether each is on another call."""
    return services.people(db, company_id, user.user_id, q, ids, limit)


@router.post("/calls", status_code=status.HTTP_201_CREATED)
def start(data: CallIn, db: DbSession, company_id: CurrentCompany, user: CurrentUser):
    return services.start(
        db, company_id, user.user_id, data.callee_ids, data.tab_id, data.video
    )


@router.get("/calls")
def recent(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    limit: int = Query(20, ge=1, le=100),
):
    return services.recent(db, company_id, user.user_id, limit)


@router.post("/calls/{call_id}/invite")
def invite(
    call_id: UUID,
    data: InviteIn,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    return services.invite(
        db, company_id, user.user_id, call_id, data.user_ids, data.video
    )


@router.post("/calls/{call_id}/answer")
def answer(
    call_id: UUID,
    data: AnswerIn,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    return services.answer(db, company_id, user.user_id, call_id, data.tab_id)


@router.post("/calls/{call_id}/end")
def end(
    call_id: UUID,
    data: EndIn,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    return services.end(db, company_id, user.user_id, call_id, data.reason, data.tab_id)


@router.post("/calls/{call_id}/beat", status_code=status.HTTP_204_NO_CONTENT)
def beat(
    call_id: UUID,
    data: BeatIn,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    """The tab on the call checks in, so a closed or crashed tab can be taken off it."""
    services.beat(db, company_id, user.user_id, call_id, data.tab_id)


@router.post("/calls/{call_id}/signal", status_code=status.HTTP_204_NO_CONTENT)
def signal(
    call_id: UUID,
    data: SignalIn,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    services.signal(
        db, company_id, user.user_id, call_id, data.to, data.kind, data.data
    )
