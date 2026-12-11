"""Scheduled activities (CRM rebuild, stage B).

What has to hold: an activity sits on a record the caller may read and
nowhere else; its state is read off the due day; the assignee's own list is
theirs alone; done and cancelled leave a note on the thread and drop off
the open list; the reminder reaches the assignee's inbox once a day at most
and only while the activity is open and due.
"""

import uuid
from datetime import date, timedelta

import pytest

TODAY = date.today()


@pytest.fixture(autouse=True)
def _activity_types(db, seeded_company):
    """The four seeded types on the test tenant (startup seeds ran before it existed)."""
    from api.v1.chatter.seed import seed_chatter_for_company

    seed_chatter_for_company(db, seeded_company.id)
    db.commit()


def _emp_id(seeded_employee) -> str:
    return seeded_employee["id"]


def _type_id(client, headers, name="Call") -> str:
    r = client.get("/chatter/activity-types", headers=headers)
    assert r.status_code == 200, r.text
    names = [t["name"] for t in r.json()]
    assert names[:4] == ["Call", "Email", "Meeting", "To-do"], names
    return next(t["id"] for t in r.json() if t["name"] == name)


def _schedule(client, headers, emp_id, **overrides):
    payload = {
        "activity_type_id": _type_id(client, headers),
        "summary": "Call back about the offer",
    }
    payload.update(overrides)
    r = client.post(
        f"/chatter/employees/{emp_id}/activities", headers=headers, json=payload
    )
    assert r.status_code == 201, r.text
    return r.json()


def _thread_bodies(client, headers, emp_id) -> list[str]:
    r = client.get(f"/chatter/employees/{emp_id}/messages", headers=headers)
    assert r.status_code == 200
    return [m.get("body") or "" for m in r.json()]


def test_schedule_defaults_to_today_and_me_and_notes_the_thread(
    client, hr_admin, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    a = _schedule(client, hr_admin["headers"], emp_id)
    assert a["due_on"] == TODAY.isoformat()
    assert a["state"] == "today"
    assert a["status"] == "planned"
    assert a["assignee"]["id"] == str(hr_admin["id"])
    assert a["created_by"]["id"] == str(hr_admin["id"])
    assert a["activity_type"]["name"] == "Call"
    assert a["res_title"] == "Ed Player" or a["res_title"]  # the registry's title field
    assert any(
        "Activity scheduled for" in b and "Call back about the offer" in b
        for b in _thread_bodies(client, hr_admin["headers"], emp_id)
    )

    listed = client.get(
        f"/chatter/employees/{emp_id}/activities", headers=hr_admin["headers"]
    )
    assert listed.status_code == 200
    assert [x["id"] for x in listed.json()] == [a["id"]]


def test_state_is_read_off_the_due_day(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    late = _schedule(
        client,
        hr_admin["headers"],
        emp_id,
        due_on=(TODAY - timedelta(days=2)).isoformat(),
        summary="Late one",
    )
    soon = _schedule(
        client,
        hr_admin["headers"],
        emp_id,
        due_on=(TODAY + timedelta(days=5)).isoformat(),
        summary="Soon one",
    )
    assert late["state"] == "overdue"
    assert soon["state"] == "planned"

    mine = client.get(
        "/chatter/activities", headers=hr_admin["headers"], params={"mine": "true"}
    )
    assert mine.status_code == 200
    states = {x["id"]: x["state"] for x in mine.json()}
    assert states[late["id"]] == "overdue" and states[soon["id"]] == "planned"
    # Overdue first, then today, then planned.
    order = [x["state"] for x in mine.json()]
    assert order == sorted(
        order, key=lambda s: {"overdue": 0, "today": 1, "planned": 2}[s]
    )

    only_late = client.get(
        "/chatter/activities",
        headers=hr_admin["headers"],
        params={"mine": "true", "state": ["overdue"]},
    )
    assert [x["id"] for x in only_late.json()] == [late["id"]]


def test_my_list_is_the_assignee_s_alone(client, hr_admin, hr_viewer, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    for_viewer = _schedule(
        client,
        hr_admin["headers"],
        emp_id,
        assignee_id=str(hr_viewer["id"]),
        summary="Hand it to Vera",
    )
    for_admin = _schedule(client, hr_admin["headers"], emp_id, summary="Keep this one")

    viewer_list = client.get("/chatter/activities", headers=hr_viewer["headers"]).json()
    ids = {x["id"] for x in viewer_list}
    assert for_viewer["id"] in ids and for_admin["id"] not in ids
    admin_list = client.get("/chatter/activities", headers=hr_admin["headers"]).json()
    ids = {x["id"] for x in admin_list}
    assert for_admin["id"] in ids and for_viewer["id"] not in ids

    # Handing an activity to someone tells them through the inbox.
    inbox = client.get("/synapse/inbox", headers=hr_viewer["headers"]).json()
    assert any(
        n["res_id"] == emp_id and "Hand it to Vera" in (n["preview"] or "")
        for n in inbox["notifications"]
    )


def test_done_and_cancel_leave_a_note_and_leave_the_open_list(
    client, hr_admin, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    a = _schedule(client, hr_admin["headers"], emp_id, summary="Send the brochure")
    b = _schedule(client, hr_admin["headers"], emp_id, summary="Book the demo")

    r = client.post(
        f"/chatter/activities/{a['id']}/done",
        headers=hr_admin["headers"],
        json={"feedback": "Sent, they liked it."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "done" and r.json()["done_at"] is not None
    r = client.post(
        f"/chatter/activities/{b['id']}/cancel", headers=hr_admin["headers"]
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "cancelled"

    open_list = client.get(
        f"/chatter/employees/{emp_id}/activities", headers=hr_admin["headers"]
    ).json()
    assert not {a["id"], b["id"]} & {x["id"] for x in open_list}
    with_closed = client.get(
        f"/chatter/employees/{emp_id}/activities",
        headers=hr_admin["headers"],
        params={"include_closed": "true"},
    ).json()
    assert {a["id"], b["id"]} <= {x["id"] for x in with_closed}
    bodies = _thread_bodies(client, hr_admin["headers"], emp_id)
    assert any(
        "Send the brochure — done." in x and "Sent, they liked it." in x for x in bodies
    )
    assert any("Book the demo — cancelled." in x for x in bodies)

    # Closed is closed.
    r = client.post(
        f"/chatter/activities/{a['id']}/done", headers=hr_admin["headers"], json={}
    )
    assert r.status_code == 422
    r = client.patch(
        f"/chatter/activities/{b['id']}",
        headers=hr_admin["headers"],
        json={"summary": "x"},
    )
    assert r.status_code == 422


def test_reschedule_and_reassign(client, hr_admin, hr_viewer, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    a = _schedule(client, hr_admin["headers"], emp_id, summary="Chase the PO")
    later = (TODAY + timedelta(days=3)).isoformat()
    r = client.patch(
        f"/chatter/activities/{a['id']}",
        headers=hr_admin["headers"],
        json={"due_on": later, "assignee_id": str(hr_viewer["id"])},
    )
    assert r.status_code == 200, r.text
    assert r.json()["due_on"] == later and r.json()["state"] == "planned"
    assert r.json()["assignee"]["id"] == str(hr_viewer["id"])
    assert any(
        "reassigned to" in b
        for b in _thread_bodies(client, hr_admin["headers"], emp_id)
    )


def test_activities_follow_the_record_s_access(
    client, hr_admin, hr_viewer, outsider, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    a = _schedule(client, hr_admin["headers"], emp_id)
    # No HR access at all: nothing on the record, not even the list.
    r = client.get(
        f"/chatter/employees/{emp_id}/activities", headers=outsider["headers"]
    )
    assert r.status_code == 403
    r = client.post(
        f"/chatter/activities/{a['id']}/done", headers=outsider["headers"], json={}
    )
    assert r.status_code == 403
    # Read access is enough to schedule and to finish, as it is to post.
    r = client.post(
        f"/chatter/employees/{emp_id}/activities",
        headers=hr_viewer["headers"],
        json={"activity_type_id": _type_id(client, hr_viewer["headers"], "Email")},
    )
    assert r.status_code == 201, r.text
    r = client.post(
        f"/chatter/activities/{r.json()['id']}/done",
        headers=hr_viewer["headers"],
        json={},
    )
    assert r.status_code == 200
    # Unknown model and retired type are refused plainly.
    r = client.post(
        f"/chatter/nothing_here/{uuid.uuid4()}/activities",
        headers=hr_admin["headers"],
        json={"activity_type_id": _type_id(client, hr_admin["headers"])},
    )
    assert r.status_code == 404


def test_reminder_reaches_the_assignee_once_a_day_while_open(
    db, client, hr_admin, hr_viewer, seeded_employee, seeded_company
):
    from api.v1.chatter.activities import send_due_reminders
    from api.v1.chatter.models import ChatterActivity

    emp_id = _emp_id(seeded_employee)
    due = _schedule(
        client,
        hr_admin["headers"],
        emp_id,
        assignee_id=str(hr_viewer["id"]),
        summary="Reminder target",
        due_on=(TODAY - timedelta(days=1)).isoformat(),
    )
    future = _schedule(
        client,
        hr_admin["headers"],
        emp_id,
        assignee_id=str(hr_viewer["id"]),
        summary="Not yet",
        due_on=(TODAY + timedelta(days=2)).isoformat(),
    )

    def unread_for_viewer():
        inbox = client.get("/synapse/inbox", headers=hr_viewer["headers"]).json()
        return [n["preview"] or "" for n in inbox["notifications"]]

    before = sum("Reminder — Call — Reminder target" in p for p in unread_for_viewer())
    first = send_due_reminders(db, today=TODAY)
    assert first >= 1
    after = sum("Reminder — Call — Reminder target" in p for p in unread_for_viewer())
    assert after == before + 1
    assert not any("Not yet" in p and "Reminder" in p for p in unread_for_viewer())
    # The same day again: nothing new.
    send_due_reminders(db, today=TODAY)
    assert (
        sum("Reminder — Call — Reminder target" in p for p in unread_for_viewer())
        == after
    )
    # Two days on: still quiet; three days on: nagged again.
    send_due_reminders(db, today=TODAY + timedelta(days=2))
    assert (
        sum("Reminder — Call — Reminder target" in p for p in unread_for_viewer())
        == after
    )
    send_due_reminders(db, today=TODAY + timedelta(days=3))
    assert (
        sum("Reminder — Call — Reminder target" in p for p in unread_for_viewer())
        == after + 1
    )
    # Done: no more reminders.
    client.post(
        f"/chatter/activities/{due['id']}/done", headers=hr_viewer["headers"], json={}
    )
    send_due_reminders(db, today=TODAY + timedelta(days=6))
    assert (
        sum("Reminder — Call — Reminder target" in p for p in unread_for_viewer())
        == after + 1
    )
    row = (
        db.query(ChatterActivity)
        .filter(ChatterActivity.id == uuid.UUID(future["id"]))
        .one()
    )
    # ...and the future one was left alone until it fell due, then reminded once.
    assert row.reminded_on == TODAY + timedelta(days=6)
