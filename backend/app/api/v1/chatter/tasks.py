"""Chatter's Celery tasks.

``chatter.send_activity_reminders`` runs once an hour and asks
``activities.send_due_reminders`` to notify assignees of activities that are
due today or overdue. The service keeps it to one reminder per activity per
day (``reminded_on``), so the hourly cadence only decides how soon after
midnight UTC the reminder lands; the calendar's ``fire_due_alarms`` is the
pattern (one session, one commit, idempotency on the row).
"""

from celery import shared_task
from sqlalchemy.orm import Session

from core.db import SessionLocal

from .activities import send_due_reminders


@shared_task(name="chatter.send_activity_reminders")
def send_activity_reminders() -> dict:
    db: Session = SessionLocal()
    try:
        sent = send_due_reminders(db)
        return {"reminders_sent": sent}
    finally:
        db.close()
