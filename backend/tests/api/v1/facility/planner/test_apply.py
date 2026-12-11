"""Study planner, phase 2: dates, the necropsy working-day rule, and applying
the plan to the reservation as Facility schedule details, tasks and calendar
events (docs/FACILITY_STUDY_PLANNER_DESIGN.md)."""

from datetime import date, timedelta
from pathlib import Path

import pytest

from ..conftest import (
    _make_room,
    _make_task_type,
)

SYN = Path(__file__).parent / "engine" / "synthetic"
DESIGN = (SYN / "s4_rat_pk_per_timepoint.html").read_bytes()
pytestmark = pytest.mark.usefixtures("configured")

SKILLS = (
    "Animal care",
    "Blood collection",
    "Necropsy",
    "Formulation",
    "Clinical observations",
)


def _url(reservation, tail=""):
    return f"/facility/reservations/{reservation.id}/plan{tail}"


def _approved(client, reservation, coordinator, approver):
    client.post(
        _url(reservation, "/design/upload"),
        files={"file": ("design.html", DESIGN, "text/html")},
        headers=coordinator,
    )
    client.post(_url(reservation, "/accept-defaults"), headers=coordinator)
    resp = client.post(_url(reservation, "/approve"), json={}, headers=approver)
    assert resp.status_code == 200, resp.text
    return resp.json()["analysis"]["version"]


def _preview(client, reservation, headers, first_dose, **extra):
    resp = client.post(
        _url(reservation, "/preview"),
        json={"first_dose": first_dose, **extra},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _safe_first_dose(client, reservation, headers):
    p = _preview(client, reservation, headers, "2031-12-01")
    return p["necropsy"]["safe"]["dates"][0], p


def _apply(client, reservation, headers, first_dose, **extra):
    return client.post(
        _url(reservation, "/apply"),
        json={"first_dose": first_dose, **extra},
        headers=headers,
    )


def _generated(db, reservation):
    from api.v1.facility.models import FacilityScheduleDetail, FacilityTask

    details = (
        db.query(FacilityScheduleDetail)
        .filter(
            FacilityScheduleDetail.reservation_id == reservation.id,
            FacilityScheduleDetail.plan_key.isnot(None),
        )
        .all()
    )
    tasks = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.reservation_id == reservation.id,
            FacilityTask.plan_key.isnot(None),
        )
        .all()
    )
    return details, tasks


# ── Preview ─────────────────────────────────────────────────────────────────


def test_preview_names_what_stands_in_the_way(
    client, db, reservation, facility_coordinator_headers
):
    client.post(
        _url(reservation, "/design/upload"),
        files={"file": ("design.html", DESIGN, "text/html")},
        headers=facility_coordinator_headers,
    )
    p = _preview(client, reservation, facility_coordinator_headers, "2031-12-01")
    assert p["model_status"] == "review" and p["can_apply"] is False
    assert p["tasks"] and p["days"]
    codes = {b["code"] for b in p["blockers"]}
    # Kinds of work this company has no Task Type for yet.
    if "unmapped_kinds" in codes:
        kinds = next(b for b in p["blockers"] if b["code"] == "unmapped_kinds")["kinds"]
        assert kinds


def test_preview_with_task_types_and_an_approved_model_can_apply(
    client, reservation, task_types, facility_coordinator_headers, approver_headers
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    assert p["blockers"] == [] and p["can_apply"] is True
    assert p["necropsy"]["offdays"] == []
    line = p["lines"][0]
    assert line["task_type_name"] and line["room_name"] and line["occurrences"] >= 1
    assert p["not_staff"], "the study report and shipment are shown, not booked"


def test_first_dose_validation(
    client, reservation, task_types, facility_coordinator_headers, approver_headers
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    resp = client.post(
        _url(reservation, "/preview"),
        json={"first_dose": {"1": "2031-12-01"}},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422
    assert "every group" in resp.json()["details"]["fields"]["first_dose"]

    bad_time = client.post(
        _url(reservation, "/preview"),
        json={"first_dose": "2031-12-01", "settings": {"dose_time": "nine"}},
        headers=facility_coordinator_headers,
    )
    assert bad_time.status_code == 422
    assert "HH:MM" in bad_time.json()["details"]["fields"]["dose_time"]


# ── Applying ────────────────────────────────────────────────────────────────


def test_apply_writes_schedules_tasks_and_calendar_events(
    client, db, reservation, task_types, facility_coordinator_headers, approver_headers
):
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    version = _approved(
        client, reservation, facility_coordinator_headers, approver_headers
    )
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    resp = _apply(
        client,
        reservation,
        facility_coordinator_headers,
        safe,
        analysis_version=version,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    staff = len(
        p["staffing"]["events"]
    )  # same procedure, same time, several groups: one task
    assert 0 < staff <= len([t for t in p["tasks"] if t["skill"]])
    assert result["tasks_created"] == staff
    assert result["schedules_created"] == len(p["lines"])

    details, tasks = _generated(db, reservation)
    assert len(details) == len(p["lines"]) and len(tasks) == staff
    d = details[0]
    assert d.schedule_pattern.value == "custom" and d.selected_dates
    assert (
        d.room_id is not None
        and d.duration_minutes >= 1
        and d.calendar_event_id is not None
    )
    event = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == tasks[0].calendar_event_id)
        .one()
    )
    assert event.res_model == "facility_schedule_detail"
    assert (
        db.query(CalendarAttendee).filter(CalendarAttendee.event_id == event.id).count()
        == 0
    ), "the coordinator applying the plan is not put on every task"

    plan = client.get(_url(reservation), headers=facility_coordinator_headers).json()
    assert plan["applied"]["analysis_version"] == version
    assert plan["applied"]["outdated"] is False

    # Facility's own schedule list reads generated details like hand-made ones.
    listed = client.get(
        f"/facility/reservations/{reservation.id}/schedule-details",
        headers=facility_coordinator_headers,
    )
    assert listed.status_code == 200, listed.text


def test_applying_again_updates_instead_of_duplicating(
    client, db, reservation, task_types, facility_coordinator_headers, approver_headers
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    _apply(client, reservation, facility_coordinator_headers, safe)
    _, before = _generated(db, reservation)
    ids = {t.plan_key: t.id for t in before}
    first_start = min(t.scheduled_start for t in before)

    same = _apply(client, reservation, facility_coordinator_headers, safe)
    assert same.status_code == 200, same.text
    assert same.json()["result"].get("tasks_created", 0) == 0
    assert same.json()["result"]["tasks_unchanged"] == len(before)

    # A week later: the same weekdays, so necropsies stay on working days.
    later = (date.fromisoformat(safe) + timedelta(days=7)).isoformat()
    moved = _apply(client, reservation, facility_coordinator_headers, later)
    assert moved.status_code == 200, moved.text
    assert moved.json()["result"]["tasks_moved"] == len(before)
    db.expire_all()
    _, after = _generated(db, reservation)
    assert {t.plan_key: t.id for t in after} == ids, "the same tasks, moved"
    assert min(t.scheduled_start for t in after) == first_start + timedelta(days=7)


def test_completed_tasks_and_hand_made_schedules_are_left_alone(
    client,
    db,
    seeded_company,
    reservation,
    task_types,
    facility_coordinator_headers,
    approver_headers,
):
    from datetime import time

    from api.v1.facility.models import FacilityScheduleDetail, SchedulePattern

    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    _apply(client, reservation, facility_coordinator_headers, safe)
    _, tasks = _generated(db, reservation)
    done = tasks[0]
    done.is_completed = True
    start = done.scheduled_start
    manual = FacilityScheduleDetail(
        company_id=seeded_company.id,
        reservation_id=reservation.id,
        task_type_id=task_types["Animal care"].id,
        schedule_pattern=SchedulePattern.single,
        start_date=date(2031, 11, 25),
        start_time=time(9, 0),
    )
    db.add(manual)
    db.commit()

    later = (date.fromisoformat(safe) + timedelta(days=7)).isoformat()
    resp = _apply(client, reservation, facility_coordinator_headers, later)
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["kept_completed"] == 1
    db.expire_all()
    db.refresh(done)
    assert done.scheduled_start == start, "a completed task is never moved"
    assert db.get(FacilityScheduleDetail, manual.id) is not None


def test_necropsy_on_a_weekend_needs_a_reason(
    client, db, reservation, task_types, facility_coordinator_headers, approver_headers
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, p = _safe_first_dose(client, reservation, facility_coordinator_headers)
    # Shift by one day at a time until a necropsy lands on a weekend.
    first = date.fromisoformat(safe)
    for i in range(1, 7):
        candidate = (first + timedelta(days=i)).isoformat()
        p = _preview(client, reservation, facility_coordinator_headers, candidate)
        if p["necropsy"]["offdays"]:
            break
    else:
        pytest.skip("no first dose in the week puts a necropsy on a weekend")
    assert p["necropsy"]["offdays"][0]["why"] == "weekend"
    refused = _apply(client, reservation, facility_coordinator_headers, candidate)
    assert refused.status_code == 422
    assert "working days" in refused.json()["details"]["fields"]["necropsy_reason"]

    ok = _apply(
        client,
        reservation,
        facility_coordinator_headers,
        candidate,
        necropsy_reason="Sponsor asked for this date; weekend team booked.",
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["plan"]["necropsy_exception"]["reason"].startswith("Sponsor asked")


def test_a_holiday_counts_as_a_non_working_day(
    client,
    reservation,
    task_types,
    facility_coordinator_headers,
    facility_manager_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, p = _safe_first_dose(client, reservation, facility_coordinator_headers)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    necropsy_day = next(t["date"] for t in p["tasks"] if t["kind"] == "terminal")
    made = client.post(
        "/facility/planner/holidays",
        json={"day": necropsy_day, "name": "Facility closure"},
        headers=facility_manager_headers,
    )
    assert made.status_code == 201, made.text
    try:
        p = _preview(client, reservation, facility_coordinator_headers, safe)
        assert p["necropsy"]["offdays"][0]["why"] == "holiday (Facility closure)"
    finally:
        client.post(
            "/facility/planner/holidays/bulk-delete",
            json={"ids": [made.json()["id"]]},
            headers=facility_manager_headers,
        )


def test_apply_refusals(
    client, db, reservation, task_types, facility_coordinator_headers, approver_headers
):
    client.post(
        _url(reservation, "/design/upload"),
        files={"file": ("design.html", DESIGN, "text/html")},
        headers=facility_coordinator_headers,
    )
    not_approved = _apply(
        client, reservation, facility_coordinator_headers, "2031-12-01"
    )
    assert not_approved.status_code == 409
    assert "Approve the study model" in not_approved.json()["message"]

    version = _approved(
        client, reservation, facility_coordinator_headers, approver_headers
    )
    stale = _apply(
        client,
        reservation,
        facility_coordinator_headers,
        "2031-12-01",
        analysis_version=version - 1,
    )
    assert stale.status_code == 409 and "changed meanwhile" in stale.json()["message"]

    outside = _apply(client, reservation, facility_coordinator_headers, "2032-07-26")
    assert outside.status_code == 409, outside.text
    assert "reservation is from" in outside.json()["message"]
    # It says what to do: here, which first doses fit.
    assert "Choose a first dose" in outside.json()["message"]


def test_planning_needs_the_plan_right(client, reservation, facility_user_headers):
    resp = client.post(
        _url(reservation, "/preview"),
        json={"first_dose": "2031-12-01"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 403


# ── Configuration ───────────────────────────────────────────────────────────


def test_kinds_of_work_suggest_and_save(
    client,
    db,
    seeded_company,
    task_types,
    facility_manager_headers,
    facility_coordinator_headers,
):
    kinds = client.get(
        "/facility/planner/work-kinds", headers=facility_coordinator_headers
    ).json()
    dosing = next(k for k in kinds if k["skill"] == "Blood collection")
    assert (
        dosing["task_type_id"] == str(task_types["Blood collection"].id)
        and dosing["suggested"]
    )

    other = _make_task_type(db, seeded_company)
    denied = client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Blood collection", "task_type_id": str(other.id)},
        headers=facility_coordinator_headers,
    )
    assert denied.status_code == 403
    saved = client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Blood collection", "task_type_id": str(other.id)},
        headers=facility_manager_headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["task_type_id"] == str(other.id) and saved.json()["saved"]

    other.is_active = False
    db.commit()
    inactive = client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Blood collection", "task_type_id": str(other.id)},
        headers=facility_manager_headers,
    )
    assert inactive.status_code == 422
    # Leave the company's mapping as the suggestion again for the other tests.
    client.put(
        "/facility/planner/work-kinds",
        json={
            "skill": "Blood collection",
            "task_type_id": str(task_types["Blood collection"].id),
        },
        headers=facility_manager_headers,
    )


def test_holidays_crud(client, facility_manager_headers, facility_coordinator_headers):
    day = "2031-07-04"
    made = client.post(
        "/facility/planner/holidays",
        json={"day": day, "name": "  Independence   Day "},
        headers=facility_manager_headers,
    )
    assert made.status_code == 201, made.text
    assert made.json()["name"] == "Independence Day"
    twice = client.post(
        "/facility/planner/holidays",
        json={"day": day, "name": "Again"},
        headers=facility_manager_headers,
    )
    assert twice.status_code == 422
    assert (
        "already a holiday (Independence Day)"
        in twice.json()["details"]["fields"]["day"]
    )
    blank = client.post(
        "/facility/planner/holidays",
        json={"day": "2031-07-05", "name": "  "},
        headers=facility_manager_headers,
    )
    assert blank.status_code == 422
    denied = client.post(
        "/facility/planner/holidays",
        json={"day": "2031-07-06", "name": "X"},
        headers=facility_coordinator_headers,
    )
    assert denied.status_code == 403
    renamed = client.patch(
        f"/facility/planner/holidays/{made.json()['id']}",
        json={"name": "Fourth of July"},
        headers=facility_manager_headers,
    )
    assert renamed.json()["name"] == "Fourth of July"
    gone = client.post(
        "/facility/planner/holidays/bulk-delete",
        json={"ids": [made.json()["id"]]},
        headers=facility_manager_headers,
    )
    assert gone.json() == {"deleted": 1}


# ── Moving single tasks by hand; dosing in waves ────────────────────────────


def test_a_task_moved_by_hand_keeps_its_id(
    client, db, reservation, task_types, facility_coordinator_headers, approver_headers
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    _apply(client, reservation, facility_coordinator_headers, safe)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    task = next(t for t in p["tasks"] if t["skill"] and t["kind"] == "procedure")
    moves = {task["uid"]: {"days": 1, "minutes": 30}}

    moved = _preview(
        client,
        reservation,
        facility_coordinator_headers,
        safe,
        settings={"moves": moves},
    )
    after = next(t for t in moved["tasks"] if t["uid"] == task["uid"])
    assert (
        after["date"]
        == (date.fromisoformat(task["date"]) + timedelta(days=1)).isoformat()
    )
    assert after["moved"]

    resp = _apply(
        client,
        reservation,
        facility_coordinator_headers,
        safe,
        settings={"moves": moves},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["tasks_moved"] == 1
    assert resp.json()["plan"]["settings"]["moves"] == moves

    too_far = client.post(
        _url(reservation, "/preview"),
        json={"first_dose": safe, "settings": {"moves": {task["uid"]: {"days": 400}}}},
        headers=facility_coordinator_headers,
    )
    assert too_far.status_code == 422


def test_dosing_in_waves(
    client, db, reservation, task_types, facility_coordinator_headers, approver_headers
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    suggested = client.post(
        _url(reservation, "/waves/suggest"),
        json={"per_wave": 8, "start": "2031-12-01"},
        headers=facility_coordinator_headers,
    )
    assert suggested.status_code == 200, suggested.text
    waves = suggested.json()["waves"]
    assert len(waves) > 1 and suggested.json()["summary"]["waves"]

    p = _preview(client, reservation, facility_coordinator_headers, None, waves=waves)
    assert p["waves"]["waves"] and p["first_dose"] == min(
        w["first_dose"] for w in waves
    )
    assert all(t["uid"].startswith("w") for t in p["tasks"] if t["skill"])

    resp = _apply(client, reservation, facility_coordinator_headers, None, waves=waves)
    assert resp.status_code == 200, resp.text
    assert resp.json()["plan"]["settings"]["waves"] == waves

    neither = client.post(
        _url(reservation, "/preview"), json={}, headers=facility_coordinator_headers
    )
    assert neither.status_code == 422
    assert (
        neither.json()["details"]["fields"]["first_dose"] == "First dose is required."
    )


# ── Rooms and staff (phase 3) ───────────────────────────────────────────────


def _attendees(db, reservation):
    from api.v1.calendar.models import CalendarAttendee
    from api.v1.facility.models import FacilityTask

    out = {}
    for t in db.query(FacilityTask).filter(
        FacilityTask.reservation_id == reservation.id, FacilityTask.plan_key.isnot(None)
    ):
        out[t.plan_key] = {
            a.user_id: a.status.value
            for a in db.query(CalendarAttendee).filter(
                CalendarAttendee.event_id == t.calendar_event_id
            )
        }
    return out


def test_rooms_and_trained_people_are_booked(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    st = p["staffing"]
    assert st["species"].startswith("Rat ")
    assert st["slot_counts"]["ok"] > 0
    assert all(e["rooms"] for e in st["events"]), "every task has a room"
    assert st["workload"], "hours per person"

    resp = _apply(client, reservation, facility_coordinator_headers, safe)
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["people_added"] > 0
    ours = {u.id for u in trained_people}
    booked = _attendees(db, reservation)
    assert any(set(a) & ours for a in booked.values())
    assert all(set(a) <= ours for a in booked.values())

    again = _apply(client, reservation, facility_coordinator_headers, safe)
    assert again.status_code == 200, again.text
    assert again.json()["result"].get("people_added", 0) == 0, "the same people stay on"
    db.expire_all()
    assert _attendees(db, reservation) == booked


def test_a_decline_takes_the_person_off_that_task(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    from api.v1.calendar.models import AttendeeStatus, CalendarAttendee
    from api.v1.facility.models import FacilityTask

    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    _apply(client, reservation, facility_coordinator_headers, safe)
    key, people = next((k, a) for k, a in _attendees(db, reservation).items() if a)
    who = next(iter(people))
    task = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.reservation_id == reservation.id, FacilityTask.plan_key == key
        )
        .one()
    )
    row = (
        db.query(CalendarAttendee)
        .filter(
            CalendarAttendee.event_id == task.calendar_event_id,
            CalendarAttendee.user_id == who,
        )
        .one()
    )
    row.status = AttendeeStatus.declined
    db.commit()

    p = _preview(client, reservation, facility_coordinator_headers, safe)
    ev = next(e for e in p["staffing"]["events"] if e["key"] == key)
    assert str(who) not in {s["user_id"] for s in ev["slots"] if s["status"] == "ok"}
    _apply(client, reservation, facility_coordinator_headers, safe)
    db.expire_all()
    assert _attendees(db, reservation)[key][who] == "declined", (
        "the decline stays on record"
    )


def test_a_person_chosen_by_hand_sticks(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    ev = next(e for e in p["staffing"]["events"] if e["slots"])
    slot = ev["slots"][0]
    choices = client.post(
        _url(reservation, "/candidates"),
        json={"first_dose": safe, "event_key": ev["key"], "role": slot["role"]},
        headers=facility_coordinator_headers,
    )
    assert choices.status_code == 200, choices.text
    other = next(
        c
        for c in choices.json()
        if c["user_id"] != slot["user_id"] and c["status"] == "ok"
    )
    pins = {"staff": {slot["key"]: other["user_id"]}, "rooms": {}}

    pinned = _preview(
        client, reservation, facility_coordinator_headers, safe, pins=pins
    )
    s2 = next(
        s
        for e in pinned["staffing"]["events"]
        for s in e["slots"]
        if s["key"] == slot["key"]
    )
    assert s2["user_id"] == other["user_id"] and s2["pinned"]

    resp = _apply(client, reservation, facility_coordinator_headers, safe, pins=pins)
    assert resp.status_code == 200, resp.text
    # Saved: the next preview without pins keeps the choice.
    later = _preview(client, reservation, facility_coordinator_headers, safe)
    assert later["pins"]["staff"] == pins["staff"]


def test_a_room_that_cannot_host_the_task_blocks_applying(
    client,
    db,
    seeded_company,
    reservation,
    task_types,
    facility_coordinator_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    p = _preview(client, reservation, facility_coordinator_headers, safe)
    ev = next(e for e in p["staffing"]["events"] if e["kind"] == "procedure")
    from api.v1.facility.planner.models import FacilityRoomTaskType

    from ..conftest import _make_training_skill

    office = _make_room(db, seeded_company, name=f"Office {reservation.id.hex[:6]}")
    # Its only rule is for other work, so nothing the study does may go there.
    paperwork = _make_task_type(
        db,
        seeded_company,
        skill=_make_training_skill(
            db, seeded_company, name=f"Paperwork {reservation.id.hex[:6]}"
        ),
    )
    db.add(
        FacilityRoomTaskType(
            company_id=seeded_company.id, room_id=office.id, task_type_id=paperwork.id
        )
    )
    db.commit()
    pins = {"staff": {}, "rooms": {ev["key"]: str(office.id)}}
    p = _preview(client, reservation, facility_coordinator_headers, safe, pins=pins)
    assert any(
        b["code"] == "staffing" and "can't be used" in b["message"]
        for b in p["blockers"]
    )
    assert p["can_apply"] is False
    refused = _apply(client, reservation, facility_coordinator_headers, safe, pins=pins)
    assert refused.status_code == 409

    # A room with no Room Rules may be used for anything.
    spare = _make_room(db, seeded_company, name=f"Spare {reservation.id.hex[:6]}")
    free = _preview(
        client,
        reservation,
        facility_coordinator_headers,
        safe,
        pins={"staff": {}, "rooms": {ev["key"]: str(spare.id)}},
    )
    assert not any(
        b["code"] == "staffing" and "can't be used" in b["message"]
        for b in free["blockers"]
    )


def test_planner_settings_and_room_rules(
    client,
    db,
    seeded_company,
    task_types,
    facility_manager_headers,
    facility_coordinator_headers,
):
    got = client.get(
        "/facility/planner/settings", headers=facility_coordinator_headers
    ).json()
    assert got["room_turnaround_days"] == 3 and got["fairness"] == "normal"
    bad = client.put(
        "/facility/planner/settings",
        json={"animals_per_prosector": 0},
        headers=facility_manager_headers,
    )
    assert bad.status_code == 422
    assert "1 to 100" in bad.json()["details"]["fields"]["animals_per_prosector"]
    assert (
        client.put(
            "/facility/planner/settings",
            json={"fairness": "high"},
            headers=facility_coordinator_headers,
        ).status_code
        == 403
    )
    ok = client.put(
        "/facility/planner/settings",
        json={"fairness": "high", "dose_time": "8:30"},
        headers=facility_manager_headers,
    )
    assert ok.json()["fairness"] == "high" and ok.json()["dose_time"] == "08:30"
    client.put(
        "/facility/planner/settings",
        json={"fairness": "normal", "dose_time": "09:00"},
        headers=facility_manager_headers,
    )

    room = _make_room(db, seeded_company)
    made = client.post(
        "/facility/planner/room-rules",
        json={
            "room_id": str(room.id),
            "task_type_ids": [
                str(task_types["Formulation"].id),
                str(task_types["Necropsy"].id),
            ],
        },
        headers=facility_manager_headers,
    )
    assert made.status_code == 201, made.text
    assert {r["room_id"] for r in made.json()} == {str(room.id)}
    assert len(made.json()) == 2
    again = client.post(
        "/facility/planner/room-rules",
        json={
            "room_id": str(room.id),
            "task_type_ids": [str(task_types["Formulation"].id)],
        },
        headers=facility_manager_headers,
    )
    assert again.status_code == 201 and again.json() == [], "already allowed"
    bad = client.post(
        "/facility/planner/room-rules",
        json={
            "room_id": str(seeded_company.id),
            "task_type_ids": [str(task_types["Formulation"].id)],
        },
        headers=facility_manager_headers,
    )
    assert bad.status_code == 422 and "room_id" in bad.json()["details"]["fields"]
    # Edit: the room's rules become exactly the ones sent.
    edited = client.put(
        f"/facility/planner/room-rules/rooms/{room.id}",
        json={
            "task_type_ids": [
                str(task_types["Necropsy"].id),
                str(task_types["Animal care"].id),
            ]
        },
        headers=facility_manager_headers,
    )
    assert edited.status_code == 200, edited.text
    assert {r["task_type_id"] for r in edited.json()} == {
        str(task_types["Necropsy"].id),
        str(task_types["Animal care"].id),
    }
    assert (
        client.put(
            f"/facility/planner/room-rules/rooms/{room.id}",
            json={"task_type_ids": []},
            headers=facility_coordinator_headers,
        ).status_code
        == 403
    )
    cleared = client.put(
        f"/facility/planner/room-rules/rooms/{room.id}",
        json={"task_type_ids": []},
        headers=facility_manager_headers,
    )
    assert cleared.json() == [], "no rules: the room takes any work"
    assert (
        client.put(
            f"/facility/planner/room-rules/rooms/{seeded_company.id}",
            json={"task_type_ids": []},
            headers=facility_manager_headers,
        ).status_code
        == 404
    )
    made = client.post(
        "/facility/planner/room-rules",
        json={
            "room_id": str(room.id),
            "task_type_ids": [str(task_types["Formulation"].id)],
        },
        headers=facility_manager_headers,
    )
    gone = client.post(
        "/facility/planner/room-rules/bulk-delete",
        json={"ids": [made.json()[0]["id"]]},
        headers=facility_manager_headers,
    )
    assert gone.json() == {"deleted": 1}


def test_suggested_first_doses_fit_the_reservation():
    from api.v1.facility.planner.apply import safe_first_doses

    first = date(2031, 3, 3)  # a Monday
    tasks = [
        {"date": "2031-02-24", "kind": "arrival"},  # 7 days before
        {"date": "2031-03-31", "kind": "terminal"},  # day 29, a Monday
    ]
    free = safe_first_doses(tasks, first, {})
    assert free["dates"][0] == "2031-03-03" and free["fits_reservation"] is None

    window = (date(2031, 3, 10), date(2031, 5, 1))
    fitted = safe_first_doses(tasks, first, {}, window)
    assert fitted["fits_reservation"] is True
    # Animals arrive on or after check-in: the first dose is a week later.
    assert all(d >= "2031-03-17" for d in fitted["dates"])
    assert all(
        date.fromisoformat(d) + timedelta(days=28) <= window[1] for d in fitted["dates"]
    )

    tight = safe_first_doses(tasks, first, {}, (date(2031, 3, 1), date(2031, 3, 20)))
    assert tight["fits_reservation"] is False and tight["dates"], (
        "working days still offered"
    )


def test_milestones_dont_count_toward_the_reservation():
    from api.v1.facility.planner.apply import on_site, safe_first_doses

    first = date(2031, 3, 4)  # a Tuesday
    tasks = [
        {"date": "2031-02-25", "kind": "arrival"},
        {"date": "2031-04-01", "kind": "terminal"},
        {"date": "2031-06-24", "kind": "milestone"},  # the draft report's due date
    ]
    assert [t["kind"] for t in on_site(tasks)] == ["arrival", "terminal"]
    fitted = safe_first_doses(tasks, first, {}, (date(2031, 2, 25), date(2031, 4, 1)))
    assert fitted["fits_reservation"] is True and fitted["dates"] == ["2031-03-04"]

    none = safe_first_doses(tasks, first, {}, (date(2031, 2, 26), date(2031, 4, 1)))
    assert none["fits_reservation"] is False
    # The first working-day dose whose animals arrive after check-in, and the
    # check-out it needs.
    assert none["dates"][0] == "2031-03-05" and none["extend_to"] == "2031-04-02"


@pytest.mark.usefixtures("configured")
def test_schedule_lines_show_the_people_on_their_occurrences(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    assert (
        _apply(client, reservation, facility_coordinator_headers, safe).status_code
        == 200
    )
    rows = client.get(
        f"/facility/reservations/{reservation.id}/schedule-details",
        headers=facility_coordinator_headers,
    ).json()
    planned = [r for r in rows if r["plan_id"]]
    assert planned and all(r["personnel_links"] == [] for r in planned)
    ours = {str(u.id) for u in trained_people}
    people = [p for r in planned for p in r["occurrence_people"]]
    assert any(
        p["user_id"] in ours and p["occurrences"] >= 1 and p["name"] for p in people
    )
