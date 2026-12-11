"""Chatter HTTP API.

Every endpoint inherits the parent record's RBAC: the ``res_model`` is resolved to its
registered ``app_name`` and ``require_permission(app_name, [...])`` is run imperatively
(the app_name is dynamic, so it cannot be a static ``Depends``). An unregistered
``res_model`` is a 404 before any permission check.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from starlette import status

from api.v1.auth.dependencies import require_permission
from api.v1.users.models import User
from core.dependencies import CurrentCompany, CurrentUser, DbSession

from . import activities, services
from .models import MessageType
from .schemas import (
    ActivityCreate,
    ActivityDone,
    ActivityResponse,
    ActivityTypeResponse,
    ActivityUpdate,
    FollowerCreate,
    FollowerResponse,
    MessageCreate,
    MessageResponse,
    ThreadCount,
)

router = APIRouter()


async def _authorize(
    *,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    res_model: str,
    res_id: UUID | None = None,
):
    """Resolve res_model → app_name (404 if unknown), then enforce that app's RBAC
    and — for row-scoped models — that this particular record is visible.

    Two gates, because a verb and a row are different questions. `read_actions`
    answers "may you use this module's threads at all", and ANY one of them is
    enough: an invited SOP reviewer holds `read_external`, never `read`, so
    demanding `read` shut them out of the activity log entirely. `visible_to`
    then answers "may you see THIS record", which is what stops the same
    reviewer reading the thread of a document they cannot open.
    """
    meta = services.resolve_meta(res_model)

    allowed = False
    denied: HTTPException | None = None
    for app_name in (meta.app_name, *meta.also_apps):
        for action in meta.read_actions:
            checker = require_permission(app_name, [action])
            try:
                await checker(request=request, current_user=current_user, db=db)
                allowed = True
                break
            except HTTPException as exc:
                denied = denied or exc
        if allowed:
            break
    if not allowed and denied is not None:
        raise denied

    # 404 rather than 403, matching how the owning module hides rows: a record
    # you may not see should not be distinguishable from one that does not exist.
    if (
        res_id is not None
        and meta.visible_to is not None
        and not meta.visible_to(db, res_id, current_user.user_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Record not found"
        )

    return meta


# ── Messages ──────────────────────────────────────────────────────────────────


@router.get("/{res_model}/{res_id}/messages", response_model=list[MessageResponse])
async def list_messages_endpoint(
    res_model: str,
    res_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    limit: int = Query(default=50, ge=1, le=200),
    before: datetime | None = Query(default=None),
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return services.list_thread(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        limit=limit,
        before=before,
    )


@router.get("/{res_model}/{res_id}/messages/count", response_model=ThreadCount)
async def count_messages_endpoint(
    res_model: str,
    res_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return ThreadCount(
        total=services.count_thread(
            db, res_model=res_model, res_id=res_id, company_id=company_id
        )
    )


@router.post(
    "/{res_model}/{res_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_message_endpoint(
    res_model: str,
    res_id: UUID,
    data: MessageCreate,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return services.post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=current_user.user_id,
        data=data,
        # As in Odoo: a Comment notifies the record's followers, a Log note is
        # a quiet record that notifies only the people it @mentions.
        notify_followers=data.message_type != MessageType.note,
    )


@router.delete("/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_message_endpoint(
    message_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    # Authorisation here is author-or-admin (handled in the service); no res_model in
    # the path to resolve a parent app from.
    user = db.query(User).filter(User.id == current_user.user_id).first()
    services.delete_message(
        db,
        message_id=message_id,
        company_id=company_id,
        user_id=current_user.user_id,
        is_admin=bool(user and user.is_admin),
    )


# ── Followers ──────────────────────────────────────────────────────────────────


@router.get("/{res_model}/{res_id}/followers", response_model=list[FollowerResponse])
async def list_followers_endpoint(
    res_model: str,
    res_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return services.list_followers(
        db, res_model=res_model, res_id=res_id, company_id=company_id
    )


@router.post("/{res_model}/{res_id}/followers", response_model=list[FollowerResponse])
async def add_follower_endpoint(
    res_model: str,
    res_id: UUID,
    data: FollowerCreate,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return services.add_follower(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        user_id=data.user_id,
    )


@router.delete(
    "/{res_model}/{res_id}/followers/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_follower_endpoint(
    res_model: str,
    res_id: UUID,
    user_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    services.remove_follower(
        db, res_model=res_model, res_id=res_id, company_id=company_id, user_id=user_id
    )


# ── Scheduled activities ──────────────────────────────────────────────────────


@router.get("/activity-types", response_model=list[ActivityTypeResponse])
def list_activity_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = Query(False),
):
    return activities.list_activity_types(
        db, company_id, include_inactive=include_inactive
    )


@router.get("/activities", response_model=list[ActivityResponse])
def list_my_activities_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    mine: bool = Query(
        True, description="Always the signed-in user's; kept for the contract."
    ),
    state: list[str] | None = Query(
        None, description="overdue, today, planned (the default three), done, cancelled"
    ),
    res_model: str | None = Query(None, max_length=64),
):
    return activities.list_my_activities(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        states=state,
        res_model=res_model,
    )


@router.get("/{res_model}/{res_id}/activities", response_model=list[ActivityResponse])
async def list_record_activities_endpoint(
    res_model: str,
    res_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    include_closed: bool = Query(False),
):
    meta = await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    services.require_record(db, meta, res_id, company_id)
    return activities.list_record_activities(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        include_closed=include_closed,
    )


@router.post(
    "/{res_model}/{res_id}/activities",
    response_model=ActivityResponse,
    status_code=status.HTTP_201_CREATED,
)
async def schedule_activity_endpoint(
    res_model: str,
    res_id: UUID,
    body: ActivityCreate,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    meta = await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=res_model,
        res_id=res_id,
    )
    return activities.schedule_activity(
        db,
        meta,
        res_id=res_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        data=body,
    )


async def _activity_for_write(request, db, company_id, current_user, activity_id: UUID):
    """The activity, once the caller may read the record it sits on."""
    activity = activities.get_activity_or_404(db, activity_id, company_id)
    await _authorize(
        request=request,
        db=db,
        current_user=current_user,
        res_model=activity.res_model,
        res_id=activity.res_id,
    )
    return activity


@router.patch("/activities/{activity_id}", response_model=ActivityResponse)
async def update_activity_endpoint(
    activity_id: UUID,
    body: ActivityUpdate,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    activity = await _activity_for_write(
        request, db, company_id, current_user, activity_id
    )
    return activities.update_activity(
        db, activity, actor_id=current_user.user_id, data=body
    )


@router.post("/activities/{activity_id}/done", response_model=ActivityResponse)
async def mark_activity_done_endpoint(
    activity_id: UUID,
    body: ActivityDone,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    activity = await _activity_for_write(
        request, db, company_id, current_user, activity_id
    )
    return activities.mark_done(db, activity, actor_id=current_user.user_id, data=body)


@router.post("/activities/{activity_id}/cancel", response_model=ActivityResponse)
async def cancel_activity_endpoint(
    activity_id: UUID,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    activity = await _activity_for_write(
        request, db, company_id, current_user, activity_id
    )
    return activities.cancel_activity(db, activity, actor_id=current_user.user_id)
