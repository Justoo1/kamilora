"""Recurring Task Generation via Calendar's Recurrence Engine — Sprint 6
(ERP-521)."""

from datetime import date

from .test_schedule_details import _make_task_type, _make_user, _setup_reservation


def _schedule_detail_payload(task_type_id, user_id, **overrides):
    payload = {
        "task_type_id": str(task_type_id),
        # Non-custom patterns require an explicit in-range start_date; every
        # reservation in this file checks in on 2026-06-01.
        "start_date": "2026-06-01",
        "start_time": "09:00:00",
        "personnel_links": [{"user_id": str(user_id), "is_primary": True}],
    }
    payload.update(overrides)
    return payload


def _siblings(db, recurrence_id):
    from api.v1.calendar.models import CalendarEvent

    return (
        db.query(CalendarEvent)
        .filter(CalendarEvent.recurrence_id == recurrence_id)
        .order_by(CalendarEvent.recurrence_seq)
        .all()
    )


def _generated_tasks(db, schedule_detail_id):
    from api.v1.facility.models import FacilityTask

    return (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == schedule_detail_id)
        .order_by(FacilityTask.scheduled_start)
        .all()
    )


def test_single_pattern_creates_one_plain_event(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    event_id = resp.json()["calendar_event_id"]
    assert event_id is not None

    from api.v1.calendar.models import CalendarEvent

    event = db.query(CalendarEvent).filter(CalendarEvent.id == event_id).first()
    assert event.recurrence_id is None
    assert event.res_model == "facility_schedule_detail"

    # Even a one-off pattern materializes its occurrence as a FacilityTask, so
    # the open-tasks queue and scheduler can see it (ERP-534 prerequisite).
    tasks = _generated_tasks(db, resp.json()["id"])
    assert len(tasks) == 1
    assert tasks[0].calendar_event_id == event.id
    assert tasks[0].task_type_id == task_type.id


def test_every_day_pattern_materializes_daily_occurrences_across_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    # reservation spans 2026-06-01 through 2026-06-05 (5 days inclusive)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id, user.id, schedule_pattern="every_day"
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    from api.v1.calendar.models import CalendarEvent

    base_event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == resp.json()["calendar_event_id"])
        .first()
    )
    assert base_event.recurrence_id is not None
    siblings = _siblings(db, base_event.recurrence_id)
    assert len(siblings) == 5
    assert [e.start_at.date() for e in siblings] == [
        date(2026, 6, 1),
        date(2026, 6, 2),
        date(2026, 6, 3),
        date(2026, 6, 4),
        date(2026, 6, 5),
    ]
    assert all(e.res_model == "facility_schedule_detail" for e in siblings)

    # One FacilityTask per materialized occurrence, each pointing at its own
    # sibling event — this is what makes recurring work visible to ERP-534's
    # open-tasks queue instead of only standalone POST /facility/tasks rows.
    tasks = _generated_tasks(db, resp.json()["id"])
    assert [t.calendar_event_id for t in tasks] == [e.id for e in siblings]
    assert [t.scheduled_start for t in tasks] == [e.start_at for e in siblings]
    assert [t.scheduled_end for t in tasks] == [e.end_at for e in siblings]


def test_weekdays_only_pattern_skips_weekends(
    client, db, seeded_company, facility_coordinator_headers
):
    from .conftest import (
        _make_partner,
        _make_reservation,
        _make_reservation_line,
        _make_room,
    )

    # 2026-06-01 is a Monday; span two full weeks to include weekends.
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 6, 1),
        checkout_date=date(2026, 6, 12),
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id, user.id, schedule_pattern="weekdays_only"
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    from api.v1.calendar.models import CalendarEvent

    base_event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == resp.json()["calendar_event_id"])
        .first()
    )
    siblings = _siblings(db, base_event.recurrence_id)
    weekdays = {e.start_at.weekday() for e in siblings}
    assert weekdays.issubset({0, 1, 2, 3, 4})  # Mon-Fri only, no Sat(5)/Sun(6)
    assert len(siblings) == 10  # two full Mon-Fri weeks


def test_custom_pattern_bypasses_recurrence_creates_standalone_events(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id,
            user.id,
            schedule_pattern="custom",
            selected_dates=["2026-06-01", "2026-06-03"],
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    from api.v1.calendar.models import CalendarEvent

    events = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.res_model == "facility_schedule_detail",
            CalendarEvent.res_id == resp.json()["id"],
        )
        .order_by(CalendarEvent.start_at)
        .all()
    )
    assert len(events) == 2
    assert all(e.recurrence_id is None for e in events)
    assert [e.start_at.date() for e in events] == [date(2026, 6, 1), date(2026, 6, 3)]
    # The response's calendar_event_id is the first (earliest) standalone event.
    assert resp.json()["calendar_event_id"] == str(events[0].id)

    tasks = _generated_tasks(db, resp.json()["id"])
    assert [t.calendar_event_id for t in tasks] == [e.id for e in events]


def test_reschedule_this_event_only_touches_the_base_occurrence(
    client, db, seeded_company, facility_coordinator_headers
):
    # reschedule_schedule_detail always targets the schedule detail's anchor
    # (base/first) event — per-occurrence mid-series editing is Sprint 8's
    # job (ERP-535), operating directly on individual CalendarEvent/
    # FacilityTask rows, not through this schedule-detail-level endpoint. So
    # from the base event, this_event can only ever affect occurrence 0.
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id, user.id, schedule_pattern="every_day"
        ),
        headers=facility_coordinator_headers,
    )
    schedule_detail_id = resp.json()["id"]

    from api.v1.calendar.models import CalendarEvent

    base_event_id = resp.json()["calendar_event_id"]
    base_event = (
        db.query(CalendarEvent).filter(CalendarEvent.id == base_event_id).first()
    )
    recurrence_id = base_event.recurrence_id

    reschedule_resp = client.patch(
        f"/facility/schedule-details/{schedule_detail_id}/reschedule",
        json={"new_start_time": "14:00:00", "recurrence_update": "this_event"},
        headers=facility_coordinator_headers,
    )
    assert reschedule_resp.status_code == 200, reschedule_resp.text

    db.expire_all()
    refreshed = _siblings(db, recurrence_id)
    assert refreshed[0].start_at.hour == 14
    assert refreshed[0].is_exception is True
    for event in refreshed[1:]:
        assert event.start_at.hour == 9

    # The generated FacilityTask rows track the events they were built from,
    # so scheduled_start/end never go stale after a reschedule.
    tasks = _generated_tasks(db, schedule_detail_id)
    # Ordered by scheduled_start: day 1 moved to 14:00 still precedes day 2.
    assert [t.scheduled_start.hour for t in tasks] == [14, 9, 9, 9, 9]
    by_event = {t.calendar_event_id: t for t in tasks}
    for event in refreshed:
        assert by_event[event.id].scheduled_start == event.start_at
        assert by_event[event.id].scheduled_end == event.end_at


def test_reschedule_all_events_shifts_every_occurrence(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id, user.id, schedule_pattern="every_day"
        ),
        headers=facility_coordinator_headers,
    )
    schedule_detail_id = resp.json()["id"]

    from api.v1.calendar.models import CalendarEvent

    base_event_id = resp.json()["calendar_event_id"]
    base_event = (
        db.query(CalendarEvent).filter(CalendarEvent.id == base_event_id).first()
    )
    recurrence_id = base_event.recurrence_id

    reschedule_resp = client.patch(
        f"/facility/schedule-details/{schedule_detail_id}/reschedule",
        json={"new_start_time": "14:00:00", "recurrence_update": "all_events"},
        headers=facility_coordinator_headers,
    )
    assert reschedule_resp.status_code == 200, reschedule_resp.text

    db.expire_all()
    refreshed = _siblings(db, recurrence_id)
    assert len(refreshed) == 5
    assert all(event.start_at.hour == 14 for event in refreshed)

    tasks = _generated_tasks(db, schedule_detail_id)
    assert len(tasks) == 5
    assert all(task.scheduled_start.hour == 14 for task in tasks)
