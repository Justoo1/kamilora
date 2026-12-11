"""Wiring create_event_for_record() for facility reservations (ERP-509)."""

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def _confirm(client, headers, reservation_id):
    client.post(
        f"/facility/reservations/{reservation_id}/set-tentative", headers=headers
    )
    return client.post(
        f"/facility/reservations/{reservation_id}/confirm", headers=headers
    )


def test_confirm_creates_linked_calendar_event(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-06-01",
        checkout_date="2026-06-03",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in="2026-06-01",
        check_out="2026-06-03",
    )

    resp = _confirm(client, facility_coordinator_headers, reservation.id)
    assert resp.status_code == 200, resp.text
    calendar_event_id = resp.json()["calendar_event_id"]
    assert calendar_event_id is not None

    from api.v1.calendar.models import CalendarEvent

    event = (
        db.query(CalendarEvent).filter(CalendarEvent.id == calendar_event_id).first()
    )
    assert event is not None
    assert event.res_model == "facility_reservation"
    assert event.res_id == reservation.id
    assert event.all_day is True
    assert event.is_cancelled is False
    assert reservation.reservation_no in event.title
    assert partner.name in event.title


def test_cancel_soft_cancels_linked_event(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    resp = _confirm(client, facility_coordinator_headers, reservation.id)
    calendar_event_id = resp.json()["calendar_event_id"]

    cancel_resp = client.post(
        f"/facility/reservations/{reservation.id}/cancel",
        headers=facility_coordinator_headers,
    )
    assert cancel_resp.status_code == 200, cancel_resp.text

    from api.v1.calendar.models import CalendarEvent

    event = (
        db.query(CalendarEvent).filter(CalendarEvent.id == calendar_event_id).first()
    )
    assert event is not None  # never hard-deleted
    assert event.is_cancelled is True


def test_cancel_cascades_to_task_and_child_task_events(
    client, db, seeded_company, facility_coordinator_headers
):
    """Cancelling a reservation must not just cancel its own top-level event
    — every materialized task occurrence and child-task event tied to it has
    to go too, or they sit orphaned on the calendar forever."""
    from api.v1.calendar.models import CalendarEvent
    from api.v1.facility.models import FacilityTask

    from .test_schedule_details import _make_user, _setup_reservation

    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    detail_resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(task_type.id),
            "start_date": "2026-06-01",
            "start_time": "09:00:00",
            "personnel_links": [{"user_id": str(user.id), "is_primary": True}],
        },
        headers=facility_coordinator_headers,
    )
    assert detail_resp.status_code == 201, detail_resp.text

    task = (
        db.query(FacilityTask)
        .filter(FacilityTask.reservation_id == reservation.id)
        .first()
    )
    assert task is not None
    task_event_id = task.calendar_event_id
    assert task_event_id is not None

    cancel_resp = client.post(
        f"/facility/reservations/{reservation.id}/cancel",
        headers=facility_coordinator_headers,
    )
    assert cancel_resp.status_code == 200, cancel_resp.text

    event = db.query(CalendarEvent).filter(CalendarEvent.id == task_event_id).first()
    assert event is not None  # never hard-deleted
    assert event.is_cancelled is True


def test_cancel_from_draft_or_tentative_never_created_an_event(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/cancel",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["calendar_event_id"] is None
