"""Child Task & Blood Collection Sub-Records — Sprint 6 (ERP-520)."""

from datetime import time

from api.v1.facility.models import FacilityReservation, ReservationState

from .conftest import _task_type_name
from .test_schedule_details import _make_task_type, _make_user, _setup_reservation


def _schedule_detail_payload(task_type_id, user_id, **overrides):
    payload = {
        "task_type_id": str(task_type_id),
        # Non-custom patterns require an explicit in-range start_date;
        # _setup_reservation books 2026-06-01..2026-06-05.
        "start_date": "2026-06-01",
        "start_time": "09:00:00",
        "personnel_links": [{"user_id": str(user_id), "is_primary": True}],
    }
    payload.update(overrides)
    return payload


def _create_schedule_detail(client, db, seeded_company, headers):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_general_child_task(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            # Deliberately a different day/time from the schedule detail's own
            # 2026-06-01 09:00 dose — proves this is the coordinator's own
            # choice, not derived from the parent.
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["kind"] == "general"
    assert body["personnel_user_ids"] == [str(user.id)]
    assert body["calendar_event_id"] is not None
    assert body["scheduled_start"].startswith("2026-06-02T14:00:00")

    from api.v1.calendar.models import CalendarEvent

    event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == body["calendar_event_id"])
        .first()
    )
    assert event.start_at.date().isoformat() == "2026-06-02"
    assert event.start_at.time() == time(14, 0)
    assert event.title.startswith("Child Task: ")


def test_general_child_task_requires_start_date_and_time(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_general_child_task_rejects_start_date_outside_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            # Reservation books 2026-06-01..2026-06-05 (_setup_reservation).
            "start_date": "2026-06-09",
            "start_time": "09:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_general_child_task_rejects_calendar_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    """create_child_task must run the same check_personnel_availability gate
    create_schedule_detail does — a double-booked assignee 409s, same as the
    'main event' creation path (see test_schedule_details.py's calendar/leave
    conflict tests, which this mirrors)."""
    from datetime import UTC, datetime

    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    conflicting_event = CalendarEvent(
        company_id=seeded_company.id,
        title="Existing meeting",
        start_at=datetime(2026, 6, 2, 14, 15, tzinfo=UTC),
        end_at=datetime(2026, 6, 2, 14, 45, tzinfo=UTC),
        owner_id=user.id,
    )
    db.add(conflicting_event)
    db.flush()
    db.add(
        CalendarAttendee(
            company_id=seeded_company.id, event_id=conflicting_event.id, user_id=user.id
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "calendar_conflict"


def test_general_child_task_allow_overtime_bypasses_calendar_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    from datetime import UTC, datetime

    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    conflicting_event = CalendarEvent(
        company_id=seeded_company.id,
        title="Existing meeting",
        start_at=datetime(2026, 6, 2, 14, 15, tzinfo=UTC),
        end_at=datetime(2026, 6, 2, 14, 45, tzinfo=UTC),
        owner_id=user.id,
    )
    db.add(conflicting_event)
    db.flush()
    db.add(
        CalendarAttendee(
            company_id=seeded_company.id, event_id=conflicting_event.id, user_id=user.id
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
            "allow_overtime": True,
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["allow_overtime"] is True


def test_blood_collection_rejects_calendar_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    """Same gate, same order, for the offset-computed kind too — the
    schedule detail doses at 09:00, so a 30-min-before offset lands at 08:30,
    ending (task_type's default 30-min duration) at 09:00."""
    from datetime import UTC, datetime

    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    conflicting_event = CalendarEvent(
        company_id=seeded_company.id,
        title="Existing meeting",
        start_at=datetime(2026, 6, 1, 8, 45, tzinfo=UTC),
        end_at=datetime(2026, 6, 1, 9, 15, tzinfo=UTC),
        owner_id=user.id,
    )
    db.add(conflicting_event)
    db.flush()
    db.add(
        CalendarAttendee(
            company_id=seeded_company.id, event_id=conflicting_event.id, user_id=user.id
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "blood_collection",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "time_point_value": 30,
            "time_point_unit": "minutes",
            "relative_to": "before_dose",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "calendar_conflict"


def test_blood_collection_requires_time_point_fields(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "blood_collection",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_general_kind_rejects_time_point_fields(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
            "time_point_value": 30,
            "time_point_unit": "minutes",
            "relative_to": "before_dose",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_blood_collection_rejects_start_date_and_time(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "blood_collection",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "time_point_value": 30,
            "time_point_unit": "minutes",
            "relative_to": "before_dose",
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_blood_collection_computes_offset_before_dose(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "blood_collection",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "time_point_value": 30,
            "time_point_unit": "minutes",
            "relative_to": "before_dose",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["scheduled_start"].startswith("2026-06-01T08:30:00")

    from api.v1.calendar.models import CalendarEvent

    event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == body["calendar_event_id"])
        .first()
    )
    assert event.start_at.time() == time(8, 30)  # 09:00 dose - 30min
    assert event.title.startswith("Blood Collection: ")


def test_blood_collection_computes_offset_after_dose_in_hours(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "blood_collection",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "time_point_value": 2,
            "time_point_unit": "hours",
            "relative_to": "after_dose",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    from api.v1.calendar.models import CalendarEvent

    event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == resp.json()["calendar_event_id"])
        .first()
    )
    assert event.start_at.time() == time(11, 0)  # 09:00 dose + 2h


def test_create_child_task_rejects_inactive_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    user.active = False
    db.commit()

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_list_and_get_child_tasks(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    create_resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    child_task_id = create_resp.json()["id"]

    list_resp = client.get(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        headers=facility_coordinator_headers,
    )
    assert list_resp.status_code == 200, list_resp.text
    assert len(list_resp.json()) == 1

    get_resp = client.get(
        f"/facility/child-tasks/{child_task_id}", headers=facility_coordinator_headers
    )
    assert get_resp.status_code == 200, get_resp.text
    assert get_resp.json()["id"] == child_task_id

    summary_resp = client.get(
        f"/facility/child-tasks/{child_task_id}/summary",
        headers=facility_coordinator_headers,
    )
    assert summary_resp.status_code == 200, summary_resp.text
    summary = summary_resp.json()
    assert summary["kind"] == "general"
    assert summary["task_type_name"] == _task_type_name(db, task_type)
    assert summary["reservation_id"] == schedule_detail["reservation_id"]
    assert summary["scheduled_start"].startswith("2026-06-02T14:00:00")


def test_create_child_task_blocked_on_cancelled_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    reservation = (
        db.query(FacilityReservation)
        .filter(FacilityReservation.id == schedule_detail["reservation_id"])
        .first()
    )
    reservation.state = ReservationState.cancel
    db.commit()

    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "kind": "general",
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": "2026-06-02",
            "start_time": "14:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
