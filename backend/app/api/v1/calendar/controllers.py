import asyncio
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload
from starlette import status

from api.v1.users.models import User
from core.dependencies import CurrentCompany, CurrentUser, DbSession
from core.report_engine import pdf_response, render_pdf
from core.validators import FieldValueError, check_date_order, field_error

from .dependencies import (
    require_calendar_create,
    require_calendar_delete,
    require_calendar_read,
    require_calendar_update,
)
from .filters import CalendarEventFilter
from .models import AttendeeStatus
from .report_contexts import calendar_events_pdf_ctx
from .schemas import (
    AlarmResponse,
    AttendeeResponse,
    CalendarEventCreate,
    CalendarEventListItem,
    CalendarEventResponse,
    CalendarEventUpdate,
    RecurrenceUpdateMode,
)
from .services.events import (
    create_event,
    delete_event,
    event_permission_flags,
    get_actor_calendar_capabilities,
    get_event,
    list_events,
    list_pending_invitations,
    respond_to_invite,
    update_event,
)

router = APIRouter()

# How many people the "People" filter shows side by side.
MAX_CALENDAR_PEOPLE = 20


def _get_live_event(db: Session, event_id: UUID, *, company_id: UUID):
    """The event, or 404 once it has been cancelled.

    Deleting an event only soft-cancels it (history survives), but to the
    user it is gone: opening, editing, re-deleting or answering the invite of
    a cancelled event through Calendar's own routes is "doesn't exist", so a
    stale link shows the not-found state instead of an editable ghost (CB-23,
    CB-27). Service-level ``get_event`` stays unfiltered for the modules that
    manage their own linked events."""
    event = get_event(db, event_id, company_id=company_id)
    if event.is_cancelled is True:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    return event


def _to_response(
    db: Session, event, *, actor_user_id: UUID, capabilities: dict
) -> CalendarEventResponse:
    """Build the full event response, resolving each attendee's email/full_name
    via a join to Users/UserProfile — those fields don't exist on the plain
    CalendarAttendee ORM row, so they can't come from automatic attribute
    serialization."""
    user_ids = {a.user_id for a in event.attendees}
    users = (
        {
            u.id: u
            for u in db.query(User)
            .options(joinedload(User.profile))
            .filter(User.id.in_(user_ids))
        }
        if user_ids
        else {}
    )
    attendees = [
        AttendeeResponse(
            user_id=a.user_id,
            status=a.status,
            is_organizer=a.is_organizer,
            email=users[a.user_id].email if a.user_id in users else None,
            full_name=(
                users[a.user_id].profile.full_name
                if a.user_id in users and users[a.user_id].profile
                else None
            ),
        )
        for a in event.attendees
    ]
    alarms = [
        AlarmResponse(
            id=al.id,
            alarm_type=al.alarm_type,
            minutes_before=al.minutes_before,
            last_fired_at=al.last_fired_at,
        )
        for al in event.alarms
    ]
    can_edit, can_delete = event_permission_flags(event, actor_user_id, capabilities)
    return CalendarEventResponse(
        id=event.id,
        title=event.title,
        description=event.description,
        location=event.location,
        start_at=event.start_at,
        end_at=event.end_at,
        all_day=event.all_day,
        timezone=event.timezone,
        privacy=event.privacy,
        show_as=event.show_as,
        color=event.color,
        allow_overtime=event.allow_overtime,
        res_model=event.res_model,
        res_id=event.res_id,
        owner_id=event.owner_id,
        is_cancelled=event.is_cancelled,
        recurrence_id=event.recurrence_id,
        is_recurrence_base=event.is_recurrence_base,
        is_exception=event.is_exception,
        created_at=event.created_at,
        updated_at=event.updated_at,
        attendees=attendees,
        alarms=alarms,
        can_edit=can_edit,
        can_delete=can_delete,
    )


def _to_list_item(
    event, current_user_id: UUID, *, capabilities: dict
) -> CalendarEventListItem:
    my_status = next(
        (a.status for a in event.attendees if a.user_id == current_user_id), None
    )
    can_edit, can_delete = event_permission_flags(event, current_user_id, capabilities)
    return CalendarEventListItem(
        id=event.id,
        title=event.title,
        start_at=event.start_at,
        end_at=event.end_at,
        all_day=event.all_day,
        color=event.color,
        show_as=event.show_as,
        privacy=event.privacy,
        is_recurring=event.recurrence_id is not None,
        res_model=event.res_model,
        res_id=event.res_id,
        my_status=my_status,
        can_edit=can_edit,
        can_delete=can_delete,
    )


@router.get("/", response_model=list[CalendarEventListItem])
def list_events_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    filter: CalendarEventFilter = Depends(),
    # Show these people's calendars only (the sidebar's "People" filter).
    user_ids: list[UUID] = Query(default=[], max_length=MAX_CALENDAR_PEOPLE),
    _=Depends(require_calendar_read),
):
    events = list_events(
        db,
        company_id=company_id,
        filter=filter,
        current_user_id=current_user.user_id,
        user_ids=user_ids,
    )
    capabilities = get_actor_calendar_capabilities(db, current_user.user_id)
    return [
        _to_list_item(e, current_user.user_id, capabilities=capabilities)
        for e in events
    ]


# Declared before "/{event_id}" so it isn't shadowed by the id route.
@router.get("/my-invitations", response_model=list[CalendarEventListItem])
def my_invitations_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_calendar_read),
):
    events = list_pending_invitations(
        db, company_id=company_id, user_id=current_user.user_id
    )
    capabilities = get_actor_calendar_capabilities(db, current_user.user_id)
    return [
        _to_list_item(e, current_user.user_id, capabilities=capabilities)
        for e in events
    ]


# Declared before "/{event_id}" so it isn't shadowed by the id route.
@router.get("/reports/events")
async def calendar_events_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    user_id: UUID | None = None,
    inline: bool = Query(default=True),
    _=Depends(require_calendar_read),
):
    try:
        check_date_order(
            date_from, date_to, start_label="From", end_label="To", end_field="date_to"
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc
    ctx = await asyncio.to_thread(
        calendar_events_pdf_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        user_id=user_id,
    )
    pdf = await asyncio.to_thread(render_pdf, "calendar/calendar_events.html", ctx)
    return pdf_response(pdf, "calendar-events.pdf", inline=inline)


@router.get("/{event_id}", response_model=CalendarEventResponse)
def get_event_endpoint(
    event_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_calendar_read),
):
    event = _get_live_event(db, event_id, company_id=company_id)
    capabilities = get_actor_calendar_capabilities(db, current_user.user_id)
    return _to_response(
        db, event, actor_user_id=current_user.user_id, capabilities=capabilities
    )


@router.post(
    "/", response_model=CalendarEventResponse, status_code=status.HTTP_201_CREATED
)
def create_event_endpoint(
    data: CalendarEventCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_calendar_create),
):
    event = create_event(db, data, company_id=company_id, owner_id=current_user.user_id)
    capabilities = get_actor_calendar_capabilities(db, current_user.user_id)
    return _to_response(
        db, event, actor_user_id=current_user.user_id, capabilities=capabilities
    )


@router.put("/{event_id}", response_model=CalendarEventResponse)
def update_event_endpoint(
    event_id: UUID,
    data: CalendarEventUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_calendar_update),
):
    _get_live_event(db, event_id, company_id=company_id)
    event = update_event(
        db,
        event_id,
        data,
        company_id=company_id,
        actor_user_id=current_user.user_id,
    )
    capabilities = get_actor_calendar_capabilities(db, current_user.user_id)
    return _to_response(
        db, event, actor_user_id=current_user.user_id, capabilities=capabilities
    )


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event_endpoint(
    event_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    recurrence_update: RecurrenceUpdateMode = Query(
        default=RecurrenceUpdateMode.this_event
    ),
    _=Depends(require_calendar_delete),
):
    _get_live_event(db, event_id, company_id=company_id)
    delete_event(
        db,
        event_id,
        company_id=company_id,
        recurrence_update=recurrence_update,
        actor_user_id=current_user.user_id,
    )
    return None


@router.post("/{event_id}/respond", response_model=CalendarEventResponse)
def respond_to_invite_endpoint(
    event_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    status_value: AttendeeStatus = Query(alias="status"),
    _=Depends(require_calendar_read),
):
    _get_live_event(db, event_id, company_id=company_id)
    respond_to_invite(
        db, event_id, current_user.user_id, status_value, company_id=company_id
    )
    event = get_event(db, event_id, company_id=company_id)
    capabilities = get_actor_calendar_capabilities(db, current_user.user_id)
    return _to_response(
        db, event, actor_user_id=current_user.user_id, capabilities=capabilities
    )
