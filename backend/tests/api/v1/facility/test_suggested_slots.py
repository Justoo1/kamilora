"""Suggested time slots — Sprint 8 (ERP-528).

The backend half of "this person is double-booked; when *could* they do it?".
Strictly a read: it proposes windows and writes nothing, which is why it calls
the hour-sum helpers directly rather than check_personnel_availability(),
whose cap branch flushes an alert row.
"""

from datetime import UTC, date, datetime, timedelta

from .conftest import _set_employee_hour_caps
from .test_schedule_details import _make_user
from .test_task_assignment import _approve_leave

# A Monday, clear of the other facility tests' days — and far enough out that
# the endpoint's "never suggest a slot in the past" floor never reaches it.
SLOT_DAY = date(2030, 10, 7)


def _busy(db, company, user, day, start, end):
    """A busy calendar event with `user` as an attendee — the only thing the
    suggester treats as unavailable time (alongside approved leave)."""
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    event = CalendarEvent(
        company_id=company.id,
        title="Existing commitment",
        start_at=datetime(day.year, day.month, day.day, *start, tzinfo=UTC),
        end_at=datetime(day.year, day.month, day.day, *end, tzinfo=UTC),
        owner_id=user.id,
    )
    db.add(event)
    db.flush()
    db.add(CalendarAttendee(company_id=company.id, event_id=event.id, user_id=user.id))
    db.commit()
    return event


def _suggest(
    client,
    headers,
    user_id,
    *,
    duration_minutes,
    start,
    days_to_scan=None,
    other_user_ids=(),
):
    params = {
        "duration_minutes": duration_minutes,
        "date_range_start": start.isoformat(),
    }
    if days_to_scan is not None:
        params["days_to_scan"] = days_to_scan
    if other_user_ids:
        params["other_user_ids"] = [str(u) for u in other_user_ids]
    resp = client.get(
        f"/facility/personnel/{user_id}/suggest-slots", params=params, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _starts(slots):
    return [datetime.fromisoformat(s["start_at"]) for s in slots]


def _at(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


def test_suggests_gaps_around_existing_events(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)
    _busy(db, seeded_company, user, SLOT_DAY, (9, 0), (10, 0))
    _busy(db, seeded_company, user, SLOT_DAY, (14, 0), (15, 0))

    slots = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=60,
        start=SLOT_DAY,
        days_to_scan=1,
    )

    # 08:00 work-day start → 09:00, then 10:00 → 14:00, then 15:00 → 18:00.
    assert _starts(slots) == [
        _at(SLOT_DAY, 8),
        _at(SLOT_DAY, 10),
        _at(SLOT_DAY, 15),
    ]
    assert datetime.fromisoformat(slots[0]["end_at"]) == _at(SLOT_DAY, 9)


def test_empty_day_yields_one_whole_window_slot_per_day(
    client, db, seeded_company, facility_coordinator_headers
):
    """Fewer than max_suggestions (5) when there is little to suggest — the
    walk emits one candidate per gap, and a free day is a single gap."""
    user = _make_user(client, db, seeded_company)

    slots = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=60,
        start=SLOT_DAY + timedelta(days=7),
        days_to_scan=1,
    )
    assert _starts(slots) == [_at(SLOT_DAY + timedelta(days=7), 8)]


def test_skips_a_leave_day_entirely(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)
    leave_day = SLOT_DAY + timedelta(days=14)
    _approve_leave(db, seeded_company, user, start=leave_day, end=leave_day)

    slots = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=60,
        start=leave_day,
        days_to_scan=2,
    )

    # The leave day contributes nothing even though the calendar is empty;
    # the day after it is wide open.
    assert _starts(slots) == [_at(leave_day + timedelta(days=1), 8)]


def test_respects_the_daily_hour_cap(client, db, fresh_company, other_tenant_headers):
    """A slot that would push the person past their daily cap is not suggested
    — the same ceiling assignment itself enforces, applied before proposing."""
    user = _make_user(client, db, fresh_company)
    _set_employee_hour_caps(db, user, company=fresh_company, daily=0.5)
    day = SLOT_DAY + timedelta(days=21)

    assert (
        _suggest(
            client,
            other_tenant_headers,
            user.id,
            duration_minutes=60,
            start=day,
            days_to_scan=1,
        )
        == []
    )

    # Under the cap, the same wide-open day suggests normally — proving the
    # cap is what filtered the hour-long request, not an empty scan.
    assert _starts(
        _suggest(
            client,
            other_tenant_headers,
            user.id,
            duration_minutes=15,
            start=day,
            days_to_scan=1,
        )
    ) == [_at(day, 8)]


def test_ignores_gaps_shorter_than_the_requested_duration(
    client, db, fresh_company, other_tenant_headers
):
    # Caps raised out of the way: this day is booked solid enough that the
    # default 8h daily cap would otherwise skip it before any gap is walked.
    user = _make_user(client, db, fresh_company)
    _set_employee_hour_caps(db, user, company=fresh_company, daily=24, weekly=168)
    day = SLOT_DAY + timedelta(days=28)
    _busy(db, fresh_company, user, day, (8, 0), (17, 45))

    assert (
        _suggest(
            client,
            other_tenant_headers,
            user.id,
            duration_minutes=30,
            start=day,
            days_to_scan=1,
        )
        == []
    )
    # The leftover 15 minutes is offered to a 15-minute request.
    assert _starts(
        _suggest(
            client,
            other_tenant_headers,
            user.id,
            duration_minutes=15,
            start=day,
            days_to_scan=1,
        )
    ) == [_at(day, 17, 45)]


def test_caps_at_five_suggestions(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)
    day = SLOT_DAY + timedelta(days=35)
    for hour in range(9, 16):
        _busy(db, seeded_company, user, day, (hour, 0), (hour, 30))

    slots = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=30,
        start=day,
        days_to_scan=3,
    )

    # Eight gaps qualify on this day alone (08:00–09:00, then seven half-hour
    # gaps between meetings and the 15:30–18:00 tail); only five come back,
    # and the scan stops rather than spilling into the next day.
    assert len(slots) == 5
    assert _starts(slots) == [
        _at(day, 8),
        _at(day, 9, 30),
        _at(day, 10, 30),
        _at(day, 11, 30),
        _at(day, 12, 30),
    ]


def test_slots_must_suit_every_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    """A slot only the conflicted person is free for would move the clash onto
    a co-assignee — the busy time of everyone on the work is respected."""
    user = _make_user(client, db, seeded_company)
    other = _make_user(client, db, seeded_company)
    day = SLOT_DAY + timedelta(days=42)
    _busy(db, seeded_company, user, day, (9, 0), (10, 0))
    _busy(db, seeded_company, other, day, (8, 0), (9, 0))
    _busy(db, seeded_company, other, day, (10, 0), (11, 0))

    alone = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=60,
        start=day,
        days_to_scan=1,
    )
    assert _starts(alone)[:2] == [_at(day, 8), _at(day, 10)]

    together = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=60,
        start=day,
        days_to_scan=1,
        other_user_ids=[other.id],
    )
    assert _starts(together) == [_at(day, 11)]


def test_never_suggests_a_slot_in_the_past(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)
    yesterday = datetime.now(UTC).date() - timedelta(days=1)

    slots = _suggest(
        client,
        facility_coordinator_headers,
        user.id,
        duration_minutes=15,
        start=yesterday,
        days_to_scan=3,
    )
    now = datetime.now(UTC)
    assert slots, "the days ahead are free, so something should be offered"
    assert all(start >= now for start in _starts(slots))
