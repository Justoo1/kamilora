"""Dosing Interval Groups — Sprint 6 (ERP-519)."""

from api.v1.facility.models import FacilityReservation, FacilityTask, ReservationState

from .test_schedule_details import _make_user, _setup_reservation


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


def _create_schedule_detail(
    client,
    db,
    seeded_company,
    headers,
    *,
    no_of_test_systems=10,
    dosing_interval_minutes=15,
    **overrides,
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id,
            user.id,
            no_of_test_systems=no_of_test_systems,
            dosing_interval_minutes=dosing_interval_minutes,
            **overrides,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_group_computes_cumulative_offset_from_prior_durations(
    client, db, seeded_company, facility_coordinator_headers
):
    """Offset is dosing_interval × test systems already grouped before this
    one — i.e. groups run back-to-back, not at a fixed dosing_interval ×
    ordinal-position cadence. Sizes 3, then 2, then 4 at a 15-min interval:
    group 2 starts once group 1's own 45-min duration has elapsed, etc."""
    schedule_detail = _create_schedule_detail(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        dosing_interval_minutes=15,
    )
    sd_id = schedule_detail["id"]

    resp1 = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp1.status_code == 201, resp1.text
    assert resp1.json()["computed_start_offset_minutes"] == 0

    resp2 = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 2", "group_size": 2},
        headers=facility_coordinator_headers,
    )
    assert resp2.status_code == 201, resp2.text
    assert resp2.json()["computed_start_offset_minutes"] == 45  # 15 * 3

    resp3 = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 3", "group_size": 4},
        headers=facility_coordinator_headers,
    )
    assert resp3.status_code == 201, resp3.text
    assert resp3.json()["computed_start_offset_minutes"] == 75  # 15 * (3 + 2)


def test_create_group_rejects_oversubscription(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers, no_of_test_systems=5
    )
    sd_id = schedule_detail["id"]

    resp = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    resp2 = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 2", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp2.status_code == 422, resp2.text


def test_create_group_requires_dosing_interval_set(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        dosing_interval_minutes=None,
    )
    sd_id = schedule_detail["id"]

    resp = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_create_group_extends_shared_schedule_detail_event(
    client, db, seeded_company, facility_coordinator_headers
):
    """Groups no longer spawn their own calendar event (matching legacy
    Odoo, where every `schedule.groups` row points at ONE shared
    `calendar.event`) — instead each group extends the schedule detail's own
    event to the summed total duration and lists the breakdown in its
    description."""
    schedule_detail = _create_schedule_detail(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        dosing_interval_minutes=15,
    )
    sd_id = schedule_detail["id"]
    event_id = schedule_detail["calendar_event_id"]
    assert event_id is not None

    from api.v1.calendar.models import CalendarEvent

    resp1 = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp1.status_code == 201, resp1.text
    assert "calendar_event_id" not in resp1.json()

    event = db.query(CalendarEvent).filter(CalendarEvent.id == event_id).first()
    assert (event.end_at - event.start_at).total_seconds() / 60 == 45  # 15 * 3
    assert "Group 1" in event.description

    resp2 = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 2", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp2.status_code == 201, resp2.text

    db.refresh(event)
    assert (event.end_at - event.start_at).total_seconds() / 60 == 90  # 15 * 6
    assert "Group 1" in event.description
    assert "Group 2" in event.description

    task = (
        db.query(FacilityTask).filter(FacilityTask.schedule_detail_id == sd_id).first()
    )
    assert task.scheduled_end == event.end_at


def test_create_group_rejects_non_single_pattern(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail = _create_schedule_detail(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        dosing_interval_minutes=15,
        schedule_pattern="every_day",
    )
    sd_id = schedule_detail["id"]

    resp = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_list_and_get_groups(client, db, seeded_company, facility_coordinator_headers):
    schedule_detail = _create_schedule_detail(
        client, db, seeded_company, facility_coordinator_headers
    )
    sd_id = schedule_detail["id"]
    create_resp = client.post(
        f"/facility/schedule-details/{sd_id}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    group_id = create_resp.json()["id"]

    list_resp = client.get(
        f"/facility/schedule-details/{sd_id}/groups",
        headers=facility_coordinator_headers,
    )
    assert list_resp.status_code == 200, list_resp.text
    assert len(list_resp.json()) == 1

    get_resp = client.get(
        f"/facility/schedule-groups/{group_id}", headers=facility_coordinator_headers
    )
    assert get_resp.status_code == 200, get_resp.text
    assert get_resp.json()["id"] == group_id


def test_create_group_blocked_on_done_reservation(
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
    reservation.state = ReservationState.done
    db.commit()

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/groups",
        json={"group_label": "Group 1", "group_size": 3},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
