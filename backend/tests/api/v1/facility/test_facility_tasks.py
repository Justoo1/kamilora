"""Facility Task model & personnel-to-task event generation (ERP-510)."""

import uuid

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_species,
    _make_training_skill,
)


def _task_type_payload(db, company, *, skill_name=None, **overrides):
    """A task type is created against an HR training skill, never a free-text
    name — the skill is HR's, so the test has to make one first. Skill names are
    unique per company, so each call mints a fresh one unless the test asserts
    on a specific name."""
    skill = _make_training_skill(
        db, company, name=skill_name or f"Skill {uuid.uuid4().hex[:6]}"
    )
    payload = {"skill_id": str(skill.id), "default_duration_minutes": 30}
    payload.update(overrides)
    return payload


def test_task_type_crud_happy_path(
    client, db, seeded_company, facility_manager_headers
):
    resp = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company, skill_name="Blood Draw"),
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["skill_name"] == "Blood Draw"
    task_type_id = resp.json()["id"]

    resp = client.get(
        f"/facility/task-types/{task_type_id}", headers=facility_manager_headers
    )
    assert resp.status_code == 200, resp.text

    resp = client.put(
        f"/facility/task-types/{task_type_id}",
        json={"default_duration_minutes": 45},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["default_duration_minutes"] == 45
    # The skill (and therefore the name) survives an update untouched — a task
    # type's underlying skill is fixed at creation.
    assert resp.json()["skill_name"] == "Blood Draw"


def test_task_type_skill_can_change_until_it_is_in_use(
    client, db, seeded_company, facility_manager_headers, facility_coordinator_headers
):
    """QA: the Training Skill was locked even on a brand-new task type. It may
    change while nothing references the row; once a task does, its name is
    baked into that task's history, so the change is refused with a reason."""
    created = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company),
        headers=facility_manager_headers,
    ).json()
    assert created["in_use"] is False
    other_skill = _make_training_skill(
        db, seeded_company, name=f"Skill {uuid.uuid4().hex[:6]}"
    )

    resp = client.put(
        f"/facility/task-types/{created['id']}",
        json={"skill_id": str(other_skill.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["skill_id"] == str(other_skill.id)
    assert resp.json()["skill_name"] == other_skill.name

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    task = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": created["id"],
            "room_id": str(room.id),
            "scheduled_start": "2026-06-01T09:00:00Z",
            "scheduled_end": "2026-06-01T09:30:00Z",
        },
        headers=facility_coordinator_headers,
    )
    assert task.status_code == 201, task.text

    fetched = client.get(
        f"/facility/task-types/{created['id']}", headers=facility_manager_headers
    ).json()
    assert fetched["in_use"] is True

    third_skill = _make_training_skill(
        db, seeded_company, name=f"Skill {uuid.uuid4().hex[:6]}"
    )
    resp = client.put(
        f"/facility/task-types/{created['id']}",
        json={"skill_id": str(third_skill.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "in use" in resp.text
    # The duration stays editable on an in-use task type.
    resp = client.put(
        f"/facility/task-types/{created['id']}",
        json={"skill_id": str(other_skill.id), "default_duration_minutes": 50},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["default_duration_minutes"] == 50


def test_task_type_skill_change_rejects_a_skill_already_taken(
    client, db, seeded_company, facility_manager_headers
):
    first = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company),
        headers=facility_manager_headers,
    ).json()
    second = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company),
        headers=facility_manager_headers,
    ).json()

    resp = client.put(
        f"/facility/task-types/{second['id']}",
        json={"skill_id": first["skill_id"]},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 409, resp.text


def test_create_task_type_rejects_second_overlay_for_same_skill(
    client, db, seeded_company, facility_manager_headers
):
    """One overlay row per skill per company — the whole point of the table."""
    payload = _task_type_payload(db, seeded_company)

    first = client.post(
        "/facility/task-types", json=payload, headers=facility_manager_headers
    )
    assert first.status_code == 201, first.text

    second = client.post(
        "/facility/task-types", json=payload, headers=facility_manager_headers
    )
    assert second.status_code == 409, second.text


def test_create_task_type_404_for_cross_company_skill(
    client, db, seeded_company, fresh_company, facility_manager_headers
):
    other_skill = _make_training_skill(db, fresh_company)

    resp = client.post(
        "/facility/task-types",
        json={"skill_id": str(other_skill.id), "default_duration_minutes": 30},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 404, resp.text


def test_skills_dropdown_is_facility_readable_and_company_scoped(
    client, db, seeded_company, fresh_company, facility_user_headers
):
    """`facility:read` is enough — a Facility User holds no HR permission, so
    this must not route through HR's `require_training_config_read` endpoints."""
    mine = _make_training_skill(db, seeded_company, name="Dropdown Skill")
    theirs = _make_training_skill(db, fresh_company, name="Other Tenant Skill")

    resp = client.get("/facility/skills", headers=facility_user_headers)
    assert resp.status_code == 200, resp.text
    ids = {row["id"] for row in resp.json()}
    assert str(mine.id) in ids
    assert str(theirs.id) not in ids

    resp = client.get("/facility/skills?q=Dropdown", headers=facility_user_headers)
    assert resp.status_code == 200, resp.text
    assert [row["name"] for row in resp.json()] == ["Dropdown Skill"]


def test_species_dropdown_is_facility_readable_and_company_scoped(
    client, db, seeded_company, fresh_company, facility_user_headers
):
    mine = _make_species(db, seeded_company, name="Dropdown Ferret")
    theirs = _make_species(db, fresh_company, name="Other Tenant Ferret")

    resp = client.get("/facility/species?q=Dropdown", headers=facility_user_headers)
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert [row["id"] for row in rows] == [str(mine.id)]
    assert str(theirs.id) not in {row["id"] for row in rows}


def test_create_task_produces_linked_calendar_event(
    client, db, seeded_company, facility_coordinator_headers, facility_manager_headers
):
    partner = _make_partner(db, seeded_company, name="Acme Labs")
    room = _make_room(db, seeded_company, name="Vivarium 3")
    reservation = _make_reservation(db, seeded_company, partner, study_number="STU-001")
    _make_reservation_line(db, seeded_company, reservation, room)

    task_type_resp = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company, skill_name="Dosing"),
        headers=facility_manager_headers,
    )
    task_type_id = task_type_resp.json()["id"]

    resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": task_type_id,
            "room_id": str(room.id),
            "scheduled_start": "2026-06-01T09:00:00Z",
            "scheduled_end": "2026-06-01T09:30:00Z",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]
    calendar_event_id = resp.json()["calendar_event_id"]
    assert calendar_event_id is not None

    from api.v1.calendar.models import CalendarEvent

    event = (
        db.query(CalendarEvent).filter(CalendarEvent.id == calendar_event_id).first()
    )
    assert event is not None
    assert event.res_model == "facility_task"
    assert str(event.res_id) == task_id
    assert event.all_day is False
    assert "Dosing" in event.title
    assert "Vivarium 3" in event.title
    assert "STU-001" in (event.description or "")


def test_get_task(
    client, db, seeded_company, facility_coordinator_headers, facility_manager_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    task_type_resp = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company),
        headers=facility_manager_headers,
    )
    create_resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": task_type_resp.json()["id"],
            "room_id": str(room.id),
            "scheduled_start": "2026-06-01T09:00:00Z",
            "scheduled_end": "2026-06-01T09:30:00Z",
        },
        headers=facility_coordinator_headers,
    )
    task_id = create_resp.json()["id"]

    resp = client.get(
        f"/facility/tasks/{task_id}", headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["room_id"] == str(room.id)


def test_create_task_404_for_cross_company_room(
    client,
    db,
    seeded_company,
    fresh_company,
    facility_coordinator_headers,
    facility_manager_headers,
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    other_room = _make_room(db, fresh_company)
    task_type_resp = client.post(
        "/facility/task-types",
        json=_task_type_payload(db, seeded_company),
        headers=facility_manager_headers,
    )

    resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": task_type_resp.json()["id"],
            "room_id": str(other_room.id),
            "scheduled_start": "2026-06-01T09:00:00Z",
            "scheduled_end": "2026-06-01T09:30:00Z",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text
