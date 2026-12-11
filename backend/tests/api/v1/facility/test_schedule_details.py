"""Schedule Details — personnel assignment & availability checks (Sprint 4:
ERP-513, ERP-514, ERP-515)."""

import uuid
from datetime import date

from api.v1.facility.models import ReservationState
from core.security import generate_otp

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_task_type,
)


def _make_user(client, db, company):
    from api.v1.users.models import User

    email = f"personnel_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company.id
    db.commit()
    db.refresh(user)
    return user


def _setup_reservation(client, db, company):
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db,
        company,
        partner,
        checkin_date=date(2026, 6, 1),
        checkout_date=date(2026, 6, 5),
    )
    _make_reservation_line(db, company, reservation, room)
    task_type = _make_task_type(db, company)
    return reservation, task_type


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


def test_create_schedule_detail_happy_path(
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
    body = resp.json()
    assert body["reservation_id"] == str(reservation.id)
    assert len(body["personnel_links"]) == 1
    assert body["personnel_links"][0]["user_id"] == str(user.id)


def test_create_schedule_detail_event_includes_room_and_study_team(
    client, db, seeded_company, facility_coordinator_headers
):
    """Regression test: the calendar event materialized by "Add Schedule"
    must surface the room and the reservation's study team (director,
    coordinator, lead technician) — previously only the task type and
    reservation number ever reached the event."""
    from api.v1.calendar.models import CalendarEvent

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, name="Vivarium 3")
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 6, 1),
        checkout_date=date(2026, 6, 5),
        study_number="STU-001",
        study_director="Dr. Ada Byron",
        coordinator="Grace Hopper",
        lead_technician="Alan Turing",
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == body["calendar_event_id"])
        .first()
    )
    assert event.location == "Vivarium 3"
    assert "Study STU-001" in event.description
    assert "Study Director: Dr. Ada Byron" in event.description
    assert "Coordinator: Grace Hopper" in event.description
    assert "Lead Technician: Alan Turing" in event.description


def test_create_schedule_detail_requires_personnel(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, uuid.uuid4(), personnel_links=[]),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_create_schedule_detail_requires_task_type_duration(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    no_duration_type = _make_task_type(
        db, seeded_company, default_duration_minutes=None
    )

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(no_duration_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_create_schedule_detail_cross_company_reservation_404(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, fresh_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_list_and_get_schedule_details(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    create_resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    schedule_detail_id = create_resp.json()["id"]

    list_resp = client.get(
        f"/facility/reservations/{reservation.id}/schedule-details",
        headers=facility_coordinator_headers,
    )
    assert list_resp.status_code == 200, list_resp.text
    assert len(list_resp.json()) == 1

    get_resp = client.get(
        f"/facility/schedule-details/{schedule_detail_id}",
        headers=facility_coordinator_headers,
    )
    assert get_resp.status_code == 200, get_resp.text
    assert get_resp.json()["id"] == schedule_detail_id


def test_create_schedule_detail_rejects_leave_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.hr.models import Employee, EmployeeLeave, EmploymentType, LeaveStatus

    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    employee = Employee(
        company_id=seeded_company.id,
        first_name="Leave",
        last_name="Taker",
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(employee)
    db.flush()
    db.add(
        EmployeeLeave(
            company_id=seeded_company.id,
            employee_id=employee.id,
            start_date=date(2026, 5, 30),
            end_date=date(2026, 6, 2),
            status=LeaveStatus.approved,
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "leave_conflict"


def test_create_schedule_detail_rejects_calendar_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    from datetime import UTC, datetime

    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    conflicting_event = CalendarEvent(
        company_id=seeded_company.id,
        title="Existing meeting",
        start_at=datetime(2026, 6, 1, 9, 15, tzinfo=UTC),
        end_at=datetime(2026, 6, 1, 9, 45, tzinfo=UTC),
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
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "calendar_conflict"


def test_create_schedule_detail_override_bypasses_conflict_and_audits(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.hr.models import Employee, EmployeeLeave, EmploymentType, LeaveStatus

    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    employee = Employee(
        company_id=seeded_company.id,
        first_name="Leave",
        last_name="Taker",
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(employee)
    db.flush()
    db.add(
        EmployeeLeave(
            company_id=seeded_company.id,
            employee_id=employee.id,
            start_date=date(2026, 5, 30),
            end_date=date(2026, 6, 2),
            status=LeaveStatus.approved,
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, allow_overtime=True),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    from api.v1.chatter.models import Message

    notes = (
        db.query(Message)
        .filter(
            Message.res_model == "facility.reservation",
            Message.res_id == reservation.id,
        )
        .all()
    )
    assert any("Availability conflict overridden" in (n.body or "") for n in notes)


def test_create_schedule_detail_rejects_number_exceeding_reservation_total(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id, user.id, no_of_test_systems=reservation.no_of_test_systems + 1
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "cannot exceed" in resp.json()["message"]


def test_create_schedule_detail_allows_number_below_reservation_total(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id, user.id, no_of_test_systems=reservation.no_of_test_systems - 1
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text


def test_create_schedule_detail_rejects_zero(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, no_of_test_systems=0),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_create_schedule_detail_blocked_on_done_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    reservation.state = ReservationState.done
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "'Done'" in resp.json()["message"]  # label, not code (CB-17)


def test_create_schedule_detail_blocked_on_cancelled_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)
    reservation.state = ReservationState.cancel
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text


# ---------------------------------------------------------------------------
# Explicit, bounded start date — no schedule date may fall outside the
# reservation's own [checkin_date, checkout_date] window, for any pattern.
# ---------------------------------------------------------------------------


def test_create_schedule_detail_requires_start_date_for_non_custom_pattern(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    payload = _schedule_detail_payload(task_type.id, user.id)
    del payload["start_date"]

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=payload,
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "start_date is required" in resp.json()["message"]


def test_create_schedule_detail_rejects_start_date_before_checkin(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, start_date="2026-05-31"),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    message = resp.json()["message"]
    assert "start_date 2026-05-31" in message
    # The rejection names the range it was measured against.
    assert "2026-06-01 to 2026-06-05" in message


def test_create_schedule_detail_rejects_start_date_after_checkout(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, start_date="2026-06-06"),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "start_date 2026-06-06" in resp.json()["message"]


def test_create_schedule_detail_honours_mid_range_start_date(
    client, db, seeded_company, facility_coordinator_headers
):
    """The whole point of the field: a schedule can start on day 3 of the
    booking, not just its check-in."""
    from api.v1.facility.models import FacilityTask

    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, start_date="2026-06-03"),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["start_date"] == "2026-06-03"

    tasks = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == resp.json()["id"])
        .all()
    )
    assert [t.scheduled_start.date() for t in tasks] == [date(2026, 6, 3)]


def test_every_day_pattern_starts_at_start_date_and_stops_at_checkout(
    client, db, seeded_company, facility_coordinator_headers
):
    """Regression guard on both boundaries at once: the recurrence now begins
    where the coordinator said, and still ends at the reservation's
    checkout_date."""
    from api.v1.facility.models import FacilityTask

    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id,
            user.id,
            schedule_pattern="every_day",
            start_date="2026-06-03",
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    tasks = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == resp.json()["id"])
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    assert [t.scheduled_start.date() for t in tasks] == [
        date(2026, 6, 3),
        date(2026, 6, 4),
        date(2026, 6, 5),
    ]


def test_weekdays_only_pattern_stays_inside_reservation_range(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import FacilityTask

    # 2026-06-01 is a Monday; book two full weeks so weekends are in range.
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
            task_type.id,
            user.id,
            schedule_pattern="weekdays_only",
            start_date="2026-06-08",
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    tasks = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == resp.json()["id"])
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    days = [t.scheduled_start.date() for t in tasks]
    assert days == [
        date(2026, 6, 8),
        date(2026, 6, 9),
        date(2026, 6, 10),
        date(2026, 6, 11),
        date(2026, 6, 12),
    ]
    assert all(reservation.checkin_date <= d <= reservation.checkout_date for d in days)


def test_create_schedule_detail_rejects_custom_date_outside_reservation_range(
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
            selected_dates=["2026-06-02", "2026-06-09"],
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    message = resp.json()["message"]
    assert "2026-06-09" in message
    assert "2026-06-01 to 2026-06-05" in message
    # The in-range date is not reported as an offender.
    assert "2026-06-02" not in message


def test_create_schedule_detail_custom_pattern_ignores_start_date(
    client, db, seeded_company, facility_coordinator_headers
):
    """`custom` anchors on min(selected_dates); the column stays NULL there so
    it never claims an anchor the pattern doesn't use."""
    reservation, task_type = _setup_reservation(client, db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id,
            user.id,
            schedule_pattern="custom",
            start_date="2026-06-04",
            selected_dates=["2026-06-02", "2026-06-03"],
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["start_date"] is None
