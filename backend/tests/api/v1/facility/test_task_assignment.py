"""Task attendee assignment, open-tasks queue & personnel schedule — Sprint 8
(ERP-534), plus ERP-526's bundled dry-run availability check."""

import uuid
from datetime import date, datetime, timedelta

from .conftest import (
    _login,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_role_user,
    _make_room,
    _make_task_type,
    _set_employee_hour_caps,
    _task_type_name,
)
from .test_schedule_details import _make_user

TASK_DAY = date(2026, 7, 6)  # a Monday, outside the ranges other modules use


def _iso(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute).isoformat() + "Z"


def _setup_task(client, db, company, headers, *, day=TASK_DAY, hour=9):
    """A standalone FacilityTask created through the API, so it gets a real
    calendar event (owned by whoever `headers` belongs to)."""
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db, company, partner, checkin_date=day, checkout_date=day
    )
    _make_reservation_line(db, company, reservation, room)
    task_type = _make_task_type(db, company)

    resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": str(task_type.id),
            "room_id": str(room.id),
            "scheduled_start": _iso(day, hour),
            "scheduled_end": _iso(day, hour, 30),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json(), reservation, room, task_type


def _approve_leave(db, company, user, *, start, end):
    from api.v1.hr.models import Employee, EmployeeLeave, EmploymentType, LeaveStatus

    employee = Employee(
        company_id=company.id,
        first_name="Leave",
        last_name="Taker",
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(employee)
    db.flush()
    db.add(
        EmployeeLeave(
            company_id=company.id,
            employee_id=employee.id,
            start_date=start,
            end_date=end,
            status=LeaveStatus.approved,
        )
    )
    db.commit()


def _attendees(db, event_id):
    from api.v1.calendar.models import CalendarAttendee

    return (
        db.query(CalendarAttendee).filter(CalendarAttendee.event_id == event_id).all()
    )


# ── assign / unassign ───────────────────────────────────────────────────────


def test_assign_then_unassign_task_personnel(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["attendee_user_ids"] == [str(user.id)]

    # A real CalendarAttendee row, not a facility-owned column.
    db.expire_all()
    rows = _attendees(db, task["calendar_event_id"])
    assert {str(r.user_id) for r in rows if not r.is_organizer} == {str(user.id)}

    # The task read endpoint reflects it too.
    get_resp = client.get(
        f"/facility/tasks/{task['id']}", headers=facility_coordinator_headers
    )
    assert get_resp.json()["attendee_user_ids"] == [str(user.id)]

    unassign_resp = client.delete(
        f"/facility/tasks/{task['id']}/assign/{user.id}",
        headers=facility_coordinator_headers,
    )
    assert unassign_resp.status_code == 200, unassign_resp.text
    assert unassign_resp.json()["attendee_user_ids"] == []

    db.expire_all()
    rows = _attendees(db, task["calendar_event_id"])
    # The organizer row Calendar auto-creates survives an unassign.
    assert [r.is_organizer for r in rows] == [True]


def test_assign_is_idempotent(client, db, seeded_company, facility_coordinator_headers):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)
    payload = {"user_id": str(user.id)}

    first = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json=payload,
        headers=facility_coordinator_headers,
    )
    second = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json=payload,
        headers=facility_coordinator_headers,
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["attendee_user_ids"] == [str(user.id)]

    db.expire_all()
    rows = [r for r in _attendees(db, task["calendar_event_id"]) if not r.is_organizer]
    assert len(rows) == 1


def test_unassign_user_who_is_not_assigned_404(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)

    resp = client.delete(
        f"/facility/tasks/{task['id']}/assign/{user.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_assign_rejects_approved_leave_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)
    _approve_leave(
        db, seeded_company, user, start=TASK_DAY - timedelta(days=2), end=TASK_DAY
    )

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "leave_conflict"


def test_assign_rejects_calendar_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)

    conflicting = CalendarEvent(
        company_id=seeded_company.id,
        title="Existing meeting",
        start_at=datetime.fromisoformat(_iso(TASK_DAY, 9, 15).replace("Z", "+00:00")),
        end_at=datetime.fromisoformat(_iso(TASK_DAY, 9, 45).replace("Z", "+00:00")),
        owner_id=user.id,
    )
    db.add(conflicting)
    db.flush()
    db.add(
        CalendarAttendee(
            company_id=seeded_company.id, event_id=conflicting.id, user_id=user.id
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "calendar_conflict"


def test_assign_force_overrides_conflict_and_posts_chatter_note(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.chatter.models import Message

    task, reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)
    _approve_leave(
        db, seeded_company, user, start=TASK_DAY - timedelta(days=2), end=TASK_DAY
    )

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign?force=true",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["attendee_user_ids"] == [str(user.id)]

    notes = (
        db.query(Message)
        .filter(
            Message.res_model == "facility.reservation",
            Message.res_id == reservation.id,
        )
        .all()
    )
    assert any("Availability conflict overridden" in (n.body or "") for n in notes)


def test_assign_cross_company_task_404(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    from api.v1.facility.models import FacilityTask

    partner = _make_partner(db, fresh_company)
    room = _make_room(db, fresh_company)
    reservation = _make_reservation(db, fresh_company, partner)
    task_type = _make_task_type(db, fresh_company)
    other_task = FacilityTask(
        company_id=fresh_company.id,
        reservation_id=reservation.id,
        task_type_id=task_type.id,
        room_id=room.id,
        scheduled_start=datetime.fromisoformat(
            _iso(TASK_DAY, 9).replace("Z", "+00:00")
        ),
        scheduled_end=datetime.fromisoformat(
            _iso(TASK_DAY, 9, 30).replace("Z", "+00:00")
        ),
    )
    db.add(other_task)
    db.commit()
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{other_task.id}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_assign_works_when_caller_does_not_own_the_task_event(
    client, db, seeded_company, facility_coordinator_headers
):
    """Facility task events are owned by whoever created the task, but any
    coordinator holding facility.update may staff any task — Calendar's
    "own events only" rule must not decide who can staff shared facility
    work (see update_event's enforce_ownership)."""
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    other_coordinator = _login(
        client,
        _make_role_user(
            client, db, seeded_company, groups=[("facility", "Facility Coordinator")]
        ),
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=other_coordinator,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["attendee_user_ids"] == [str(user.id)]

    unassign_resp = client.delete(
        f"/facility/tasks/{task['id']}/assign/{user.id}",
        headers=other_coordinator,
    )
    assert unassign_resp.status_code == 200, unassign_resp.text


def test_assign_requires_facility_update_permission(
    client, db, seeded_company, facility_coordinator_headers, facility_user_headers
):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_user_headers,
    )
    assert resp.status_code == 403, resp.text


# ── open-tasks queue ────────────────────────────────────────────────────────


def _open_tasks(client, headers, *, date_from, date_to, task_type_id=None):
    params = {"date_from": date_from.isoformat(), "date_to": date_to.isoformat()}
    if task_type_id is not None:
        params["task_type_id"] = str(task_type_id)
    resp = client.get("/facility/tasks/open", params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_open_tasks_lists_understaffed_task_and_drops_it_once_staffed(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _room, task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)

    items = _open_tasks(
        client,
        facility_coordinator_headers,
        date_from=TASK_DAY,
        date_to=TASK_DAY,
        task_type_id=task_type.id,
    )
    assert len(items) == 1
    assert items[0]["id"] == task["id"]
    assert items[0]["kind"] == "task"
    assert items[0]["assigned_count"] == 0
    assert items[0]["expected_count"] == 1
    assert items[0]["room_name"] is not None

    client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert (
        _open_tasks(
            client,
            facility_coordinator_headers,
            date_from=TASK_DAY,
            date_to=TASK_DAY,
            task_type_id=task_type.id,
        )
        == []
    )


def test_open_tasks_filters_by_date_range(
    client, db, seeded_company, facility_coordinator_headers
):
    _task, _reservation, _room, task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )

    assert (
        _open_tasks(
            client,
            facility_coordinator_headers,
            date_from=TASK_DAY + timedelta(days=1),
            date_to=TASK_DAY + timedelta(days=3),
            task_type_id=task_type.id,
        )
        == []
    )
    assert (
        len(
            _open_tasks(
                client,
                facility_coordinator_headers,
                date_from=TASK_DAY - timedelta(days=1),
                date_to=TASK_DAY + timedelta(days=1),
                task_type_id=task_type.id,
            )
        )
        == 1
    )


def test_open_tasks_includes_schedule_detail_generated_occurrences(
    client, db, seeded_company, facility_coordinator_headers
):
    """The prerequisite fix in action: recurring, pattern-driven occurrences
    are FacilityTask rows, so the queue sees the day-to-day work — not just
    tasks created one at a time through POST /facility/tasks."""
    from api.v1.facility.models import FacilityTask

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 7, 13),
        checkout_date=date(2026, 7, 15),
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    task_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(task_type.id),
            "start_date": "2026-07-13",
            "start_time": "09:00:00",
            "schedule_pattern": "every_day",
            "personnel_links": [{"user_id": str(user.id), "is_primary": True}],
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    schedule_detail_id = resp.json()["id"]

    tasks = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == schedule_detail_id)
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    assert len(tasks) == 3  # 2026-07-13 .. 2026-07-15 inclusive
    assert [t.scheduled_start.date() for t in tasks] == [
        date(2026, 7, 13),
        date(2026, 7, 14),
        date(2026, 7, 15),
    ]
    assert all(t.calendar_event_id is not None for t in tasks)
    assert all(t.room_id == room.id for t in tasks)

    # The plan's one person is attached as a real attendee on every
    # occurrence at generation time, so all three start fully staffed —
    # none of them sit in the queue.
    assert (
        _open_tasks(
            client,
            facility_coordinator_headers,
            date_from=date(2026, 7, 13),
            date_to=date(2026, 7, 15),
            task_type_id=task_type.id,
        )
        == []
    )

    # Unassigning from one occurrence returns only that occurrence to the
    # queue — the recurring siblings, still staffed, are unaffected.
    client.delete(
        f"/facility/tasks/{tasks[0].id}/assign/{user.id}",
        headers=facility_coordinator_headers,
    )
    items = _open_tasks(
        client,
        facility_coordinator_headers,
        date_from=date(2026, 7, 13),
        date_to=date(2026, 7, 15),
        task_type_id=task_type.id,
    )
    assert [item["id"] for item in items] == [str(tasks[0].id)]
    assert items[0]["assigned_count"] == 0

    # Re-assigning closes it again.
    client.post(
        f"/facility/tasks/{tasks[0].id}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert (
        _open_tasks(
            client,
            facility_coordinator_headers,
            date_from=date(2026, 7, 13),
            date_to=date(2026, 7, 15),
            task_type_id=task_type.id,
        )
        == []
    )


def test_open_tasks_expected_count_follows_schedule_detail_personnel(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import FacilityTask

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 7, 20),
        checkout_date=date(2026, 7, 20),
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    task_type = _make_task_type(db, seeded_company)
    first = _make_user(client, db, seeded_company)
    second = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(task_type.id),
            "start_date": "2026-07-20",
            "start_time": "09:00:00",
            "personnel_links": [
                {"user_id": str(first.id), "is_primary": True},
                {"user_id": str(second.id), "is_primary": False},
            ],
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    task = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == resp.json()["id"])
        .one()
    )

    # The plan's personnel are attached as real attendees at generation
    # time (both are already availability/competency-checked by
    # create_schedule_detail before this runs), so a freshly generated
    # occurrence starts fully staffed — expected_count tracks the plan
    # size, assigned_count tracks the occurrence's actual CalendarAttendee
    # rows, and here they already agree.
    assert (
        _open_tasks(
            client,
            facility_coordinator_headers,
            date_from=date(2026, 7, 20),
            date_to=date(2026, 7, 20),
            task_type_id=task_type.id,
        )
        == []
    )

    # Unassigning one drops the occurrence back into the queue, understaffed.
    unassign_resp = client.delete(
        f"/facility/tasks/{task.id}/assign/{second.id}",
        headers=facility_coordinator_headers,
    )
    assert unassign_resp.status_code == 200, unassign_resp.text

    items = _open_tasks(
        client,
        facility_coordinator_headers,
        date_from=date(2026, 7, 20),
        date_to=date(2026, 7, 20),
        task_type_id=task_type.id,
    )
    assert len(items) == 1
    assert items[0]["expected_count"] == 2
    assert items[0]["assigned_count"] == 1
    assert items[0]["assigned_user_ids"] == [str(first.id)]

    # Re-assigning closes it again.
    client.post(
        f"/facility/tasks/{task.id}/assign",
        json={"user_id": str(second.id)},
        headers=facility_coordinator_headers,
    )
    assert (
        _open_tasks(
            client,
            facility_coordinator_headers,
            date_from=date(2026, 7, 20),
            date_to=date(2026, 7, 20),
            task_type_id=task_type.id,
        )
        == []
    )


def test_open_tasks_includes_child_task_occurrences(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 7, 27),
        checkout_date=date(2026, 7, 27),
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    parent_type = _make_task_type(db, seeded_company)
    child_type = _make_task_type(db, seeded_company)
    first = _make_user(client, db, seeded_company)
    second = _make_user(client, db, seeded_company)

    # Two template personnel on the schedule detail, one actually linked to the
    # child task — so the child task is genuinely understaffed. A child task's
    # assigned_count is its FacilityChildTaskPersonnelLink rows (never
    # CalendarAttendee), against the parent schedule detail's expected headcount.
    schedule_detail = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(parent_type.id),
            "start_date": "2026-07-27",
            "start_time": "09:00:00",
            "personnel_links": [
                {"user_id": str(first.id), "is_primary": True},
                {"user_id": str(second.id), "is_primary": False},
            ],
        },
        headers=facility_coordinator_headers,
    ).json()

    child_resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(first.id)],
            "start_date": "2026-07-27",
            "start_time": "09:00:00",
            # `first` is now a real attendee on the parent occurrence's
            # event at this same time (personnel_links are attached at
            # generation time) — allow_overtime acknowledges the
            # deliberate overlap, same as any other double-booked
            # assignment.
            "allow_overtime": True,
        },
        headers=facility_coordinator_headers,
    )
    assert child_resp.status_code == 201, child_resp.text

    items = _open_tasks(
        client,
        facility_coordinator_headers,
        date_from=date(2026, 7, 27),
        date_to=date(2026, 7, 27),
        task_type_id=child_type.id,
    )
    assert len(items) == 1
    assert items[0]["kind"] == "child_task"
    assert items[0]["id"] == child_resp.json()["id"]
    assert items[0]["reservation_id"] == str(reservation.id)
    assert items[0]["room_id"] is None
    assert items[0]["expected_count"] == 2
    assert items[0]["assigned_count"] == 1
    assert items[0]["assigned_user_ids"] == [str(first.id)]


# ── single-occurrence reschedule ────────────────────────────────────────────


def test_reschedule_task_updates_event_and_task_row(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.calendar.models import CalendarEvent

    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    new_day = TASK_DAY + timedelta(days=2)

    resp = client.patch(
        f"/facility/tasks/{task['id']}/reschedule",
        json={
            "new_start_at": _iso(new_day, 14),
            "new_end_at": _iso(new_day, 14, 30),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text

    from api.v1.facility.models import FacilityTask

    db.expire_all()
    row = db.query(FacilityTask).filter(FacilityTask.id == task["id"]).one()
    assert row.scheduled_start.date() == new_day
    assert row.scheduled_start.hour == 14
    assert row.scheduled_end.hour == 14

    event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == task["calendar_event_id"])
        .one()
    )
    assert event.start_at.date() == new_day
    assert event.start_at.hour == 14


def test_reschedule_task_rejects_inverted_window(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )

    resp = client.patch(
        f"/facility/tasks/{task['id']}/reschedule",
        json={
            "new_start_at": _iso(TASK_DAY, 14),
            "new_end_at": _iso(TASK_DAY, 13),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


# ── personnel schedule ──────────────────────────────────────────────────────


def test_personnel_schedule_range_filtering(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, room, task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    user = _make_user(client, db, seeded_company)
    client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )

    in_range = client.get(
        f"/facility/personnel/{user.id}/schedule",
        params={"date_from": TASK_DAY.isoformat(), "date_to": TASK_DAY.isoformat()},
        headers=facility_coordinator_headers,
    )
    assert in_range.status_code == 200, in_range.text
    assert len(in_range.json()) == 1
    item = in_range.json()[0]
    assert item["id"] == task["id"]
    assert item["task_type_name"] == _task_type_name(db, task_type)
    assert item["room_name"] == room.name
    assert item["calendar_event_id"] == task["calendar_event_id"]

    out_of_range = client.get(
        f"/facility/personnel/{user.id}/schedule",
        params={
            "date_from": (TASK_DAY + timedelta(days=1)).isoformat(),
            "date_to": (TASK_DAY + timedelta(days=5)).isoformat(),
        },
        headers=facility_coordinator_headers,
    )
    assert out_of_range.json() == []


def test_personnel_schedule_only_shows_that_users_tasks(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _room, _task_type = _setup_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    assigned = _make_user(client, db, seeded_company)
    bystander = _make_user(client, db, seeded_company)
    client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(assigned.id)},
        headers=facility_coordinator_headers,
    )

    resp = client.get(
        f"/facility/personnel/{bystander.id}/schedule",
        params={"date_from": TASK_DAY.isoformat(), "date_to": TASK_DAY.isoformat()},
        headers=facility_coordinator_headers,
    )
    assert resp.json() == []


def test_personnel_schedule_includes_child_task_assignments(
    client, db, seeded_company, facility_coordinator_headers
):
    """A child task's assignment is a FacilityChildTaskPersonnelLink row, not a
    CalendarAttendee one — reading only attendees (as this endpoint originally
    did) showed an empty schedule for anyone whose work is child tasks."""
    day = date(2026, 8, 24)  # a Monday, clear of the other facility tests' days
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, checkin_date=day, checkout_date=day
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    parent_type = _make_task_type(db, seeded_company)
    child_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    schedule_detail = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(parent_type.id),
            "start_date": day.isoformat(),
            "start_time": "11:00:00",
            "personnel_links": [{"user_id": str(user.id), "is_primary": True}],
        },
        headers=facility_coordinator_headers,
    )
    assert schedule_detail.status_code == 201, schedule_detail.text
    child_task = client.post(
        f"/facility/schedule-details/{schedule_detail.json()['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": day.isoformat(),
            "start_time": "11:00:00",
            # `user` is now a real attendee on the parent occurrence's event
            # at this same time (personnel_links are attached at generation
            # time) — allow_overtime acknowledges the deliberate overlap.
            "allow_overtime": True,
        },
        headers=facility_coordinator_headers,
    )
    assert child_task.status_code == 201, child_task.text

    resp = client.get(
        f"/facility/personnel/{user.id}/schedule",
        params={"date_from": day.isoformat(), "date_to": day.isoformat()},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()
    # Two items, not one: the parent occurrence now also lists `user` as
    # assigned (personnel_links are attached as real attendees at generation
    # time), so it genuinely belongs on their schedule alongside the child
    # task — which is the thing this test actually verifies.
    assert [item["kind"] for item in items] == ["task", "child_task"]
    child_item = items[1]
    assert child_item["id"] == child_task.json()["id"]
    assert child_item["task_type_name"] == _task_type_name(db, child_type)
    assert child_item["reservation_id"] == str(reservation.id)
    assert child_item["reservation_no"] == reservation.reservation_no
    # No room: a child task hangs off a schedule detail, which has no room.
    assert child_item["room_name"] is None


# ── dry-run availability check (ERP-526's pre-submit probe) ─────────────────


def test_check_availability_dry_run_returns_204_when_clear(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [str(user.id)],
            "start_at": _iso(TASK_DAY + timedelta(days=30), 9),
            "end_at": _iso(TASK_DAY + timedelta(days=30), 10),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 204, resp.text


def test_check_availability_dry_run_returns_409_on_leave(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)
    leave_day = TASK_DAY + timedelta(days=40)
    _approve_leave(db, seeded_company, user, start=leave_day, end=leave_day)

    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [str(user.id)],
            "start_at": _iso(leave_day, 9),
            "end_at": _iso(leave_day, 10),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "leave_conflict"


def test_check_availability_dry_run_hour_cap_breach_persists_no_alert(
    client, db, fresh_company, other_tenant_headers
):
    """The hour-cap check flushes a FacilityEmployeeScheduleAlert row and
    relies on the caller to commit or roll back — a dry run must never leave
    that phantom alert behind."""
    from api.v1.facility.models import FacilityEmployeeScheduleAlert

    user = _make_user(client, db, fresh_company)
    _set_employee_hour_caps(db, user, company=fresh_company, daily=0.1)

    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [str(user.id)],
            "start_at": _iso(TASK_DAY + timedelta(days=50), 9),
            "end_at": _iso(TASK_DAY + timedelta(days=50), 10),
        },
        headers=other_tenant_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "hour_cap_exceeded"

    db.expire_all()
    alerts = (
        db.query(FacilityEmployeeScheduleAlert)
        .filter(FacilityEmployeeScheduleAlert.employee_user_id == user.id)
        .all()
    )
    assert alerts == []


def test_check_availability_dry_run_requires_at_least_one_user(
    client, facility_coordinator_headers
):
    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [],
            "start_at": _iso(TASK_DAY, 9),
            "end_at": _iso(TASK_DAY, 10),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_open_tasks_route_is_not_parsed_as_a_task_id(
    client, facility_coordinator_headers
):
    """Guards the route-ordering trap: /tasks/open must win over
    /tasks/{task_id}."""
    resp = client.get(
        "/facility/tasks/open",
        params={"date_from": TASK_DAY.isoformat(), "date_to": TASK_DAY.isoformat()},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), list)

    # Sanity: a genuine UUID still resolves to the detail route.
    missing = client.get(
        f"/facility/tasks/{uuid.uuid4()}", headers=facility_coordinator_headers
    )
    assert missing.status_code == 404, missing.text
