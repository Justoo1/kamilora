"""Study planner, phase 6: general facility work - a weekday rota, Facility
Work Staff, even fill, publishing to calendars, retiring, the append-only audit
log, and the study planner seeing it as busy (docs/FACILITY_STUDY_PLANNER_DESIGN.md)."""

from datetime import date, timedelta

import pytest

from ..conftest import _make_room

MONDAY = date(2031, 3, 3)
assert MONDAY.weekday() == 0


def _staff(db, company, n=2, *, group=True):
    """Employees with a Kamilora login, in the Facility Work Staff group."""
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from tests.helpers.users import create_verified_user

    g = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "facility",
            SecurityGroup.name == "Facility Work Staff",
        )
        .one()
    )
    out = []
    for i in range(n):
        user = create_verified_user(db, company_id=company.id)
        db.add(
            Employee(
                company_id=company.id,
                first_name=f"Cleaner{i}",
                last_name=f"Work {user.id.hex[:4]}",
                employment_type=EmploymentType.full_time,
                user_id=user.id,
                max_daily_hours=8,
                max_weekly_hours=40,
            )
        )
        if group:
            db.add(UserGroup(user_id=user.id, group_id=g.id, company_id=company.id))
        out.append(user)
    db.commit()
    return out


def _task(client, headers, **over):
    body = {
        "name": f"Corridor clean {over.pop('tag', '')}".strip(),
        "category": "cleaning",
        "start_date": MONDAY.isoformat(),
        "end_date": (MONDAY + timedelta(days=13)).isoformat(),
        "weekdays": [0, 2, 4],
        "start_time": "07:00",
        "duration_minutes": 60,
        "people_needed": 1,
        **over,
    }
    return client.post("/facility/work/tasks", json=body, headers=headers)


def _board(client, headers, start=MONDAY, days=13, mine=False):
    resp = client.get(
        f"/facility/work/board?start={start}&end={start + timedelta(days=days)}"
        + ("&mine=true" if mine else ""),
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _mine(board, task_id):
    return [i for i in board["items"] if i["task_id"] == task_id]


@pytest.fixture
def clean_slate(db, seeded_company):
    """Retire other tests' facility work in the shared company, so fill and
    the board see only this test's tasks."""
    from api.v1.facility.planner.models import FacilityWorkTask

    db.query(FacilityWorkTask).filter(
        FacilityWorkTask.company_id == seeded_company.id
    ).update({"active": False})
    db.commit()


# ── Tasks ───────────────────────────────────────────────────────────────────


def test_a_rota_happens_on_its_weekdays(
    client, facility_coordinator_headers, facility_user_headers
):
    resp = _task(client, facility_coordinator_headers, tag="rota")
    assert resp.status_code == 201, resp.text
    t = resp.json()
    assert t["weekdays"] == [0, 2, 4] and t["end_time"] == "08:00"
    days = [i["day"] for i in _mine(_board(client, facility_user_headers), t["id"])]
    assert days == [
        (MONDAY + timedelta(days=d)).isoformat() for d in (0, 2, 4, 7, 9, 11)
    ]
    assert all(
        i["gap"] == 1 for i in _mine(_board(client, facility_user_headers), t["id"])
    )


def test_task_refusals(client, facility_coordinator_headers, facility_user_headers):
    backwards = _task(
        client,
        facility_coordinator_headers,
        end_date=(MONDAY - timedelta(days=1)).isoformat(),
    )
    assert (
        backwards.status_code == 422
        and "end_date" in backwards.json()["details"]["fields"]
    )
    once = _task(client, facility_coordinator_headers, weekdays=[])
    assert once.status_code == 422 and "end_date" in once.json()["details"]["fields"]
    late = _task(
        client, facility_coordinator_headers, start_time="23:30", duration_minutes=60
    )
    assert (
        late.status_code == 422
        and "duration_minutes" in late.json()["details"]["fields"]
    )
    kind = _task(client, facility_coordinator_headers, category="party")
    assert kind.status_code == 422 and "category" in kind.json()["details"]["fields"]
    blank = _task(client, facility_coordinator_headers, name="   ")
    assert blank.status_code == 422 and "name" in blank.json()["details"]["fields"]
    assert _task(client, facility_user_headers).status_code == 403


def test_a_change_is_audited_with_old_and_new_values(
    client, facility_coordinator_headers
):
    t = _task(client, facility_coordinator_headers, tag="audit").json()
    body = {
        k: t[k]
        for k in (
            "name",
            "category",
            "start_date",
            "end_date",
            "weekdays",
            "start_time",
            "duration_minutes",
        )
    }
    resp = client.put(
        f"/facility/work/tasks/{t['id']}",
        json={**body, "start_time": "08:30", "people_needed": 2},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    log = client.get(
        f"/facility/work/audit?task_id={t['id']}", headers=facility_coordinator_headers
    ).json()
    assert log[0]["action"] == "task_changed"
    assert "Start time: 07:00 → 08:30" in log[0]["summary"]
    assert "People needed: 1 → 2" in log[0]["summary"]
    assert log[-1]["action"] == "task_added"


def test_the_audit_log_cannot_be_changed(db, client, facility_coordinator_headers):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    t = _task(client, facility_coordinator_headers, tag="immutable").json()
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(
            text("UPDATE facility_work_audit_log SET summary = 'x' WHERE task_id = :t"),
            {"t": t["id"]},
        )
    db.rollback()
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(
            text("DELETE FROM facility_work_audit_log WHERE task_id = :t"),
            {"t": t["id"]},
        )
    db.rollback()


# ── Assigning ───────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("clean_slate")
def test_fill_shares_the_work_out_and_keeps_the_rules(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.hr.models import Employee, EmployeeLeave, LeaveStatus

    a, b = _staff(db, seeded_company, 2)
    _staff(db, seeded_company, 1, group=False)  # not in the group: never put on it
    t = _task(client, facility_coordinator_headers, tag="fill").json()
    # b is on leave the first week.
    emp = db.query(Employee).filter(Employee.user_id == b.id).one()
    db.add(
        EmployeeLeave(
            company_id=seeded_company.id,
            employee_id=emp.id,
            start_date=MONDAY,
            end_date=MONDAY + timedelta(days=6),
            status=LeaveStatus.approved,
        )
    )
    db.commit()

    resp = client.post(
        "/facility/work/fill",
        json={
            "start": MONDAY.isoformat(),
            "end": (MONDAY + timedelta(days=13)).isoformat(),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    items = _mine(_board(client, facility_coordinator_headers), t["id"])
    assert all(i["gap"] == 0 and len(i["people"]) == 1 for i in items)
    who = [i["people"][0]["user_id"] for i in items]
    assert set(who[:3]) == {str(a.id)}, "b is on leave the first week"
    assert who[3:].count(str(b.id)) >= 2, (
        "the second week goes mostly to b, to even out"
    )

    again = client.post(
        "/facility/work/fill",
        json={
            "start": MONDAY.isoformat(),
            "end": (MONDAY + timedelta(days=13)).isoformat(),
        },
        headers=facility_coordinator_headers,
    ).json()
    assert again == {"added": 0, "gaps_left": 0}


@pytest.mark.usefixtures("clean_slate")
def test_assign_checks_the_group_and_clashes(
    client, db, seeded_company, facility_coordinator_headers
):
    (a,) = _staff(db, seeded_company, 1)
    (outsider,) = _staff(db, seeded_company, 1, group=False)
    t1 = _task(client, facility_coordinator_headers, tag="one").json()
    t2 = _task(
        client, facility_coordinator_headers, tag="two", start_time="07:30"
    ).json()
    url = f"/facility/work/tasks/{t1['id']}/days/{MONDAY}/people"

    no = client.post(
        url, json={"user_id": str(outsider.id)}, headers=facility_coordinator_headers
    )
    assert no.status_code == 422 and "user_id" in no.json()["details"]["fields"]
    ok = client.post(
        url, json={"user_id": str(a.id)}, headers=facility_coordinator_headers
    )
    assert ok.status_code == 200, ok.text
    clash = client.post(
        f"/facility/work/tasks/{t2['id']}/days/{MONDAY}/people",
        json={"user_id": str(a.id)},
        headers=facility_coordinator_headers,
    )
    assert clash.status_code == 409 and "Busy 07:00-08:00" in clash.json()["message"]
    tuesday = client.post(
        f"/facility/work/tasks/{t1['id']}/days/{MONDAY + timedelta(days=1)}/people",
        json={"user_id": str(a.id)},
        headers=facility_coordinator_headers,
    )
    assert tuesday.status_code == 422, "the rota isn't on Tuesdays"

    people = client.get(
        f"/facility/work/tasks/{t2['id']}/days/{MONDAY}/people",
        headers=facility_coordinator_headers,
    ).json()
    assert next(p for p in people if p["user_id"] == str(a.id))["status"] == "busy"
    assert str(outsider.id) not in {p["user_id"] for p in people}

    off = client.post(
        f"{url}/remove",
        json={"user_id": str(a.id)},
        headers=facility_coordinator_headers,
    )
    assert off.status_code == 200
    assert _mine(_board(client, facility_coordinator_headers), t1["id"])[0]["gap"] == 1


# ── Calendars and retiring ──────────────────────────────────────────────────


@pytest.mark.usefixtures("clean_slate")
def test_publish_then_retire(client, db, seeded_company, facility_coordinator_headers):
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent
    from api.v1.facility.planner.models import FacilityWorkAssignment

    (a,) = _staff(db, seeded_company, 1)
    t = _task(client, facility_coordinator_headers, tag="publish").json()
    url = f"/facility/work/tasks/{t['id']}/days"
    for d in (MONDAY, MONDAY + timedelta(days=2)):
        client.post(
            f"{url}/{d}/people",
            json={"user_id": str(a.id)},
            headers=facility_coordinator_headers,
        )
    rng = {
        "start": MONDAY.isoformat(),
        "end": (MONDAY + timedelta(days=13)).isoformat(),
    }
    assert _board(client, facility_coordinator_headers)["to_publish"] == 2

    first = client.post(
        "/facility/work/publish", json=rng, headers=facility_coordinator_headers
    ).json()
    assert first["created"] == 2 and first["asked_to_accept"] == 2
    events = db.query(CalendarEvent).filter(CalendarEvent.res_id == t["id"]).all()
    assert len(events) == 2 and all(e.res_model == "facility_work.task" for e in events)
    assert {
        a_.user_id
        for e in events
        for a_ in db.query(CalendarAttendee).filter(CalendarAttendee.event_id == e.id)
    } == {a.id}
    assert all(
        i["calendar"] in ("current", "none")
        for i in _mine(_board(client, facility_coordinator_headers), t["id"])
    )

    again = client.post(
        "/facility/work/publish", json=rng, headers=facility_coordinator_headers
    ).json()
    assert again["unchanged"] == 2 and again["created"] == 0

    client.post(
        f"{url}/{MONDAY}/people/remove",
        json={"user_id": str(a.id)},
        headers=facility_coordinator_headers,
    )
    third = client.post(
        "/facility/work/publish", json=rng, headers=facility_coordinator_headers
    ).json()
    assert third["cancelled"] == 1

    retired = client.post(
        "/facility/work/tasks/retire",
        json={"ids": [t["id"]]},
        headers=facility_coordinator_headers,
    ).json()
    assert retired == {"retired": 1, "assignments_removed": 1, "entries_cancelled": 1}
    db.expire_all()
    assert all(
        e.is_cancelled
        for e in db.query(CalendarEvent).filter(CalendarEvent.res_id == t["id"])
    )
    assert (
        db.query(FacilityWorkAssignment)
        .filter(FacilityWorkAssignment.task_id == t["id"])
        .count()
        == 0
    )
    assert not _mine(_board(client, facility_coordinator_headers), t["id"])
    changed = client.put(
        f"/facility/work/tasks/{t['id']}",
        json={
            k: t[k]
            for k in (
                "name",
                "category",
                "start_date",
                "start_time",
                "duration_minutes",
            )
        },
        headers=facility_coordinator_headers,
    )
    assert changed.status_code == 409, "a retired task is read-only"
    listed = client.get(
        "/facility/work/tasks?state=retired&q=publish",
        headers=facility_coordinator_headers,
    ).json()
    assert [r["id"] for r in listed] == [t["id"]]


# ── The study planner sees it ───────────────────────────────────────────────


@pytest.mark.usefixtures("clean_slate")
def test_the_planner_sees_facility_work_as_busy(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.planner.staffing import load_people
    from core.validators import company_zone

    (a,) = _staff(db, seeded_company, 1)
    room = _make_room(db, seeded_company, name=f"Work room {a.id.hex[:6]}")
    t = _task(
        client, facility_coordinator_headers, tag="busy", room_id=str(room.id)
    ).json()
    client.post(
        f"/facility/work/tasks/{t['id']}/days/{MONDAY}/people",
        json={"user_id": str(a.id)},
        headers=facility_coordinator_headers,
    )
    people = load_people(
        db,
        seeded_company.id,
        None,
        {},
        set(),
        [],
        MONDAY,
        MONDAY,
        company_zone(db, seeded_company.id),
    )
    me = next(p for p in people if p.user_id == str(a.id))
    assert any(
        b.source == "facility_work" and b.date == MONDAY and b.start == 7 * 60
        for b in me.busy
    )

    from api.v1.facility.planner.work import blocked_rooms

    assert (
        str(room.id),
        MONDAY,
        7 * 60,
        8 * 60,
        "Facility work: Corridor clean busy",
    ) in blocked_rooms(db, seeded_company.id, MONDAY, MONDAY)


def test_another_company_cannot_see_facility_work(
    client, facility_coordinator_headers, other_tenant_headers
):
    t = _task(client, facility_coordinator_headers, tag="tenant").json()
    assert not _mine(_board(client, other_tenant_headers), t["id"])
    resp = client.put(
        f"/facility/work/tasks/{t['id']}",
        json={
            k: t[k]
            for k in (
                "name",
                "category",
                "start_date",
                "start_time",
                "duration_minutes",
            )
        },
        headers=other_tenant_headers,
    )
    assert resp.status_code in (403, 404)
