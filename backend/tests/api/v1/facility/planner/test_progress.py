"""Study planner, phase 4: the technician side - accept or decline a planned
task with a reason, Started / Done / Couldn't do, missed tasks, and replacing
someone who declined (docs/FACILITY_STUDY_PLANNER_DESIGN.md)."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.helpers.users import bearer_for_email

from .test_apply import _apply, _approved, _attendees, _safe_first_dose, _url

pytestmark = pytest.mark.usefixtures("configured")


def _applied(client, db, reservation, coordinator, approver):
    """Apply the plan; return (task id, a person on it) for a staffed task."""
    from api.v1.facility.models import FacilityTask

    _approved(client, reservation, coordinator, approver)
    safe, _ = _safe_first_dose(client, reservation, coordinator)
    resp = _apply(client, reservation, coordinator, safe)
    assert resp.status_code == 200, resp.text
    key, people = next((k, a) for k, a in _attendees(db, reservation).items() if a)
    task = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.reservation_id == reservation.id, FacilityTask.plan_key == key
        )
        .one()
    )
    return task, next(iter(people))


def _headers(db, user_id):
    from api.v1.users.models import User

    return bearer_for_email(db.get(User, user_id).email)


def _grant_facility_user(db, company, user_id):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "facility", SecurityGroup.name == "Facility User"
        )
        .one()
    )
    db.add(UserGroup(user_id=user_id, group_id=group.id, company_id=company.id))
    db.commit()


def test_the_person_on_a_task_sees_what_they_can_do(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    resp = client.get(
        f"/facility/tasks/{task.id}/plan-status", headers=_headers(db, who)
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["on_task"] and body["can_respond"] and body["can_record"]
    assert body["my_status"] == "needs_action" and body["state"] == "planned"
    assert {r["code"] for r in body["decline_reasons"]} >= {"leave", "other"}

    by_event = client.get(
        f"/facility/calendar-events/{task.calendar_event_id}/plan-task",
        headers=_headers(db, who),
    )
    assert by_event.status_code == 200 and by_event.json()["task_id"] == str(task.id)


def test_accept_and_decline_with_a_reason(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    from api.v1.chatter.models import Message

    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    h = _headers(db, who)
    url = f"/facility/tasks/{task.id}/respond"
    accepted = client.post(url, json={"answer": "accepted"}, headers=h)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["my_status"] == "accepted"

    no_reason = client.post(url, json={"answer": "declined"}, headers=h)
    assert no_reason.status_code == 422
    assert "why" in no_reason.json()["details"]["fields"]["reason"]
    other_blank = client.post(
        url, json={"answer": "declined", "reason": "other"}, headers=h
    )
    assert (
        other_blank.status_code == 422
        and "note" in other_blank.json()["details"]["fields"]
    )

    declined = client.post(
        url, json={"answer": "declined", "reason": "clash"}, headers=h
    )
    assert declined.status_code == 200, declined.text
    body = declined.json()
    assert (
        body["my_status"] == "declined"
        and body["my_reason"]["label"] == "Clash with other work"
    )
    assert body["on_task"] is False
    notes = [
        m.body or "" for m in db.query(Message).filter(Message.res_id == reservation.id)
    ]
    assert any("Task declined" in n and "Clash with other work" in n for n in notes)

    progress = client.get(
        _url(reservation, "/progress"), headers=facility_coordinator_headers
    )
    assert progress.json()["counts"]["declined"] >= 1


def test_someone_not_on_the_task_cannot_answer_or_record(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    on_it = _attendees(db, reservation)[task.plan_key]
    stranger = next(u for u in trained_people if u.id not in on_it)
    h = _headers(db, stranger.id)
    assert (
        client.post(
            f"/facility/tasks/{task.id}/respond", json={"answer": "accepted"}, headers=h
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/facility/tasks/{task.id}/progress", json={"action": "started"}, headers=h
        ).status_code
        == 403
    )


def test_started_then_done_completes_the_task(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    h = _headers(db, who)
    url = f"/facility/tasks/{task.id}/progress"
    started = client.post(url, json={"action": "started"}, headers=h)
    assert started.status_code == 200, started.text
    assert started.json()["state"] in ("started", "missed")
    done = client.post(
        url, json={"action": "done", "note": "All animals dosed"}, headers=h
    )
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "done"
    assert [c["action"] for c in done.json()["checkins"]] == ["started", "done"]
    db.expire_all()
    db.refresh(task)
    assert task.is_completed and task.completed_by_id == who
    again = client.post(url, json={"action": "not_done", "reason": "time"}, headers=h)
    assert again.status_code == 409


def test_couldnt_do_needs_a_reason(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    h = _headers(db, who)
    url = f"/facility/tasks/{task.id}/progress"
    missing = client.post(url, json={"action": "not_done"}, headers=h)
    assert (
        missing.status_code == 422 and "reason" in missing.json()["details"]["fields"]
    )
    ok = client.post(
        url,
        json={
            "action": "not_done",
            "reason": "animal",
            "note": "Vet hold on 2 animals",
        },
        headers=h,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["state"] == "not_done"
    db.expire_all()
    db.refresh(task)
    assert not task.is_completed, "couldn't do is not done"
    row = next(
        r
        for r in client.get(
            _url(reservation, "/progress"), headers=facility_coordinator_headers
        ).json()["tasks"]
        if r["task_id"] == str(task.id)
    )
    assert (
        row["state"] == "not_done"
        and row["progress_reason"] == "Animal health / vet hold"
    )


def test_a_coordinator_records_for_someone(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    resp = client.post(
        f"/facility/tasks/{task.id}/progress",
        json={"action": "done", "person_id": str(who)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    checkin = resp.json()["checkins"][-1]
    assert checkin["user_id"] == str(who) and checkin["recorded_by"]


def test_a_task_past_its_grace_is_missed(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, _ = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    task.scheduled_start = datetime.now(UTC) - timedelta(days=1, hours=1)
    task.scheduled_end = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    progress = client.get(
        _url(reservation, "/progress"), headers=facility_coordinator_headers
    ).json()
    row = next(r for r in progress["tasks"] if r["task_id"] == str(task.id))
    assert row["state"] == "missed" and progress["counts"]["missed"] >= 1


def test_replacing_someone_who_declined(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    from api.v1.facility.planner.models import FacilityPlanPins

    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    client.post(
        f"/facility/tasks/{task.id}/respond",
        json={"answer": "declined", "reason": "leave"},
        headers=_headers(db, who),
    )
    options = client.get(
        _url(reservation, f"/tasks/{task.id}/candidates"),
        headers=facility_coordinator_headers,
    )
    assert options.status_code == 200, options.text
    declined_row = next(c for c in options.json() if c["user_id"] == str(who))
    assert declined_row["status"] == "unavailable", (
        "the person who declined is not offered again"
    )
    pick = next(c for c in options.json() if c["status"] == "ok")

    resp = client.post(
        _url(reservation, "/replace"),
        json={
            "task_id": str(task.id),
            "out_user_id": str(who),
            "in_user_id": pick["user_id"],
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()
    people = _attendees(db, reservation)[task.plan_key]
    assert (
        people[who] == "declined"
        and str(next(u for u in people if str(u) == pick["user_id"])) == pick["user_id"]
    )
    pins = (
        db.query(FacilityPlanPins)
        .filter(FacilityPlanPins.reservation_id == reservation.id)
        .one()
        .pins
    )
    assert pick["user_id"] in pins["staff"].values(), (
        "applying again keeps the replacement"
    )

    twice = client.post(
        _url(reservation, "/replace"),
        json={
            "task_id": str(task.id),
            "out_user_id": str(who),
            "in_user_id": pick["user_id"],
        },
        headers=facility_coordinator_headers,
    )
    assert twice.status_code == 422


def test_my_tasks_shows_planned_tasks_with_the_answer(
    client,
    db,
    seeded_company,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    _grant_facility_user(db, seeded_company, who)
    day = task.scheduled_start.date().isoformat()
    resp = client.get(
        f"/facility/tasks/my-today?today={day}", headers=_headers(db, who)
    )
    assert resp.status_code == 200, resp.text
    item = next(i for i in resp.json() if i["id"] == str(task.id))
    assert item["is_plan_task"] and item["my_response"] == "needs_action"
    assert item["plan_state"] in ("planned", "missed")


def test_the_staff_check_flags_leave_and_lost_training(
    client,
    db,
    seeded_company,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    from api.v1.hr.models import Employee, EmployeeLeave, HandsOnRecord, LeaveStatus

    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    clean = client.get(
        _url(reservation, "/progress"), headers=facility_coordinator_headers
    ).json()
    row = next(r for r in clean["tasks"] if r["task_id"] == str(task.id))
    assert all(
        i["severity"] != "problem" for p in row["people"] for i in p["issues"]
    ), "nothing wrong straight after applying"

    emp = db.query(Employee).filter(Employee.user_id == who).one()
    day = task.scheduled_start.date()
    db.add(
        EmployeeLeave(
            company_id=seeded_company.id,
            employee_id=emp.id,
            start_date=day - timedelta(days=1),
            end_date=day + timedelta(days=1),
            status=LeaveStatus.approved,
        )
    )
    db.query(HandsOnRecord).filter(HandsOnRecord.employee_id == emp.id).delete()
    db.commit()

    body = client.get(
        _url(reservation, "/progress"), headers=facility_coordinator_headers
    ).json()
    row = next(r for r in body["tasks"] if r["task_id"] == str(task.id))
    mine = next(p for p in row["people"] if p["user_id"] == str(who))
    kinds = {i["kind"] for i in mine["issues"]}
    assert {"leave", "training"} <= kinds, mine["issues"]
    assert body["counts"]["staff"] >= 1
