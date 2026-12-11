"""Archived Personnel Monitor — Sprint 10 (ERP-533)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import api.v1.facility.tasks as facility_tasks
from core.security import generate_otp

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_task_type,
)

# Comfortably in the future relative to any real clock this suite runs on.
_FUTURE = datetime(2030, 5, 6, 9, tzinfo=UTC)


def _make_user(client, db, company):
    from api.v1.users.models import User

    email = f"stale_{uuid.uuid4().hex[:8]}@test.com"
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


def _deactivate(db, user):
    user.active = False
    db.commit()


def _setup(db, company, *, checkin=_FUTURE.date()):
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db,
        company,
        partner,
        checkin_date=checkin,
        checkout_date=checkin + timedelta(days=2),
    )
    _make_reservation_line(db, company, reservation, room)
    task_type = _make_task_type(db, company)
    return reservation, room, task_type


def _create_task(client, headers, reservation, room, task_type, start):
    resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": str(task_type.id),
            "room_id": str(room.id),
            "scheduled_start": start.isoformat(),
            "scheduled_end": (start + timedelta(hours=1)).isoformat(),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _event_owner_id(db, calendar_event_id):
    """The record's "creator" as ERP-533 resolves it — no created_by column
    exists, so the coordinator who owns the spawned calendar event stands in."""
    from api.v1.calendar.models import CalendarEvent

    return (
        db.query(CalendarEvent.owner_id)
        .filter(CalendarEvent.id == uuid.UUID(str(calendar_event_id)))
        .scalar()
    )


def _run_and_capture(monkeypatch):
    calls = []
    monkeypatch.setattr(
        facility_tasks,
        "publish_to_user",
        lambda user_id, event, payload: calls.append((user_id, event, payload)),
    )
    result = facility_tasks.check_inactive_assignees()
    return result, calls


def _calls_for(calls, recipient_id):
    return [c for c in calls if c[0] == recipient_id]


def test_one_consolidated_notification_per_creator(
    client, db, seeded_company, facility_coordinator_headers, monkeypatch
):
    reservation, room, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    task_ids = []
    for hour in (9, 13):
        task = _create_task(
            client,
            facility_coordinator_headers,
            reservation,
            room,
            task_type,
            _FUTURE.replace(hour=hour),
        )
        resp = client.post(
            f"/facility/tasks/{task['id']}/assign",
            json={"user_id": str(user.id)},
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 200, resp.text
        task_ids.append(task["id"])
    creator_id = _event_owner_id(db, task["calendar_event_id"])
    assert creator_id is not None

    _deactivate(db, user)

    result, calls = _run_and_capture(monkeypatch)
    assert result["findings"] >= 2

    mine = _calls_for(calls, creator_id)
    # Two stale assignments, ONE notification (the ERP-533 anti-spam AC).
    assert len(mine) == 1
    _, event_name, payload = mine[0]
    assert event_name == "facility_inactive_assignees"
    assert payload["count"] == 2
    assert {f["record_id"] for f in payload["findings"]} == set(task_ids)
    assert {f["kind"] for f in payload["findings"]} == {"task"}
    assert {f["user_id"] for f in payload["findings"]} == {str(user.id)}


def test_past_dated_assignment_is_not_reported(
    client, db, seeded_company, facility_coordinator_headers, monkeypatch
):
    past = date(2020, 3, 2)
    reservation, room, task_type = _setup(db, seeded_company, checkin=past)
    user = _make_user(client, db, seeded_company)

    task = _create_task(
        client,
        facility_coordinator_headers,
        reservation,
        room,
        task_type,
        datetime(2020, 3, 2, 9, tzinfo=UTC),
    )
    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    creator_id = _event_owner_id(db, task["calendar_event_id"])

    _deactivate(db, user)

    _, calls = _run_and_capture(monkeypatch)
    stale_ids = {
        finding["record_id"]
        for _, _, payload in _calls_for(calls, creator_id)
        for finding in payload["findings"]
    }
    assert task["id"] not in stale_ids


def test_schedule_detail_and_child_task_surfaces_are_scanned(
    client, db, seeded_company, facility_coordinator_headers, monkeypatch
):
    reservation, _room, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(task_type.id),
            "start_date": reservation.checkin_date.isoformat(),
            "start_time": "09:00:00",
            "personnel_links": [{"user_id": str(user.id), "is_primary": True}],
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    schedule_detail = resp.json()
    creator_id = _event_owner_id(db, schedule_detail["calendar_event_id"])

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "task_type_id": str(task_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": reservation.checkin_date.isoformat(),
            "start_time": "09:00:00",
            # `user` is now a real attendee on the parent occurrence's event
            # at this same time (personnel_links are attached at generation
            # time) — allow_overtime acknowledges the deliberate overlap.
            "allow_overtime": True,
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    child_task = resp.json()

    _deactivate(db, user)

    _, calls = _run_and_capture(monkeypatch)
    mine = _calls_for(calls, creator_id)
    assert len(mine) == 1, "still one consolidated notification across surfaces"
    findings = mine[0][2]["findings"]
    by_kind = {finding["kind"]: finding for finding in findings}
    assert by_kind["schedule_detail"]["record_id"] == schedule_detail["id"]
    assert by_kind["child_task"]["record_id"] == child_task["id"]
    assert mine[0][2]["count"] == len(findings)


def test_active_assignee_is_never_reported(
    client, db, seeded_company, facility_coordinator_headers, monkeypatch
):
    reservation, room, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    task = _create_task(
        client,
        facility_coordinator_headers,
        reservation,
        room,
        task_type,
        _FUTURE.replace(hour=15),
    )
    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    creator_id = _event_owner_id(db, task["calendar_event_id"])

    _, calls = _run_and_capture(monkeypatch)
    stale_ids = {
        finding["record_id"]
        for _, _, payload in _calls_for(calls, creator_id)
        for finding in payload["findings"]
    }
    assert task["id"] not in stale_ids
