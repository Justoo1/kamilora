"""Today's facility tasks & mark-complete — Sprint 8 (ERP-527).

Two facts drive most of what is asserted here:

* "assigned" means two different things by occurrence shape — a CalendarAttendee
  row on a FacilityTask's event, a FacilityChildTaskPersonnelLink row on a
  child task — so the dashboard has to union two reads, and the completion
  gate has to check two different tables.
* the person this dashboard is built for holds `Facility User`, i.e. only
  facility.read, so completion cannot be gated on facility.update alone.
"""

import uuid
from datetime import date, timedelta

from .conftest import (
    _login,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_role_user,
    _make_room,
    _make_task_type,
    _task_type_name,
)
from .test_schedule_details import _make_user
from .test_task_assignment import _setup_task

TODAY = date(2026, 9, 14)  # a Monday, clear of the other facility tests' days
TOMORROW = TODAY + timedelta(days=1)


def _make_technician(client, db, company):
    """A read-only `Facility User` plus their login — the technician persona
    this whole ticket exists for."""
    from api.v1.users.models import User

    creds = _make_role_user(client, db, company, groups=[("facility", "Facility User")])
    user = db.query(User).filter(User.email == creds["email"]).first()
    return user, _login(client, creds)


def _assign(client, headers, task_id, user_id):
    resp = client.post(
        f"/facility/tasks/{task_id}/assign",
        json={"user_id": str(user_id)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _task_assigned_to(client, db, company, coord_headers, user, *, day, hour=9):
    task, reservation, room, task_type = _setup_task(
        client, db, company, coord_headers, day=day, hour=hour
    )
    _assign(client, coord_headers, task["id"], user.id)
    return task, reservation, room, task_type


def _child_task_assigned_to(
    client, db, company, coord_headers, user, *, day, start_time="10:00:00"
):
    """A child task linked to `user` through FacilityChildTaskPersonnelLink
    (create_child_task writes the link directly), scheduled on `day` at the
    parent schedule detail's start time."""
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db, company, partner, checkin_date=day, checkout_date=day
    )
    _make_reservation_line(db, company, reservation, room)
    parent_type = _make_task_type(db, company)
    child_type = _make_task_type(db, company)

    schedule_detail = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(parent_type.id),
            "start_date": day.isoformat(),
            "start_time": start_time,
            "personnel_links": [{"user_id": str(user.id), "is_primary": True}],
        },
        headers=coord_headers,
    )
    assert schedule_detail.status_code == 201, schedule_detail.text

    child_task = client.post(
        f"/facility/schedule-details/{schedule_detail.json()['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": day.isoformat(),
            "start_time": start_time,
            # `user` is now a real attendee on the parent occurrence's event
            # at this same time (personnel_links are attached at generation
            # time) — allow_overtime acknowledges the deliberate overlap.
            "allow_overtime": True,
        },
        headers=coord_headers,
    )
    assert child_task.status_code == 201, child_task.text
    return child_task.json(), reservation, child_type


def _my_today(client, headers, *, today):
    resp = client.get(
        "/facility/tasks/my-today",
        params={"today": today.isoformat()},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _reservation_notes(db, reservation_id):
    from api.v1.chatter.models import Message

    db.expire_all()
    return (
        db.query(Message)
        .filter(
            Message.res_model == "facility.reservation",
            Message.res_id == reservation_id,
        )
        .all()
    )


# ── today's list ────────────────────────────────────────────────────────────


def test_my_today_returns_both_occurrence_kinds_sorted_by_start(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, tech_headers = _make_technician(client, db, seeded_company)
    task, task_reservation, room, task_type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    child_task, child_reservation, child_type = _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    from api.v1.facility.models import FacilityTask

    parent_task = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == child_task["schedule_detail_id"])
        .one()
    )

    items = _my_today(client, tech_headers, today=TODAY)

    # Three items, not two: the child task's own parent occurrence now also
    # lists tech as assigned (personnel_links are attached as real attendees
    # at generation time), so it's genuinely part of tech's today alongside
    # the standalone task and the child task itself.
    assert [item["kind"] for item in items] == ["task", "task", "child_task"]
    assert [item["id"] for item in items] == [
        task["id"],
        str(parent_task.id),
        child_task["id"],
    ]

    task_item, _parent_task_item, child_item = items
    assert task_item["task_type_name"] == _task_type_name(db, task_type)
    assert task_item["room_name"] == room.name
    assert task_item["reservation_no"] == task_reservation.reservation_no
    assert task_item["is_completed"] is False
    assert task_item["completed_at"] is None

    assert child_item["task_type_name"] == _task_type_name(db, child_type)
    # A child task hangs off a schedule detail, which has no room column.
    assert child_item["room_name"] is None
    assert child_item["reservation_no"] == child_reservation.reservation_no


def test_my_today_excludes_occurrences_outside_the_requested_day(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, tech_headers = _make_technician(client, db, seeded_company)
    today_task, _res, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    tomorrow_task, _res2, _room2, _type2 = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TOMORROW
    )

    assert [item["id"] for item in _my_today(client, tech_headers, today=TODAY)] == [
        today_task["id"]
    ]
    assert [item["id"] for item in _my_today(client, tech_headers, today=TOMORROW)] == [
        tomorrow_task["id"]
    ]


def test_my_today_only_shows_the_callers_own_assignments(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, _tech_headers = _make_technician(client, db, seeded_company)
    _bystander, bystander_headers = _make_technician(client, db, seeded_company)
    _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    assert _my_today(client, bystander_headers, today=TODAY) == []


def test_my_today_route_is_not_parsed_as_a_task_id(
    client, db, seeded_company, facility_coordinator_headers
):
    """Guards the route-ordering trap: /tasks/my-today must win over
    /tasks/{task_id}, which would otherwise 422 on UUID parsing."""
    _tech, tech_headers = _make_technician(client, db, seeded_company)

    resp = client.get("/facility/tasks/my-today", headers=tech_headers)
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), list)

    # Sanity: a genuine UUID still resolves to the detail route.
    missing = client.get(
        f"/facility/tasks/{uuid.uuid4()}", headers=facility_coordinator_headers
    )
    assert missing.status_code == 404, missing.text


# ── mark complete ───────────────────────────────────────────────────────────


def test_complete_task_sets_columns_and_posts_chatter_note(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import FacilityTask

    tech, tech_headers = _make_technician(client, db, seeded_company)
    task, reservation, _room, task_type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    resp = client.patch(f"/facility/tasks/{task['id']}/complete", headers=tech_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_completed"] is True
    assert resp.json()["completed_at"] is not None

    db.expire_all()
    row = db.query(FacilityTask).filter(FacilityTask.id == task["id"]).one()
    assert row.is_completed is True
    assert row.completed_by_id == tech.id
    assert row.completed_at is not None

    notes = _reservation_notes(db, reservation.id)
    assert any(
        f"{_task_type_name(db, task_type)} marked complete." in (n.body or "")
        for n in notes
    ), [n.body for n in notes]

    # It stays on the dashboard, now flagged done.
    items = _my_today(client, tech_headers, today=TODAY)
    assert [item["is_completed"] for item in items] == [True]
    assert items[0]["completed_at"] is not None


def test_complete_task_twice_returns_409(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, tech_headers = _make_technician(client, db, seeded_company)
    task, _reservation, _room, _task_type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    first = client.patch(f"/facility/tasks/{task['id']}/complete", headers=tech_headers)
    assert first.status_code == 200, first.text
    second = client.patch(
        f"/facility/tasks/{task['id']}/complete", headers=tech_headers
    )
    assert second.status_code == 409, second.text


def test_complete_child_task_sets_columns_and_posts_chatter_note(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import FacilityChildTask

    tech, tech_headers = _make_technician(client, db, seeded_company)
    child_task, reservation, child_type = _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    resp = client.patch(
        f"/facility/child-tasks/{child_task['id']}/complete", headers=tech_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_completed"] is True
    assert resp.json()["completed_at"] is not None

    db.expire_all()
    row = (
        db.query(FacilityChildTask)
        .filter(FacilityChildTask.id == child_task["id"])
        .one()
    )
    assert row.is_completed is True
    assert row.completed_by_id == tech.id

    # The note lands on the parent reservation, reached through the child
    # task's schedule detail — child tasks carry no reservation_id.
    notes = _reservation_notes(db, reservation.id)
    assert any(
        f"{_task_type_name(db, child_type)} marked complete." in (n.body or "")
        for n in notes
    ), [n.body for n in notes]


def test_complete_child_task_twice_returns_409(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, tech_headers = _make_technician(client, db, seeded_company)
    child_task, _reservation, _child_type = _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    first = client.patch(
        f"/facility/child-tasks/{child_task['id']}/complete", headers=tech_headers
    )
    assert first.status_code == 200, first.text
    second = client.patch(
        f"/facility/child-tasks/{child_task['id']}/complete", headers=tech_headers
    )
    assert second.status_code == 409, second.text


# ── completion gate ─────────────────────────────────────────────────────────


def test_read_only_technician_completes_own_task_but_not_someone_elses(
    client, db, seeded_company, facility_coordinator_headers
):
    """The whole point of require_own_task_assignment_or_facility_update: a
    `Facility User` holds only facility.read, so a flat require_facility_update
    would 403 the person actually doing the work."""
    mine, my_headers = _make_technician(client, db, seeded_company)
    theirs, _their_headers = _make_technician(client, db, seeded_company)

    my_task, _res, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, mine, day=TODAY
    )
    their_task, _res2, _room2, _type2 = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, theirs, day=TODAY
    )

    ok = client.patch(f"/facility/tasks/{my_task['id']}/complete", headers=my_headers)
    assert ok.status_code == 200, ok.text

    forbidden = client.patch(
        f"/facility/tasks/{their_task['id']}/complete", headers=my_headers
    )
    assert forbidden.status_code == 403, forbidden.text


def test_read_only_technician_completes_own_child_task_but_not_someone_elses(
    client, db, seeded_company, facility_coordinator_headers
):
    mine, my_headers = _make_technician(client, db, seeded_company)
    theirs, _their_headers = _make_technician(client, db, seeded_company)

    my_child, _res, _type = _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, mine, day=TODAY
    )
    their_child, _res2, _type2 = _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, theirs, day=TODAY
    )

    ok = client.patch(
        f"/facility/child-tasks/{my_child['id']}/complete", headers=my_headers
    )
    assert ok.status_code == 200, ok.text

    forbidden = client.patch(
        f"/facility/child-tasks/{their_child['id']}/complete", headers=my_headers
    )
    assert forbidden.status_code == 403, forbidden.text


def test_coordinator_with_facility_update_completes_a_task_they_are_not_on(
    client, db, seeded_company, facility_coordinator_headers
):
    tech = _make_user(client, db, seeded_company)
    task, _reservation, _room, _task_type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    resp = client.patch(
        f"/facility/tasks/{task['id']}/complete", headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_completed"] is True


def test_complete_unknown_task_404(client, db, seeded_company):
    _tech, tech_headers = _make_technician(client, db, seeded_company)

    resp = client.patch(
        f"/facility/tasks/{uuid.uuid4()}/complete", headers=tech_headers
    )
    assert resp.status_code == 404, resp.text


def test_my_tasks_includes_activities_the_user_organized(
    client, db, seeded_company, facility_coordinator_headers
):
    """The coordinator who creates a task owns its calendar event (organizer)
    but is never "assigned" to it — My Tasks must still show it to them,
    tagged as organized, while the technician sees it as assigned."""
    tech, tech_headers = _make_technician(client, db, seeded_company)
    task, _res, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    mine = {
        i["id"]: i for i in _my_today(client, facility_coordinator_headers, today=TODAY)
    }
    assert task["id"] in mine
    assert mine[task["id"]]["my_roles"] == ["organizer"]

    theirs = {i["id"]: i for i in _my_today(client, tech_headers, today=TODAY)}
    assert theirs[task["id"]]["my_roles"] == ["assigned"]


def test_my_tasks_items_carry_the_activity_card(
    client, db, seeded_company, facility_coordinator_headers
):
    """The card view renders the same detail as Today's Activity, delivered
    on each My Tasks item rather than through a second request."""
    tech, tech_headers = _make_technician(client, db, seeded_company)
    task, reservation, room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    item = next(
        i for i in _my_today(client, tech_headers, today=TODAY) if i["id"] == task["id"]
    )
    card = item["activity"]
    assert card["id"] == task["id"]
    assert card["room_name"] == room.name
    assert card["reservation_no"] == reservation.reservation_no
    assert card["people"] != []


def test_completion_is_shared_and_names_who_completed_it(
    client, db, seeded_company, facility_coordinator_headers
):
    """One shared completion per task: the technician marks it done, and the
    organizer's My Tasks and the kiosk both show it done — by that person."""
    from api.v1.facility.services import _user_names_by_id

    tech, tech_headers = _make_technician(client, db, seeded_company)
    task, _res, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    resp = client.patch(f"/facility/tasks/{task['id']}/complete", headers=tech_headers)
    assert resp.status_code == 200, resp.text
    tech_name = _user_names_by_id(db, {tech.id})[tech.id]

    organizer_view = next(
        i
        for i in _my_today(client, facility_coordinator_headers, today=TODAY)
        if i["id"] == task["id"]
    )
    assert organizer_view["is_completed"] is True
    assert organizer_view["completed_by_name"] == tech_name

    kiosk = client.get(
        "/facility/dashboard/today",
        params={"today": TODAY.isoformat()},
        headers=facility_coordinator_headers,
    ).json()
    card = next(i for i in kiosk["items"] if i["id"] == task["id"])
    assert card["completed_by_name"] == tech_name
