"""Celery beat tasks for the Facility module.

facility.send_reservation_reminders (ERP-518, hourly)
    24-hour-advance reminder for confirm-state reservations, stamping
    `reminder_sent_at` for idempotency — mirrors calendar/tasks.py's
    fire_due_alarms pattern (plain SessionLocal(), not the request-scoped
    DbSession). checkin_date is a Date column, so "24 hours out" is checked
    at day granularity: the first hourly run on the day before checkin
    fires it.

facility.check_inactive_assignees (ERP-533, daily)
    Data-hygiene scan for deactivated users still assigned to future work.

facility.refresh_room_statuses (daily, just after midnight UTC)
    Rooms are shared by capacity, so Room.status is "occupied" only while a
    room is full *today*. A booking starting or ending on a date with no
    state transition still changes that, so it is re-derived once a day.
"""

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from celery import shared_task
from sqlalchemy.orm import Session, joinedload
from tasks.email import send_email_task

from core.cache import publish_to_user
from core.db import SessionLocal
from core.email_settings import FACILITY_RESERVATION_REMINDERS

from .email_templates import reservation_reminder_email
from .models import (
    FacilityChildTask,
    FacilityChildTaskPersonnelLink,
    FacilityReservation,
    FacilityScheduleDetail,
    FacilitySchedulePersonnelLink,
    FacilityTask,
    ReservationState,
)
from .services import (
    _facility_manager_user_ids,
    get_reservation_personnel_user_ids,
    refresh_all_room_statuses,
)

_log = logging.getLogger(__name__)


@shared_task(name="facility.send_reservation_reminders")
def send_reservation_reminders() -> dict:
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        target_date = (now + timedelta(hours=24)).date()
        due = (
            db.query(FacilityReservation)
            .options(joinedload(FacilityReservation.partner))
            .filter(
                FacilityReservation.state == ReservationState.confirm,
                FacilityReservation.checkin_date == target_date,
                FacilityReservation.reminder_sent_at.is_(None),
            )
            .all()
        )
        sent = 0
        for reservation in due:
            partner = reservation.partner
            if partner is not None and partner.email:
                send_email_task.delay(
                    partner.email,
                    f"Upcoming reservation: {reservation.reservation_no}",
                    reservation_reminder_email(
                        reservation_no=reservation.reservation_no,
                        partner_name=partner.name,
                        checkin_date=reservation.checkin_date,
                    ),
                    category=FACILITY_RESERVATION_REMINDERS,
                    company_id=str(reservation.company_id),
                )
            personnel_user_ids = get_reservation_personnel_user_ids(
                db, reservation.id, company_id=reservation.company_id
            )
            payload = {
                "reservation_id": str(reservation.id),
                "reservation_no": reservation.reservation_no,
                "checkin_date": reservation.checkin_date.isoformat(),
            }
            for user_id in personnel_user_ids:
                publish_to_user(user_id, "facility_reservation_reminder", payload)
            reservation.reminder_sent_at = now
            sent += 1
        db.commit()
        return {"reminders_sent": sent}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# ERP-533 — Archived Personnel Monitor
# ---------------------------------------------------------------------------
#
# "Creator" note: neither CoreModel nor BaseModel carries a created_by column,
# so this module has no direct audit-trail owner for a task or schedule detail.
# What it does have is the calendar event every one of those records spawns,
# created with `owner_id=current_user_id` (see services._create_task_calendar_event
# and generate_schedule_detail_calendar_events) — i.e. the coordinator who
# scheduled the work. That event owner is therefore the "creator" notified
# here. When a record has no event, or the event's owner has since been
# deleted (owner_id is ON DELETE SET NULL), the finding falls back to the
# company's Facility Manager/Admin role holders — the same
# "logged, never silently dropped" fallback ERP-517's notify_schedule_alert
# uses.


def _scan_task_attendees(db: Session, now: datetime) -> list[dict]:
    """Deactivated CalendarAttendees on future-dated FacilityTask occurrences.

    Organizer rows are excluded for the same reason
    services._assigned_user_ids_by_event excludes them: the organizer is the
    creating coordinator, auto-added by Calendar, not someone who was assigned.
    """
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent
    from api.v1.users.models import User

    rows = (
        db.query(
            FacilityTask.id,
            FacilityTask.company_id,
            FacilityTask.scheduled_start,
            User.id,
            User.email,
            CalendarEvent.owner_id,
        )
        .join(CalendarEvent, CalendarEvent.id == FacilityTask.calendar_event_id)
        .join(CalendarAttendee, CalendarAttendee.event_id == CalendarEvent.id)
        .join(User, User.id == CalendarAttendee.user_id)
        .filter(
            FacilityTask.scheduled_start > now,
            CalendarAttendee.is_organizer.is_(False),
            User.active.isnot(True),
        )
        .all()
    )
    return [
        {
            "kind": "task",
            "record_id": record_id,
            "company_id": company_id,
            "scheduled_start": scheduled_start,
            "user_id": user_id,
            "user_email": user_email,
            "creator_id": owner_id,
        }
        for record_id, company_id, scheduled_start, user_id, user_email, owner_id in rows
    ]


def _scan_schedule_detail_personnel(db: Session, now: datetime) -> list[dict]:
    """Deactivated personnel on schedule details that still have future work.

    A schedule detail is a *template* and carries no date of its own, so
    "future" is asked of the occurrences it materialized: it counts as future
    while any of its FacilityTask rows starts after now."""
    from api.v1.calendar.models import CalendarEvent
    from api.v1.users.models import User

    has_future_occurrence = (
        db.query(FacilityTask.id)
        .filter(
            FacilityTask.schedule_detail_id == FacilityScheduleDetail.id,
            FacilityTask.scheduled_start > now,
        )
        .exists()
    )
    rows = (
        db.query(
            FacilityScheduleDetail.id,
            FacilityScheduleDetail.company_id,
            User.id,
            User.email,
            CalendarEvent.owner_id,
        )
        .join(
            FacilitySchedulePersonnelLink,
            FacilitySchedulePersonnelLink.schedule_detail_id
            == FacilityScheduleDetail.id,
        )
        .join(User, User.id == FacilitySchedulePersonnelLink.user_id)
        .outerjoin(
            CalendarEvent,
            CalendarEvent.id == FacilityScheduleDetail.calendar_event_id,
        )
        .filter(User.active.isnot(True), has_future_occurrence)
        .all()
    )
    return [
        {
            "kind": "schedule_detail",
            "record_id": record_id,
            "company_id": company_id,
            "scheduled_start": None,
            "user_id": user_id,
            "user_email": user_email,
            "creator_id": owner_id,
        }
        for record_id, company_id, user_id, user_email, owner_id in rows
    ]


def _scan_child_task_personnel(db: Session, now: datetime) -> list[dict]:
    """Deactivated personnel on future-dated child tasks. A child task's times
    live on its calendar event (ERP-520), so "future" is the event's start."""
    from api.v1.calendar.models import CalendarEvent
    from api.v1.users.models import User

    rows = (
        db.query(
            FacilityChildTask.id,
            FacilityChildTask.company_id,
            CalendarEvent.start_at,
            User.id,
            User.email,
            CalendarEvent.owner_id,
        )
        .join(CalendarEvent, CalendarEvent.id == FacilityChildTask.calendar_event_id)
        .join(
            FacilityChildTaskPersonnelLink,
            FacilityChildTaskPersonnelLink.child_task_id == FacilityChildTask.id,
        )
        .join(User, User.id == FacilityChildTaskPersonnelLink.user_id)
        .filter(
            CalendarEvent.start_at > now,
            CalendarEvent.is_cancelled.is_(False),
            User.active.isnot(True),
        )
        .all()
    )
    return [
        {
            "kind": "child_task",
            "record_id": record_id,
            "company_id": company_id,
            "scheduled_start": start_at,
            "user_id": user_id,
            "user_email": user_email,
            "creator_id": owner_id,
        }
        for record_id, company_id, start_at, user_id, user_email, owner_id in rows
    ]


def _finding_payload(finding: dict) -> dict:
    return {
        "kind": finding["kind"],
        "record_id": str(finding["record_id"]),
        "user_id": str(finding["user_id"]),
        "user_email": finding["user_email"],
        "scheduled_start": finding["scheduled_start"].isoformat()
        if finding["scheduled_start"]
        else None,
    }


@shared_task(name="facility.check_inactive_assignees")
def check_inactive_assignees() -> dict:
    """Daily data-hygiene scan (ERP-533): deactivated users still assigned to
    future facility work, across all three assignment surfaces.

    Findings are reported, never auto-cleaned — a human decides whether to
    reassign or cancel. Recipients get exactly ONE consolidated in-app
    notification listing everything they created, not one per stale
    assignment, over the same Synapse `publish_to_user` channel ERP-517
    established for this module.
    """
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        findings = (
            _scan_task_attendees(db, now)
            + _scan_schedule_detail_personnel(db, now)
            + _scan_child_task_personnel(db, now)
        )
        if not findings:
            return {"findings": 0, "notifications_sent": 0}

        # Fallback recipients are per-company, so resolve each company's role
        # holders once rather than per finding.
        fallback_by_company: dict = {}
        by_recipient: dict = defaultdict(list)
        for finding in findings:
            _log.warning(
                "facility.inactive_assignee %s=%s user_id=%s (%s) company_id=%s",
                finding["kind"],
                finding["record_id"],
                finding["user_id"],
                finding["user_email"],
                finding["company_id"],
            )
            creator_id = finding["creator_id"]
            if creator_id is not None:
                by_recipient[creator_id].append(finding)
                continue
            company_id = finding["company_id"]
            if company_id not in fallback_by_company:
                fallback_by_company[company_id] = _facility_manager_user_ids(
                    db, company_id
                )
            recipients = fallback_by_company[company_id]
            if not recipients:
                _log.warning(
                    "facility.inactive_assignee no creator and no Facility "
                    "Manager/Admin to notify for company_id=%s",
                    company_id,
                )
            for recipient_id in recipients:
                by_recipient[recipient_id].append(finding)

        for recipient_id, recipient_findings in by_recipient.items():
            publish_to_user(
                recipient_id,
                "facility_inactive_assignees",
                {
                    "count": len(recipient_findings),
                    "findings": [_finding_payload(f) for f in recipient_findings],
                },
            )

        return {"findings": len(findings), "notifications_sent": len(by_recipient)}
    finally:
        db.close()


@shared_task(name="facility.refresh_room_statuses")
def refresh_room_statuses() -> dict:
    db: Session = SessionLocal()
    try:
        return {"rooms_checked": refresh_all_room_statuses(db)}
    finally:
        db.close()
