"""In-app (real-time, via Synapse's existing per-user pipe) + email delivery
for calendar invites, cancellations, and alarms — plus a lightweight audit
trail on the event's own chatter thread.

Reminder scheduling idempotency lives on ``CalendarAlarm.last_fired_at``
(see ``tasks.py``), not on chatter's ``MessageNotification`` — that table has
no "fire time" concept and is designed for message fan-out, not scheduled
triggers. We still post into chatter for the free activity-feed audit trail.
"""

from uuid import UUID

from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.chatter.models import Message, MessageType
from api.v1.users.models import User
from core.cache import publish_to_user
from core.email_settings import CALENDAR_INVITATIONS, CALENDAR_REMINDERS

from ..email_templates import (
    calendar_cancel_email,
    calendar_invite_email,
    calendar_reminder_email,
)
from ..models import AlarmType, CalendarAlarm, CalendarEvent


def _users_map(db: Session, ids) -> dict[UUID, User]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    return {u.id: u for u in db.query(User).filter(User.id.in_(wanted))}


def _log_activity(db: Session, event: CalendarEvent, body: str) -> None:
    db.add(
        Message(
            company_id=event.company_id,
            res_model="calendar_event",
            res_id=event.id,
            author_id=None,
            message_type=MessageType.note,
            body=body,
            is_internal=True,
        )
    )


def notify_invite(
    db: Session,
    event: CalendarEvent,
    invitee_ids,
    *,
    exclude_user_id: UUID | None = None,
) -> None:
    targets = {uid for uid in invitee_ids if uid and uid != exclude_user_id}
    if not targets:
        return
    users = _users_map(db, targets)
    payload = {
        "event_id": str(event.id),
        "title": event.title,
        "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat(),
    }
    for uid in targets:
        publish_to_user(uid, "calendar_invite", payload)
        user = users.get(uid)
        if user and user.email:
            send_email_task.delay(
                user.email,
                f"Invitation: {event.title}",
                calendar_invite_email(
                    event.title, event.start_at, event.end_at, event.location
                ),
                category=CALENDAR_INVITATIONS,
                company_id=str(event.company_id),
            )
    _log_activity(db, event, f"Invited {len(targets)} attendee(s)")


def notify_cancelled(db: Session, event: CalendarEvent) -> None:
    users = _users_map(db, [a.user_id for a in event.attendees])
    if not users:
        return
    payload = {"event_id": str(event.id), "title": event.title}
    for uid, user in users.items():
        publish_to_user(uid, "calendar_updated", payload)
        if user.email:
            send_email_task.delay(
                user.email,
                f"Cancelled: {event.title}",
                calendar_cancel_email(event.title, event.start_at),
                category=CALENDAR_INVITATIONS,
                company_id=str(event.company_id),
            )
    _log_activity(db, event, "Event cancelled")


def dispatch_alarm(db: Session, alarm: CalendarAlarm, event: CalendarEvent) -> None:
    users = _users_map(db, [a.user_id for a in event.attendees])
    payload = {
        "event_id": str(event.id),
        "title": event.title,
        "start_at": event.start_at.isoformat(),
        "minutes_before": alarm.minutes_before,
    }
    for uid, user in users.items():
        if alarm.alarm_type == AlarmType.notification:
            publish_to_user(uid, "calendar_reminder", payload)
        elif alarm.alarm_type == AlarmType.email and user.email:
            send_email_task.delay(
                user.email,
                f"Reminder: {event.title}",
                calendar_reminder_email(
                    event.title, event.start_at, alarm.minutes_before
                ),
                category=CALENDAR_REMINDERS,
                company_id=str(event.company_id),
            )
    _log_activity(db, event, f"Reminder fired ({alarm.minutes_before} min before)")
