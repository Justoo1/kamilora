"""Recurrence expansion and the 3-way edit mode (this event / this and
following / all events).

Occurrences are pre-materialized up front (one concrete ``CalendarEvent`` row
per occurrence, capped at ``CALENDAR_MAX_OCCURRENCES``) rather than expanded
lazily, so list/attendee-status/alarm queries stay plain SQL — no runtime
rrule evaluation is needed to render the calendar grid. This mirrors Odoo's
``calendar.recurrence`` cap (~720) and DST-safe local-timezone generation.

Simplification vs. Odoo: "this and following" here bulk-updates the touched
occurrence plus every later sibling *within the same* ``CalendarRecurrence``
row, rather than forking a second recurrence record. The three edit
semantics (this-only / this-and-following / all) are fully preserved; only
the underlying storage shape is simpler.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from dateutil.rrule import DAILY, MONTHLY, WEEKLY, YEARLY, rrule
from dateutil.rrule import weekday as rrule_weekday
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from ..models import CalendarAlarm, CalendarAttendee, CalendarEvent, CalendarRecurrence
from ..schemas import (
    AlarmCreate,
    CalendarEventCreate,
    RecurrenceRule,
    RecurrenceUpdateMode,
)

CALENDAR_MAX_OCCURRENCES = 720

_WEEKDAY_CODES = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _freq_const(freq) -> int:
    from ..models import RecurrenceFreq

    return {
        RecurrenceFreq.daily: DAILY,
        RecurrenceFreq.weekly: WEEKLY,
        RecurrenceFreq.monthly: MONTHLY,
        RecurrenceFreq.yearly: YEARLY,
    }[freq]


def _byweekday(weekdays: str | None):
    if not weekdays:
        return None
    codes = [c.strip().upper() for c in weekdays.split(",") if c.strip()]
    return [rrule_weekday(_WEEKDAY_CODES[c]) for c in codes if c in _WEEKDAY_CODES]


def generate_occurrence_starts(
    rule: RecurrenceRule, dtstart: datetime, tz_name: str
) -> list[datetime]:
    """Return UTC start times for every occurrence, DST-safe (rrule runs in
    the event's own local timezone, results are converted back to UTC)."""
    tz = ZoneInfo(tz_name or "UTC")
    local_start = dtstart.astimezone(tz)

    kwargs = {
        "freq": _freq_const(rule.freq),
        "interval": rule.interval,
        "dtstart": local_start,
    }
    byweekday = _byweekday(rule.weekdays)
    if byweekday:
        kwargs["byweekday"] = byweekday
    if rule.count:
        kwargs["count"] = min(rule.count, CALENDAR_MAX_OCCURRENCES)
    elif rule.until:
        kwargs["until"] = rule.until.astimezone(tz)
    else:
        kwargs["count"] = CALENDAR_MAX_OCCURRENCES

    occurrences = list(rrule(**kwargs))[:CALENDAR_MAX_OCCURRENCES]
    return [dt.astimezone(UTC) for dt in occurrences]


def create_recurring_event(
    db: Session,
    data: CalendarEventCreate,
    *,
    attendee_ids: list,
    company_id,
    owner_id,
) -> CalendarEvent:
    from .events import _attach_alarms, _attach_attendees, _enforce_no_conflicts

    rule = data.recurrence
    duration = data.end_at - data.start_at
    starts = generate_occurrence_starts(rule, data.start_at, data.timezone)
    if not starts:
        raise field_error(
            "recurrence.until",
            "These repeat settings produce no occurrences. Check the end date.",
        )

    recurrence = CalendarRecurrence(
        company_id=company_id,
        freq=rule.freq,
        interval=rule.interval,
        weekdays=rule.weekdays,
        count=rule.count,
        until=rule.until,
    )
    db.add(recurrence)
    db.flush()

    common_fields = data.model_dump(
        exclude={
            "attendee_user_ids",
            "alarms",
            "recurrence",
            "start_at",
            "end_at",
        }
    )

    base_event = None
    for idx, occ_start in enumerate(starts):
        occ_end = occ_start + duration
        if not data.allow_overtime:
            _enforce_no_conflicts(
                db,
                company_id=company_id,
                user_ids=attendee_ids,
                start_at=occ_start,
                end_at=occ_end,
                allow_overtime=False,
            )
        event = CalendarEvent(
            company_id=company_id,
            owner_id=owner_id,
            start_at=occ_start,
            end_at=occ_end,
            recurrence_id=recurrence.id,
            recurrence_seq=idx,
            is_recurrence_base=(idx == 0),
            **common_fields,
        )
        db.add(event)
        db.flush()
        _attach_attendees(db, event, attendee_ids, organizer_id=owner_id)
        _attach_alarms(db, event, data.alarms)
        if idx == 0:
            base_event = event

    recurrence.base_event_id = base_event.id
    safe_commit(db)
    db.refresh(base_event)
    return base_event


def apply_recurrence_update(
    db: Session,
    event: CalendarEvent,
    *,
    payload: dict,
    mode: RecurrenceUpdateMode,
    new_attendee_ids: list | None,
    new_alarms: list[AlarmCreate] | None,
    company_id,
) -> CalendarEvent:
    from .events import _enforce_no_conflicts

    conflict_user_ids = (
        new_attendee_ids
        if new_attendee_ids is not None
        else [a.user_id for a in event.attendees]
    )
    new_start = payload.get("start_at", event.start_at)
    new_end = payload.get("end_at", event.end_at)
    allow_overtime = payload.get("allow_overtime", event.allow_overtime)

    if mode == RecurrenceUpdateMode.this_event:
        if not allow_overtime:
            _enforce_no_conflicts(
                db,
                company_id=company_id,
                user_ids=conflict_user_ids,
                start_at=new_start,
                end_at=new_end,
                allow_overtime=False,
                exclude_event_id=event.id,
            )
        for field, value in payload.items():
            setattr(event, field, value)
        event.is_exception = True
        _replace_children(
            db, event, new_attendee_ids=new_attendee_ids, new_alarms=new_alarms
        )
        safe_commit(db)
        db.refresh(event)
        return event

    # this_and_following / all_events touch every affected sibling occurrence
    siblings_query = db.query(CalendarEvent).filter(
        CalendarEvent.recurrence_id == event.recurrence_id,
        CalendarEvent.is_exception.is_(False),
        CalendarEvent.company_id == company_id,
    )
    if mode == RecurrenceUpdateMode.this_and_following:
        siblings_query = siblings_query.filter(
            CalendarEvent.recurrence_seq >= event.recurrence_seq
        )
    siblings = siblings_query.order_by(CalendarEvent.recurrence_seq.asc()).all()

    time_shift: timedelta | None = None
    new_duration: timedelta | None = None
    if "start_at" in payload:
        time_shift = payload["start_at"] - event.start_at
    if "start_at" in payload or "end_at" in payload:
        new_duration = new_end - new_start

    if not allow_overtime:
        for sib in siblings:
            sib_start = sib.start_at + time_shift if time_shift else sib.start_at
            sib_end = sib_start + new_duration if new_duration else sib.end_at
            _enforce_no_conflicts(
                db,
                company_id=company_id,
                user_ids=conflict_user_ids,
                start_at=sib_start,
                end_at=sib_end,
                allow_overtime=False,
                exclude_event_id=sib.id,
            )

    for sib in siblings:
        if time_shift:
            sib.start_at = sib.start_at + time_shift
            sib.end_at = sib.end_at + time_shift
        elif new_duration:
            sib.end_at = sib.start_at + new_duration
        for field, value in payload.items():
            if field in ("start_at", "end_at"):
                continue
            setattr(sib, field, value)
        _replace_children(
            db, sib, new_attendee_ids=new_attendee_ids, new_alarms=new_alarms
        )

    safe_commit(db)
    db.refresh(event)
    return event


def _replace_children(
    db: Session,
    event: CalendarEvent,
    *,
    new_attendee_ids: list | None,
    new_alarms: list[AlarmCreate] | None,
) -> None:
    from .events import _attach_alarms, _attach_attendees

    if new_attendee_ids is not None:
        db.query(CalendarAttendee).filter(
            CalendarAttendee.event_id == event.id
        ).delete()
        _attach_attendees(db, event, new_attendee_ids, organizer_id=event.owner_id)
    if new_alarms is not None:
        db.query(CalendarAlarm).filter(CalendarAlarm.event_id == event.id).delete()
        _attach_alarms(db, event, new_alarms)


def cancel_recurrence(
    db: Session,
    event: CalendarEvent,
    *,
    mode: RecurrenceUpdateMode,
    company_id,
) -> None:
    if mode == RecurrenceUpdateMode.this_event:
        event.is_cancelled = True
        event.is_exception = True
        safe_commit(db)
        return

    query = db.query(CalendarEvent).filter(
        CalendarEvent.recurrence_id == event.recurrence_id,
        CalendarEvent.company_id == company_id,
    )
    if mode == RecurrenceUpdateMode.this_and_following:
        query = query.filter(CalendarEvent.recurrence_seq >= event.recurrence_seq)
    query.update({CalendarEvent.is_cancelled: True}, synchronize_session=False)
    safe_commit(db)
