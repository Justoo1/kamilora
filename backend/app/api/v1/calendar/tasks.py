"""Celery beat task for the Calendar module.

Fires due reminders (CalendarAlarm) — in-app (real-time) + email — and stamps
`last_fired_at` for idempotency, mirroring sop_tracker/tasks.py's reminder
pattern (plain SessionLocal(), not the request-scoped DbSession).
"""

from datetime import UTC, datetime, timedelta

from celery import shared_task
from sqlalchemy.orm import Session, joinedload

from core.db import SessionLocal

from .models import CalendarAlarm, CalendarEvent
from .services.notifications import dispatch_alarm

# Beat runs this every 5 minutes (see celery_app.py); a matching lookahead
# window ensures no alarm is missed between runs.
_WINDOW = timedelta(minutes=5)


@shared_task(name="calendar.fire_due_alarms")
def fire_due_alarms() -> dict:
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        due = (
            db.query(CalendarAlarm, CalendarEvent)
            .join(CalendarEvent, CalendarAlarm.event_id == CalendarEvent.id)
            .options(joinedload(CalendarEvent.attendees))
            .filter(
                CalendarAlarm.last_fired_at.is_(None),
                CalendarEvent.is_cancelled.is_(False),
                CalendarEvent.start_at > now,
            )
            .all()
        )
        fired = 0
        for alarm, event in due:
            trigger_at = event.start_at - timedelta(minutes=alarm.minutes_before)
            if trigger_at <= now + _WINDOW:
                dispatch_alarm(db, alarm, event)
                alarm.last_fired_at = now
                fired += 1
        db.commit()
        return {"alarms_fired": fired}
    finally:
        db.close()
