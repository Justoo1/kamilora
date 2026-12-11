"""Child-task personnel assignment — the FacilityChildTask mirror of ERP-534's
task assignment, so a child task in the open-tasks queue is as actionable as a
regular occurrence.

The distinguishing fact under test throughout: a child task's personnel are
FacilityChildTaskPersonnelLink rows (ERP-520's design), never CalendarAttendee
rows on its event.
"""

import uuid
from datetime import date, datetime, timedelta

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)
from .test_schedule_details import _make_task_type, _make_user
from .test_task_assignment import _approve_leave, _attendees, _iso

CHILD_TASK_DAY = date(2026, 8, 3)  # a Monday, clear of the other facility tests' days


def _links(db, child_task_id):
    from api.v1.facility.models import FacilityChildTaskPersonnelLink

    return (
        db.query(FacilityChildTaskPersonnelLink)
        .filter(FacilityChildTaskPersonnelLink.child_task_id == child_task_id)
        .all()
    )


def _setup_child_task(
    client, db, company, headers, *, day=CHILD_TASK_DAY, schedule_personnel=1
):
    """A general child task created through the API, so it gets its real
    calendar event (09:00–09:30 on `day`, the schedule detail's dose time) and
    its initial personnel link.

    `schedule_personnel` sets the parent schedule detail's template headcount —
    the child task's `expected_count` in the open-tasks queue. Only the first
    of those users starts out linked to the child task itself.
    """
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db, company, partner, checkin_date=day, checkout_date=day
    )
    _make_reservation_line(db, company, reservation, room)
    parent_type = _make_task_type(db, company)
    child_type = _make_task_type(db, company)
    users = [_make_user(client, db, company) for _ in range(schedule_personnel)]

    schedule_detail = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(parent_type.id),
            "start_date": day.isoformat(),
            "start_time": "09:00:00",
            "personnel_links": [
                {"user_id": str(user.id), "is_primary": index == 0}
                for index, user in enumerate(users)
            ],
        },
        headers=headers,
    )
    assert schedule_detail.status_code == 201, schedule_detail.text

    child_task = client.post(
        f"/facility/schedule-details/{schedule_detail.json()['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(users[0].id)],
            "start_date": day.isoformat(),
            "start_time": "09:00:00",
            # users[0] is now a real attendee on the parent occurrence's
            # event at this same time (personnel_links are attached at
            # generation time) — allow_overtime acknowledges the
            # deliberate overlap.
            "allow_overtime": True,
        },
        headers=headers,
    )
    assert child_task.status_code == 201, child_task.text
    return child_task.json(), reservation, child_type, users


# ── assign / unassign ───────────────────────────────────────────────────────


def test_assign_then_unassign_child_task_personnel(
    client, db, seeded_company, facility_coordinator_headers
):
    child_task, _reservation, _child_type, users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    newcomer = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json={"user_id": str(newcomer.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert set(resp.json()["personnel_user_ids"]) == {
        str(users[0].id),
        str(newcomer.id),
    }

    db.expire_all()
    assert {str(link.user_id) for link in _links(db, child_task["id"])} == {
        str(users[0].id),
        str(newcomer.id),
    }
    # Deliberately NOT a CalendarAttendee row — only the organizer row Calendar
    # auto-creates for the event's owner exists.
    assert [
        a.is_organizer for a in _attendees(db, child_task["calendar_event_id"])
    ] == [True]

    get_resp = client.get(
        f"/facility/child-tasks/{child_task['id']}",
        headers=facility_coordinator_headers,
    )
    assert set(get_resp.json()["personnel_user_ids"]) == {
        str(users[0].id),
        str(newcomer.id),
    }

    unassign_resp = client.delete(
        f"/facility/child-tasks/{child_task['id']}/assign/{newcomer.id}",
        headers=facility_coordinator_headers,
    )
    assert unassign_resp.status_code == 200, unassign_resp.text
    assert unassign_resp.json()["personnel_user_ids"] == [str(users[0].id)]

    db.expire_all()
    assert [str(link.user_id) for link in _links(db, child_task["id"])] == [
        str(users[0].id)
    ]


def test_assign_child_task_is_idempotent(
    client, db, seeded_company, facility_coordinator_headers
):
    child_task, _reservation, _child_type, users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    payload = {"user_id": str(users[0].id)}  # already linked at creation

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json=payload,
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["personnel_user_ids"] == [str(users[0].id)]

    db.expire_all()
    assert len(_links(db, child_task["id"])) == 1


def test_unassign_child_task_user_who_is_not_assigned_404(
    client, db, seeded_company, facility_coordinator_headers
):
    child_task, _reservation, _child_type, _users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    stranger = _make_user(client, db, seeded_company)

    resp = client.delete(
        f"/facility/child-tasks/{child_task['id']}/assign/{stranger.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_assign_child_task_rejects_approved_leave_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    child_task, _reservation, _child_type, _users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    newcomer = _make_user(client, db, seeded_company)
    _approve_leave(
        db,
        seeded_company,
        newcomer,
        start=CHILD_TASK_DAY - timedelta(days=2),
        end=CHILD_TASK_DAY,
    )

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json={"user_id": str(newcomer.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "leave_conflict"


def test_assign_child_task_rejects_calendar_conflict(
    client, db, seeded_company, facility_coordinator_headers
):
    """The conflict window comes off the child task's calendar event — the only
    place a child task's times live."""
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    child_task, _reservation, _child_type, users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    newcomer = _make_user(client, db, seeded_company)

    conflicting = CalendarEvent(
        company_id=seeded_company.id,
        title="Existing meeting",
        start_at=datetime.fromisoformat(
            _iso(CHILD_TASK_DAY, 9, 15).replace("Z", "+00:00")
        ),
        end_at=datetime.fromisoformat(
            _iso(CHILD_TASK_DAY, 9, 45).replace("Z", "+00:00")
        ),
        owner_id=newcomer.id,
    )
    db.add(conflicting)
    db.flush()
    db.add(
        CalendarAttendee(
            company_id=seeded_company.id, event_id=conflicting.id, user_id=newcomer.id
        )
    )
    db.commit()

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json={"user_id": str(newcomer.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "calendar_conflict"

    db.expire_all()
    assert {str(link.user_id) for link in _links(db, child_task["id"])} == {
        str(users[0].id)
    }


def test_assign_child_task_force_overrides_conflict_and_posts_chatter_note(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.chatter.models import Message

    child_task, reservation, _child_type, _users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    newcomer = _make_user(client, db, seeded_company)
    _approve_leave(
        db,
        seeded_company,
        newcomer,
        start=CHILD_TASK_DAY - timedelta(days=2),
        end=CHILD_TASK_DAY,
    )

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign?force=true",
        json={"user_id": str(newcomer.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert str(newcomer.id) in resp.json()["personnel_user_ids"]

    # The override note lands on the parent reservation, like the task version's.
    notes = (
        db.query(Message)
        .filter(
            Message.res_model == "facility.reservation",
            Message.res_id == reservation.id,
        )
        .all()
    )
    assert any("Availability conflict overridden" in (n.body or "") for n in notes)


def test_assign_child_task_rejects_inactive_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    """_assert_assignees_active is not bypassable by force — an archived
    account cannot be double-booked into legitimacy."""
    child_task, _reservation, _child_type, _users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    archived = _make_user(client, db, seeded_company)
    archived.active = False
    db.commit()

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json={"user_id": str(archived.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text

    forced = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign?force=true",
        json={"user_id": str(archived.id)},
        headers=facility_coordinator_headers,
    )
    assert forced.status_code == 422, forced.text

    db.expire_all()
    assert len(_links(db, child_task["id"])) == 1


def test_assign_child_task_requires_facility_update_permission(
    client, db, seeded_company, facility_coordinator_headers, facility_user_headers
):
    child_task, _reservation, _child_type, users = _setup_child_task(
        client, db, seeded_company, facility_coordinator_headers
    )
    newcomer = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json={"user_id": str(newcomer.id)},
        headers=facility_user_headers,
    )
    assert resp.status_code == 403, resp.text

    unassign_resp = client.delete(
        f"/facility/child-tasks/{child_task['id']}/assign/{users[0].id}",
        headers=facility_user_headers,
    )
    assert unassign_resp.status_code == 403, unassign_resp.text


def test_assign_unknown_child_task_404(
    client, db, seeded_company, facility_coordinator_headers
):
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/child-tasks/{uuid.uuid4()}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_assign_cross_company_child_task_404(
    client,
    db,
    seeded_company,
    fresh_company,
    other_tenant_headers,
    facility_coordinator_headers,
):
    child_task, _reservation, _child_type, _users = _setup_child_task(
        client,
        db,
        fresh_company,
        other_tenant_headers,
        day=CHILD_TASK_DAY + timedelta(days=7),
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


# ── open-tasks queue ────────────────────────────────────────────────────────


def test_child_task_leaves_open_queue_once_expected_personnel_reached(
    client, db, seeded_company, facility_coordinator_headers
):
    """The gap this ticket closes: a child task was permanently understaffed in
    the queue with no write path to fix it. Now assigning through the child-task
    endpoint moves it out, exactly as staffing a FacilityTask does."""
    day = CHILD_TASK_DAY + timedelta(days=14)
    child_task, _reservation, child_type, users = _setup_child_task(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        day=day,
        schedule_personnel=2,
    )

    def _queue():
        resp = client.get(
            "/facility/tasks/open",
            params={
                "date_from": day.isoformat(),
                "date_to": day.isoformat(),
                "task_type_id": str(child_type.id),
            },
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    items = _queue()
    assert len(items) == 1
    assert items[0]["kind"] == "child_task"
    assert items[0]["id"] == child_task["id"]
    assert items[0]["assigned_count"] == 1
    assert items[0]["assigned_user_ids"] == [str(users[0].id)]
    assert items[0]["expected_count"] == 2

    # force=true: users[1] is now a real attendee on the parent occurrence's
    # event at this same time (personnel_links are attached at generation
    # time), so assigning them to the same-time child task is a deliberate
    # overlap, not an accidental double-booking.
    assign_resp = client.post(
        f"/facility/child-tasks/{child_task['id']}/assign?force=true",
        json={"user_id": str(users[1].id)},
        headers=facility_coordinator_headers,
    )
    assert assign_resp.status_code == 200, assign_resp.text
    assert _queue() == []

    # ...and unassigning puts it straight back.
    unassign_resp = client.delete(
        f"/facility/child-tasks/{child_task['id']}/assign/{users[1].id}",
        headers=facility_coordinator_headers,
    )
    assert unassign_resp.status_code == 200, unassign_resp.text
    assert len(_queue()) == 1
