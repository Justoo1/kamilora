"""Employee Schedule Alerts & Notifications — Sprint 5 (ERP-516, ERP-517,
ERP-518)."""

import uuid
from datetime import UTC, date, datetime, time, timedelta

import api.v1.facility.tasks as facility_tasks
from core.security import generate_otp

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_task_type,
    _set_employee_hour_caps,
)


def _make_user(client, db, company):
    from api.v1.users.models import User

    email = f"alert_user_{uuid.uuid4().hex[:8]}@test.com"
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


def _login(client, email, password):
    resp = client.post("/auth/token", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _make_user_with_headers(client, db, company):
    """A bare user (no facility role) plus login headers — for manager-owned
    alert access, which must work without any facility permission."""
    from api.v1.users.models import User

    email = f"alert_manager_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company.id
    db.commit()
    db.refresh(user)
    return user, _login(client, email, password)


def _make_employee_with_manager(db, company, user, manager_user=None):
    from api.v1.hr.models import Employee, EmploymentType

    manager_employee = None
    if manager_user is not None:
        manager_employee = Employee(
            company_id=company.id,
            first_name="Manager",
            last_name=f"Person-{uuid.uuid4().hex[:6]}",
            employment_type=EmploymentType.full_time,
            user_id=manager_user.id,
        )
        db.add(manager_employee)
        db.flush()
    employee = Employee(
        company_id=company.id,
        first_name="Report",
        last_name=f"Person-{uuid.uuid4().hex[:6]}",
        employment_type=EmploymentType.full_time,
        user_id=user.id,
        manager_id=manager_employee.id if manager_employee else None,
    )
    db.add(employee)
    db.commit()
    return employee


def _setup_reservation(
    db,
    company,
    *,
    checkin=date(2026, 6, 1),
    checkout=date(2026, 6, 5),
    task_type_minutes=30,
):
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db, company, partner, checkin_date=checkin, checkout_date=checkout
    )
    _make_reservation_line(db, company, reservation, room)
    task_type = _make_task_type(db, company, default_duration_minutes=task_type_minutes)
    return reservation, task_type


def _schedule_detail_payload(task_type_id, user_id, **overrides):
    payload = {
        "task_type_id": str(task_type_id),
        # Non-custom patterns require an explicit in-range start_date;
        # _setup_reservation's default check-in.
        "start_date": "2026-06-01",
        "start_time": "09:00:00",
        "personnel_links": [{"user_id": str(user_id), "is_primary": True}],
    }
    payload.update(overrides)
    return payload


def test_hour_cap_breach_with_override_creates_and_notifies_alert(
    client, db, fresh_company, other_tenant_headers
):
    from api.v1.facility.models import AlertState, FacilityEmployeeScheduleAlert

    reservation, task_type = _setup_reservation(db, fresh_company)
    user = _make_user(client, db, fresh_company)
    manager_user = _make_user(client, db, fresh_company)
    _make_employee_with_manager(db, fresh_company, user, manager_user)
    _set_employee_hour_caps(db, user, company=fresh_company, daily=0.1)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, allow_overtime=True),
        headers=other_tenant_headers,
    )
    assert resp.status_code == 201, resp.text

    alert = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(FacilityEmployeeScheduleAlert.employee_user_id == user.id)
        .first()
    )
    assert alert is not None
    assert alert.manager_user_id == manager_user.id
    assert alert.alert_type.value == "daily_exceeded"
    assert alert.state == AlertState.notified


def test_hour_cap_breach_without_override_returns_409_and_no_alert_persists(
    client, db, fresh_company, other_tenant_headers
):
    from api.v1.facility.models import FacilityEmployeeScheduleAlert

    reservation, task_type = _setup_reservation(db, fresh_company)
    user = _make_user(client, db, fresh_company)
    _set_employee_hour_caps(db, user, company=fresh_company, daily=0.1)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=other_tenant_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "hour_cap_exceeded"

    alert = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(FacilityEmployeeScheduleAlert.employee_user_id == user.id)
        .first()
    )
    assert alert is None


def test_alert_manager_fallback_when_no_manager_on_record(
    client, db, fresh_company, other_tenant_headers
):
    from api.v1.facility.models import FacilityEmployeeScheduleAlert

    # No Employee record at all for this user, so the hour cap check falls
    # back to the 8h/40h default — a 10-hour single occurrence breaches the
    # default daily cap without needing to touch anyone's Employee row.
    reservation, task_type = _setup_reservation(
        db, fresh_company, task_type_minutes=600
    )
    user = _make_user(client, db, fresh_company)
    # No Employee/manager record at all for this user.

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, allow_overtime=True),
        headers=other_tenant_headers,
    )
    assert resp.status_code == 201, resp.text

    alert = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(FacilityEmployeeScheduleAlert.employee_user_id == user.id)
        .first()
    )
    assert alert is not None
    assert alert.manager_user_id is None


def test_alert_response_includes_denormalized_names_and_created_at(
    client, db, fresh_company, other_tenant_headers
):
    """The list/detail responses must be self-sufficient for a manager's
    inbox — no second round trip per row to resolve who's who."""
    from api.v1.facility.models import AlertState, FacilityEmployeeScheduleAlert

    reservation, task_type = _setup_reservation(db, fresh_company)
    user = _make_user(client, db, fresh_company)
    manager_user = _make_user(client, db, fresh_company)
    employee = _make_employee_with_manager(db, fresh_company, user, manager_user)
    _set_employee_hour_caps(db, user, company=fresh_company, daily=0.1)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, allow_overtime=True),
        headers=other_tenant_headers,
    )
    assert resp.status_code == 201, resp.text

    alert = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(FacilityEmployeeScheduleAlert.employee_user_id == user.id)
        .first()
    )
    assert alert.state == AlertState.notified

    list_resp = client.get("/facility/alerts", headers=other_tenant_headers)
    assert list_resp.status_code == 200, list_resp.text
    row = next(a for a in list_resp.json() if a["id"] == str(alert.id))
    assert row["employee_name"] == f"{employee.first_name} {employee.last_name}"
    assert row["created_at"] is not None

    detail_resp = client.get(
        f"/facility/alerts/{alert.id}", headers=other_tenant_headers
    )
    assert detail_resp.status_code == 200, detail_resp.text
    body = detail_resp.json()
    assert body["employee_name"] == f"{employee.first_name} {employee.last_name}"
    assert body["manager_name"] is not None
    assert body["created_at"] is not None


def test_alert_state_transitions(client, db, seeded_company):
    from api.v1.facility.models import (
        AlertState,
        AlertType,
        FacilityEmployeeScheduleAlert,
    )

    employee_user = _make_user(client, db, seeded_company)
    manager_user, manager_headers = _make_user_with_headers(client, db, seeded_company)

    alert = FacilityEmployeeScheduleAlert(
        company_id=seeded_company.id,
        employee_user_id=employee_user.id,
        manager_user_id=manager_user.id,
        alert_type=AlertType.daily_exceeded,
        scheduled_hours=10,
        max_hours=8,
        week_start_date=date(2026, 6, 1),
        state=AlertState.new,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)

    resp = client.patch(
        f"/facility/alerts/{alert.id}",
        json={"state": "notified"},
        headers=manager_headers,
    )
    assert resp.status_code == 200, resp.text

    resp = client.patch(
        f"/facility/alerts/{alert.id}",
        json={"state": "acknowledged"},
        headers=manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "acknowledged"

    resp = client.patch(
        f"/facility/alerts/{alert.id}",
        json={"state": "resolved"},
        headers=manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "resolved"

    resp = client.patch(
        f"/facility/alerts/{alert.id}",
        json={"state": "acknowledged"},
        headers=manager_headers,
    )
    assert resp.status_code == 409, resp.text


def test_alert_permission_denied_for_unrelated_user(client, db, seeded_company):
    from api.v1.facility.models import (
        AlertState,
        AlertType,
        FacilityEmployeeScheduleAlert,
    )

    employee_user = _make_user(client, db, seeded_company)
    manager_user, _ = _make_user_with_headers(client, db, seeded_company)
    _, unrelated_headers = _make_user_with_headers(client, db, seeded_company)

    alert = FacilityEmployeeScheduleAlert(
        company_id=seeded_company.id,
        employee_user_id=employee_user.id,
        manager_user_id=manager_user.id,
        alert_type=AlertType.daily_exceeded,
        scheduled_hours=10,
        max_hours=8,
        week_start_date=date(2026, 6, 1),
        state=AlertState.new,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)

    resp = client.get(f"/facility/alerts/{alert.id}", headers=unrelated_headers)
    assert resp.status_code == 403, resp.text

    resp = client.patch(
        f"/facility/alerts/{alert.id}",
        json={"state": "notified"},
        headers=unrelated_headers,
    )
    assert resp.status_code == 403, resp.text


def test_alert_list_scoping(client, db, fresh_company, other_tenant_headers):
    # fresh_company, not seeded_company: other tests in this file also create
    # alerts directly in seeded_company, so an exact-count assertion there
    # would be order-dependent on the rest of the suite.
    from api.v1.facility.models import (
        AlertState,
        AlertType,
        FacilityEmployeeScheduleAlert,
    )

    employee_a = _make_user(client, db, fresh_company)
    manager_a, manager_a_headers = _make_user_with_headers(client, db, fresh_company)
    employee_b = _make_user(client, db, fresh_company)
    manager_b, _ = _make_user_with_headers(client, db, fresh_company)

    db.add_all(
        [
            FacilityEmployeeScheduleAlert(
                company_id=fresh_company.id,
                employee_user_id=employee_a.id,
                manager_user_id=manager_a.id,
                alert_type=AlertType.daily_exceeded,
                scheduled_hours=10,
                max_hours=8,
                week_start_date=date(2026, 6, 1),
                state=AlertState.new,
            ),
            FacilityEmployeeScheduleAlert(
                company_id=fresh_company.id,
                employee_user_id=employee_b.id,
                manager_user_id=manager_b.id,
                alert_type=AlertType.weekly_exceeded,
                scheduled_hours=50,
                max_hours=40,
                week_start_date=date(2026, 6, 1),
                state=AlertState.new,
            ),
        ]
    )
    db.commit()

    resp = client.get("/facility/alerts", headers=manager_a_headers)
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) == 1
    assert rows[0]["manager_user_id"] == str(manager_a.id)

    resp = client.get("/facility/alerts", headers=other_tenant_headers)
    assert resp.status_code == 200, resp.text
    assert len(resp.json()) == 2


def _freeze_now(monkeypatch, moment: datetime):
    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(facility_tasks, "datetime", _FrozenDatetime)


def test_send_reservation_reminders_notifies_and_is_idempotent(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    monkeypatch,
    mock_send_email_fn,
):
    frozen_now = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    _freeze_now(monkeypatch, frozen_now)
    target_checkin = (frozen_now + timedelta(hours=24)).date()

    reservation, task_type = _setup_reservation(
        db,
        seeded_company,
        checkin=target_checkin,
        checkout=target_checkin + timedelta(days=2),
    )
    partner = reservation.partner
    partner.email = "partner@example.com"
    db.commit()

    user = _make_user(client, db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            task_type.id,
            user.id,
            start_date=target_checkin.isoformat(),
            start_time=time(9, 0).isoformat(),
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    r = client.post(
        f"/facility/reservations/{reservation.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/facility/reservations/{reservation.id}/confirm",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text

    result = facility_tasks.send_reservation_reminders()
    assert result["reminders_sent"] == 1
    # Other calls in this test send OTP verification emails (user registration)
    # — filter to the reminder's own recipient rather than asserting total count.
    partner_calls = [
        c
        for c in mock_send_email_fn.call_args_list
        if c.args[0] == "partner@example.com"
    ]
    assert len(partner_calls) == 1
    assert (
        partner_calls[0].args[1]
        == f"Upcoming reservation: {reservation.reservation_no}"
    )

    db.refresh(reservation)
    assert reservation.reminder_sent_at is not None

    # Idempotent: a second run finds nothing left to send.
    mock_send_email_fn.reset_mock()
    result2 = facility_tasks.send_reservation_reminders()
    assert result2["reminders_sent"] == 0
    mock_send_email_fn.assert_not_called()
