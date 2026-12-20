"""Event CRUD, hard-block attendee-conflict enforcement, and the generic
integration hook (``create_event_for_record``) other modules call to attach
their own scheduled items to the calendar engine — mirroring how
facility_reservation inherited Odoo's base ``calendar.event`` instead of
reimplementing scheduling.
"""

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.users.models import User
from core.db import safe_commit
from core.search import ilike_any
from core.validators import FieldValueError, field_error

from ..filters import CalendarEventFilter
from ..models import (
    AttendeeStatus,
    CalendarAlarm,
    CalendarAttendee,
    CalendarEvent,
    ShowAs,
)
from ..schemas import (
    AlarmCreate,
    CalendarEventCreate,
    CalendarEventUpdate,
    check_event_times,
)
from .notifications import notify_cancelled, notify_invite

# Groups exempt from the "own events only" restriction Calendar User is held
# to — they can update/delete any event in the company.
_ELEVATED_CALENDAR_GROUPS = {"Calendar Manager", "Calendar Admin"}


def _can_manage_any_event(db: Session, user_id: UUID) -> bool:
    user = db.query(User).filter(User.id == user_id).first()
    if user and user.is_admin:
        return True
    return (
        db.query(SecurityGroup)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(
            UserGroup.user_id == user_id,
            SecurityGroup.app_name == "calendar",
            SecurityGroup.name.in_(_ELEVATED_CALENDAR_GROUPS),
        )
        .first()
        is not None
    )


def get_actor_calendar_capabilities(db: Session, actor_user_id: UUID) -> dict:
    """What `actor_user_id` may do to calendar events in general, for
    annotating list/detail responses with per-event `can_edit`/`can_delete`
    flags. Computed once per request and combined with each event's
    `owner_id` — mirrors the enforcement in `_enforce_own_event`."""
    user = db.query(User).filter(User.id == actor_user_id).first()
    if user and user.is_admin:
        return {"elevated": True, "can_update": True, "can_delete": True}
    groups = (
        db.query(SecurityGroup)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(
            UserGroup.user_id == actor_user_id, SecurityGroup.app_name == "calendar"
        )
        .all()
    )
    rights = set()
    for g in groups:
        rights.update((g.permissions or "").split(","))
    return {
        "elevated": any(g.name in _ELEVATED_CALENDAR_GROUPS for g in groups),
        "can_update": "update" in rights,
        "can_delete": "delete" in rights,
    }


def event_permission_flags(
    event: CalendarEvent, actor_user_id: UUID, capabilities: dict
) -> tuple[bool, bool]:
    manage_any = capabilities["elevated"] or event.owner_id == actor_user_id
    return (
        manage_any and capabilities["can_update"],
        manage_any and capabilities["can_delete"],
    )


def _enforce_own_event(db: Session, event: CalendarEvent, actor_user_id: UUID) -> None:
    if event.owner_id == actor_user_id:
        return
    if _can_manage_any_event(db, actor_user_id):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You can only modify events you own",
    )


# ── Attendee validation & conflict enforcement ───────────────────────────────


def _validate_attendees(db: Session, *, user_ids, company_id: UUID) -> None:
    if not user_ids:
        return
    valid = {
        uid
        for (uid,) in db.query(User.id).filter(
            User.id.in_(user_ids),
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    }
    missing = set(user_ids) - valid
    if missing:
        raise field_error(
            "attendee_user_ids",
            "One or more selected attendees aren't in this company.",
        )


def check_attendee_conflicts(
    db: Session,
    *,
    company_id: UUID,
    user_ids,
    start_at: datetime,
    end_at: datetime,
    exclude_event_id: UUID | None = None,
):
    if not user_ids:
        return []
    query = (
        db.query(CalendarAttendee, CalendarEvent)
        .join(CalendarEvent, CalendarAttendee.event_id == CalendarEvent.id)
        .filter(
            CalendarEvent.company_id == company_id,
            CalendarAttendee.user_id.in_(user_ids),
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.show_as == ShowAs.busy,
            CalendarEvent.start_at < end_at,
            CalendarEvent.end_at > start_at,
        )
    )
    if exclude_event_id is not None:
        query = query.filter(CalendarEvent.id != exclude_event_id)
    return query.all()


def _user_display_name(user) -> str:
    """What to show for a user in a conflict payload — `UserProfile.full_name`
    is nullable, so someone who never filled one in falls back to their
    email, which in turn beats a bare UUID. Each module keeps its own copy of
    this rule rather than a cross-module import (see facility/services.py's
    identical `_user_display_name`, inventory/services.py's
    `user_display_name`, and sop_tracker/report_contexts.py's `_user_name`)."""
    profile = getattr(user, "profile", None)
    full_name = getattr(profile, "full_name", None) if profile else None
    return full_name or user.email


def _enforce_no_conflicts(
    db: Session,
    *,
    company_id: UUID,
    user_ids,
    start_at: datetime,
    end_at: datetime,
    allow_overtime: bool,
    exclude_event_id: UUID | None = None,
) -> None:
    if allow_overtime or not user_ids:
        return
    conflicts = check_attendee_conflicts(
        db,
        company_id=company_id,
        user_ids=user_ids,
        start_at=start_at,
        end_at=end_at,
        exclude_event_id=exclude_event_id,
    )
    if not conflicts:
        return
    users = {
        u.id: u
        for u in db.query(User).filter(User.id.in_({a.user_id for a, _ in conflicts}))
    }
    detail = {
        "code": "calendar_conflict",
        "message": "This time conflicts with an existing event for one or more attendees.",
        "conflicts": [
            {
                "user_id": str(a.user_id),
                "user_email": users[a.user_id].email if a.user_id in users else None,
                "user_name": (
                    _user_display_name(users[a.user_id]) if a.user_id in users else None
                ),
                "event_id": str(e.id),
                "event_title": e.title,
                "start_at": e.start_at.isoformat(),
                "end_at": e.end_at.isoformat(),
            }
            for a, e in conflicts
        ],
    }
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


# ── Attendee/alarm attachment helpers (shared with services/recurrence.py) ──


def _attach_attendees(
    db: Session, event: CalendarEvent, user_ids, *, organizer_id: UUID | None
) -> None:
    for uid in user_ids:
        db.add(
            CalendarAttendee(
                company_id=event.company_id,
                event_id=event.id,
                user_id=uid,
                is_organizer=(uid == organizer_id),
                status=(
                    AttendeeStatus.accepted
                    if uid == organizer_id
                    else AttendeeStatus.needs_action
                ),
            )
        )


def _attach_alarms(
    db: Session, event: CalendarEvent, alarms: list[AlarmCreate]
) -> None:
    for alarm in alarms:
        db.add(
            CalendarAlarm(
                company_id=event.company_id,
                event_id=event.id,
                alarm_type=alarm.alarm_type,
                minutes_before=alarm.minutes_before,
            )
        )


# ── CRUD ──────────────────────────────────────────────────────────────────


def create_event(
    db: Session, data: CalendarEventCreate, *, company_id: UUID, owner_id: UUID
) -> CalendarEvent:
    attendee_ids = list(dict.fromkeys(data.attendee_user_ids))
    if owner_id not in attendee_ids:
        attendee_ids = [owner_id, *attendee_ids]
    _validate_attendees(db, user_ids=attendee_ids, company_id=company_id)

    if data.recurrence is not None:
        from .recurrence import create_recurring_event

        event = create_recurring_event(
            db,
            data,
            attendee_ids=attendee_ids,
            company_id=company_id,
            owner_id=owner_id,
        )
    else:
        _enforce_no_conflicts(
            db,
            company_id=company_id,
            user_ids=attendee_ids,
            start_at=data.start_at,
            end_at=data.end_at,
            allow_overtime=data.allow_overtime,
        )
        event = CalendarEvent(
            company_id=company_id,
            owner_id=owner_id,
            is_recurrence_base=False,
            **data.model_dump(exclude={"attendee_user_ids", "alarms", "recurrence"}),
        )
        db.add(event)
        db.flush()
        _attach_attendees(db, event, attendee_ids, organizer_id=owner_id)
        _attach_alarms(db, event, data.alarms)
        safe_commit(db)
        db.refresh(event)

    notify_invite(db, event, attendee_ids, exclude_user_id=owner_id)
    safe_commit(db)
    return get_event(db, event.id, company_id=company_id)


def get_event(db: Session, event_id: UUID, *, company_id: UUID) -> CalendarEvent:
    event = (
        db.query(CalendarEvent)
        .options(joinedload(CalendarEvent.attendees), joinedload(CalendarEvent.alarms))
        .filter(CalendarEvent.id == event_id, CalendarEvent.company_id == company_id)
        .first()
    )
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    return event


def list_events(
    db: Session,
    *,
    company_id: UUID,
    filter: CalendarEventFilter,
    current_user_id: UUID,
    user_ids: list[UUID] | None = None,
) -> list[CalendarEvent]:
    """Events in ``filter``'s range. ``user_ids`` shows those people's
    calendars only — events they organize or are invited to — in place of
    the "Show" scope; it narrows "Everyone", so it reveals nothing new."""
    query = (
        db.query(CalendarEvent)
        .options(joinedload(CalendarEvent.attendees))
        .filter(
            CalendarEvent.company_id == company_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarEvent.start_at < filter.end,
            CalendarEvent.end_at > filter.start,
        )
    )
    if filter.res_model is not None:
        query = query.filter(CalendarEvent.res_model == filter.res_model)
    if filter.res_id is not None:
        query = query.filter(CalendarEvent.res_id == filter.res_id)
    search = ilike_any(
        filter.q,
        CalendarEvent.title,
        CalendarEvent.location,
        CalendarEvent.description,
    )
    if search is not None:
        query = query.filter(search)

    if user_ids:
        attending = (
            db.query(CalendarAttendee.event_id)
            .filter(CalendarAttendee.user_id.in_(user_ids))
            .subquery()
        )
        query = query.filter(
            or_(
                CalendarEvent.owner_id.in_(user_ids),
                CalendarEvent.id.in_(db.query(attending.c.event_id)),
            )
        )
    elif filter.organizer_only:
        query = query.filter(CalendarEvent.owner_id == current_user_id)
    elif not filter.include_all and filter.res_model is None:
        # Default scope: only events the current user is an attendee of
        # (organizer or invited) — avoids an Odoo-style "everybody's
        # calendar" overlay by default. Record-scoped queries (res_model set)
        # are already narrow, so they skip this and return every event on
        # that record regardless of the caller's involvement.
        query = query.join(
            CalendarAttendee, CalendarAttendee.event_id == CalendarEvent.id
        ).filter(CalendarAttendee.user_id == current_user_id)

    return query.order_by(CalendarEvent.start_at.asc()).all()


def list_pending_invitations(
    db: Session, *, company_id: UUID, user_id: UUID
) -> list[CalendarEvent]:
    return (
        db.query(CalendarEvent)
        .join(CalendarAttendee, CalendarAttendee.event_id == CalendarEvent.id)
        .options(joinedload(CalendarEvent.attendees))
        .filter(
            CalendarEvent.company_id == company_id,
            CalendarEvent.is_cancelled.is_(False),
            CalendarAttendee.user_id == user_id,
            CalendarAttendee.status == AttendeeStatus.needs_action,
        )
        .order_by(CalendarEvent.start_at.asc())
        .all()
    )


def update_event(
    db: Session,
    event_id: UUID,
    data: CalendarEventUpdate,
    *,
    company_id: UUID,
    actor_user_id: UUID,
    enforce_ownership: bool = True,
) -> CalendarEvent:
    """`enforce_ownership=False` is the counterpart to
    ``create_event_for_record`` for *editing* a module-owned event: an event
    created through that hook is owned by whichever user happened to create
    the underlying record (a facility task, an HR leave request), so the
    "own events only" rule would arbitrarily lock every other authorized user
    out of a shared business record. Only module service code may pass it,
    and only after enforcing its own module permission (e.g. facility.update)
    — Calendar's own HTTP routes always keep the default, so a Calendar User
    still cannot touch someone else's event."""
    event = get_event(db, event_id, company_id=company_id)
    if enforce_ownership:
        _enforce_own_event(db, event, actor_user_id)
    payload = data.model_dump(
        exclude_unset=True,
        exclude={"recurrence_update", "attendee_user_ids", "alarms"},
    )

    # The schema only sees the payload; a PATCH that moves just one end must
    # still leave the event ending after it starts (CB-01).
    try:
        check_event_times(
            payload.get("start_at", event.start_at),
            payload.get("end_at", event.end_at),
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc

    new_attendee_ids = data.attendee_user_ids
    if new_attendee_ids is not None:
        _validate_attendees(db, user_ids=new_attendee_ids, company_id=company_id)

    if event.recurrence_id and not event.is_exception:
        from .recurrence import apply_recurrence_update

        apply_recurrence_update(
            db,
            event,
            payload=payload,
            mode=data.recurrence_update,
            new_attendee_ids=new_attendee_ids,
            new_alarms=data.alarms,
            company_id=company_id,
        )
        return get_event(db, event_id, company_id=company_id)

    new_start = payload.get("start_at", event.start_at)
    new_end = payload.get("end_at", event.end_at)
    allow_overtime = payload.get("allow_overtime", event.allow_overtime)
    conflict_user_ids = (
        new_attendee_ids
        if new_attendee_ids is not None
        else [a.user_id for a in event.attendees]
    )
    _enforce_no_conflicts(
        db,
        company_id=company_id,
        user_ids=conflict_user_ids,
        start_at=new_start,
        end_at=new_end,
        allow_overtime=allow_overtime,
        exclude_event_id=event.id,
    )

    for field, value in payload.items():
        setattr(event, field, value)

    if new_attendee_ids is not None:
        db.query(CalendarAttendee).filter(
            CalendarAttendee.event_id == event.id
        ).delete()
        _attach_attendees(db, event, new_attendee_ids, organizer_id=event.owner_id)
    if data.alarms is not None:
        db.query(CalendarAlarm).filter(CalendarAlarm.event_id == event.id).delete()
        _attach_alarms(db, event, data.alarms)

    safe_commit(db)
    db.refresh(event)
    return get_event(db, event_id, company_id=company_id)


def delete_event(
    db: Session,
    event_id: UUID,
    *,
    company_id: UUID,
    recurrence_update,
    actor_user_id: UUID,
) -> None:
    event = get_event(db, event_id, company_id=company_id)
    _enforce_own_event(db, event, actor_user_id)
    if event.recurrence_id and not event.is_exception:
        from .recurrence import cancel_recurrence

        cancel_recurrence(db, event, mode=recurrence_update, company_id=company_id)
    else:
        event.is_cancelled = True
        safe_commit(db)
    notify_cancelled(db, event)
    safe_commit(db)


def respond_to_invite(
    db: Session,
    event_id: UUID,
    user_id: UUID,
    new_status: AttendeeStatus,
    *,
    company_id: UUID,
) -> CalendarAttendee:
    event = get_event(db, event_id, company_id=company_id)
    attendee = next((a for a in event.attendees if a.user_id == user_id), None)
    if attendee is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="You are not an attendee of this event",
        )
    attendee.status = new_status
    safe_commit(db)
    db.refresh(attendee)
    return attendee


# ── Integration hook for other modules ───────────────────────────────────────


def create_event_for_record(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    title: str,
    start_at: datetime,
    end_at: datetime,
    attendee_user_ids: list[UUID],
    owner_id: UUID | None = None,
    description: str | None = None,
    location: str | None = None,
    all_day: bool = False,
    timezone: str = "UTC",
    allow_overtime: bool = False,
    alarms: list[AlarmCreate] | None = None,
) -> CalendarEvent:
    """The hook a future facility-booking module, an HR leave request, or an
    SOP due-date reminder calls to attach its own scheduled item to the
    calendar engine — the same role facility_reservation played against
    Odoo's ``calendar.event``."""
    effective_owner = owner_id or (attendee_user_ids[0] if attendee_user_ids else None)
    if effective_owner is None:
        raise ValueError(
            "create_event_for_record requires owner_id or at least one attendee"
        )
    data = CalendarEventCreate(
        title=title,
        description=description,
        location=location,
        start_at=start_at,
        end_at=end_at,
        all_day=all_day,
        timezone=timezone,
        allow_overtime=allow_overtime,
        res_model=res_model,
        res_id=res_id,
        attendee_user_ids=list(attendee_user_ids or []),
        alarms=alarms or [],
    )
    return create_event(db, data, company_id=company_id, owner_id=effective_owner)
