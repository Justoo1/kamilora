"""Context builders for Calendar PDF reports.

Mirrors `facility/report_contexts.py` / `sop_tracker/report_contexts.py`: one
`*_pdf_ctx` function per report, taking a Session plus keyword-only filters
and returning the plain dict a Jinja2 template under
`app/templates/reports/calendar/` renders. Rendering itself is
`core.report_engine.render_pdf`; the endpoint in `controllers.py` wraps the
bytes with `pdf_response`.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from datetime import date as date_type
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from api.v1.company.models import Company
from api.v1.hr.models import Employee
from api.v1.users.models import User
from core.report_engine import fetch_logo_as_base64

from .models import CalendarAttendee, CalendarEvent


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """The header block every report shares — identical shape to every other
    module's report_contexts.py (facility/sop_tracker); duplicated rather
    than shared, per this codebase's existing convention."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def _employee_names(db: Session, company_id: UUID, user_ids) -> dict[UUID, str]:
    """HR names for users who have no profile name: preferred (or first) + last."""
    ids = [uid for uid in user_ids if uid is not None]
    if not ids:
        return {}
    out: dict[UUID, str] = {}
    for emp in db.query(Employee).filter(
        Employee.company_id == company_id, Employee.user_id.in_(ids)
    ):
        first = (emp.preferred_name or emp.first_name or "").strip()
        name = f"{first} {(emp.last_name or '').strip()}".strip()
        if name:
            out.setdefault(emp.user_id, name)
    return out


def _user_name(
    user: User | None, hr_names: dict[UUID, str] | None = None
) -> str | None:
    """A person's name for printing: profile name, else HR employee name, else email."""
    if user is None:
        return None
    if user.profile and user.profile.full_name:
        return user.profile.full_name
    if hr_names and user.id in hr_names:
        return hr_names[user.id]
    return user.email


def _day_window(date_from: date_type, date_to: date_type) -> tuple[datetime, datetime]:
    """[date_from 00:00, date_to+1d 00:00) in UTC — date_to is inclusive."""
    return (
        datetime.combine(date_from, time.min, tzinfo=UTC),
        datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC),
    )


def calendar_events_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type,
    date_to: date_type,
    user_id: UUID | None = None,
) -> dict:
    """A printable, day-grouped listing of calendar events in a date range —
    legacy parity: Odoo's `calendar.print.wizard` / "Calendar Events" report,
    which queried `calendar.event` directly (Time, Event, Attendees,
    Duration, Location) with no facility-specific join at all.

    `user_id`, when given, narrows to events that user organizes OR attends —
    the same "mine" filter the legacy wizard's "User's Calendar" mode applied
    (`user_id = ... OR partner_ids in [...]`). With no `user_id`, every
    non-cancelled event company-wide in range is included.

    Deliberately has no room/personnel/reservation-number columns — Facility
    already has its own richer "Facility Schedule" report
    (`facility/reports/calendar-print`) for that; this one stays a generic
    Calendar capability so it means the same thing for every event
    regardless of what, if anything, created it.
    """
    window_start, window_end = _day_window(date_from, date_to)

    query = db.query(CalendarEvent).filter(
        CalendarEvent.company_id == company_id,
        CalendarEvent.is_cancelled.is_(False),
        CalendarEvent.start_at < window_end,
        CalendarEvent.end_at >= window_start,
    )
    if user_id is not None:
        attendee_event_ids = db.query(CalendarAttendee.event_id).filter(
            CalendarAttendee.user_id == user_id
        )
        query = query.filter(
            or_(
                CalendarEvent.owner_id == user_id,
                CalendarEvent.id.in_(attendee_event_ids),
            )
        )
    events = query.order_by(CalendarEvent.start_at).all()

    attendee_rows = (
        db.query(CalendarAttendee.event_id, CalendarAttendee.user_id)
        .filter(CalendarAttendee.event_id.in_([e.id for e in events]))
        .all()
        if events
        else []
    )
    attendee_user_ids_by_event: dict[UUID, list[UUID]] = defaultdict(list)
    for event_id, attendee_user_id in attendee_rows:
        attendee_user_ids_by_event[event_id].append(attendee_user_id)

    all_user_ids = {uid for uids in attendee_user_ids_by_event.values() for uid in uids}
    hr_names = _employee_names(db, company_id, all_user_ids | {user_id})
    user_names = (
        {
            user.id: _user_name(user, hr_names) or str(user.id)
            for user in db.query(User)
            .options(joinedload(User.profile))
            .filter(User.id.in_(all_user_ids))
            .all()
        }
        if all_user_ids
        else {}
    )

    days_map: dict[date_type, list[dict]] = defaultdict(list)
    for event in events:
        attendees = [
            user_names.get(uid, str(uid))
            for uid in attendee_user_ids_by_event.get(event.id, [])
        ]
        duration_minutes = int((event.end_at - event.start_at).total_seconds() / 60)
        days_map[event.start_at.date()].append(
            {
                "start_at": event.start_at,
                "end_at": event.end_at,
                "title": event.title,
                "location": event.location,
                "attendees": attendees,
                "duration_minutes": duration_minutes,
            }
        )
    days = [
        {"date": day, "events": occurrences}
        for day, occurrences in sorted(days_map.items())
    ]

    filter_user = None
    if user_id is not None:
        target = (
            db.query(User)
            .options(joinedload(User.profile))
            .filter(User.id == user_id)
            .first()
        )
        filter_user = _user_name(target, hr_names) if target else None

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Calendar Events",
            "subtitle": "Printable schedule",
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "meta": {
            "date_from": date_from,
            "date_to": date_to,
            "filter_user": filter_user or "All Calendars",
        },
        "stats": {
            "events": len(events),
            "days": len(days),
        },
        "days": days,
    }
