"""Skill / competency matching — the `skill_mismatch` gate (legacy Odoo's
"Non-Skilled Task?" checkbox, rebuilt against HR's HandsOnRecord data).

The structural claim under test throughout: `skill_mismatch` is NOT a timing
conflict. `force` / `allow_overtime` bypass leave and calendar conflicts; they
must never bypass this one. The only legitimate escapes are assigning someone
certified, or flagging the work `is_non_skilled`.
"""

import uuid
from datetime import date, datetime

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_species,
    _make_task_type,
    _make_training_skill,
)
from .test_schedule_details import _make_user

SKILL_DAY = date(2026, 11, 2)  # a Monday, clear of the other facility tests' days


def _iso(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute).isoformat() + "Z"


def _employee_for(db, company, user):
    """The Employee row HR's competency lookup joins through
    (get_missing_competencies matches on Employee.user_id)."""
    from api.v1.hr.models import Employee, EmploymentType

    existing = (
        db.query(Employee)
        .filter(Employee.company_id == company.id, Employee.user_id == user.id)
        .first()
    )
    if existing is not None:
        return existing
    employee = Employee(
        company_id=company.id,
        first_name="Tech",
        last_name=uuid.uuid4().hex[:6],
        employment_type=EmploymentType.full_time,
        user_id=user.id,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _certify(db, company, user, skill, species, *, state=None):
    """An approved hands-on record on the Perform track — what clears a user to
    do a task. `state` overrides it (e.g. `submitted`, to prove a pending
    record does not count)."""
    from api.v1.hr.models import ApprovalState, HandsOnRecord

    employee = _employee_for(db, company, user)
    db.add(
        HandsOnRecord(
            company_id=company.id,
            employee_id=employee.id,
            skill_id=skill.id,
            species_id=species.id,
            state_perform=state or ApprovalState.approved,
        )
    )
    db.commit()


def _approve_leave(db, company, user, *, start, end):
    """Approved leave for `user`. Deliberately not test_task_assignment's
    version of this helper: that one always inserts a fresh Employee, which
    collides with uq_employee_user_id once _certify has already created one
    for the same user."""
    from api.v1.hr.models import EmployeeLeave, LeaveStatus

    employee = _employee_for(db, company, user)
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


def _setup(db, company, *, with_species=True, day=SKILL_DAY):
    """A reservation (with a species, unless suppressed), one room line, and a
    task type overlaying a fresh HR skill."""
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    species = _make_species(db, company) if with_species else None
    reservation = _make_reservation(
        db,
        company,
        partner,
        checkin_date=day,
        checkout_date=day,
        species_id=species.id if species else None,
    )
    _make_reservation_line(db, company, reservation, room)
    skill = _make_training_skill(db, company)
    task_type = _make_task_type(db, company, skill=skill)
    return reservation, room, species, skill, task_type


def _schedule_detail_payload(task_type_id, user_id, **overrides):
    payload = {
        "task_type_id": str(task_type_id),
        # Non-custom patterns require an explicit in-range start_date;
        # _setup books a single-day stay on SKILL_DAY.
        "start_date": SKILL_DAY.isoformat(),
        "start_time": "09:00:00",
        "personnel_links": [{"user_id": str(user_id), "is_primary": True}],
    }
    payload.update(overrides)
    return payload


# ── create_schedule_detail ─────────────────────────────────────────────────


def test_create_schedule_detail_rejects_uncertified_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _room, species, skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    _employee_for(db, seeded_company, user)  # employed, but not certified

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    body = resp.json()
    assert body["code"] == "skill_mismatch"
    # The structured payload lands under "details" — core.exception_handlers
    # passes everything beyond code/message through there.
    conflict = body["details"]["conflicts"][0]
    assert conflict["user_id"] == str(user.id)
    assert conflict["skill_id"] == str(skill.id)
    assert conflict["skill_name"] == skill.name
    assert conflict["species_id"] == str(species.id)
    assert conflict["species_name"] == species.name
    assert conflict["user_email"]


def test_create_schedule_detail_allows_certified_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _room, species, skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    _certify(db, seeded_company, user, skill, species)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["is_non_skilled"] is False


def test_create_schedule_detail_non_skilled_waives_the_check(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _room, _species, _skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, is_non_skilled=True),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["is_non_skilled"] is True


def test_create_schedule_detail_without_species_skips_the_check(
    client, db, seeded_company, facility_coordinator_headers
):
    """HandsOnRecord.species_id is NOT NULL, so a reservation with no species
    has nothing to match against — the gate must no-op, not block everyone."""
    reservation, _room, _species, _skill, task_type = _setup(
        db, seeded_company, with_species=False
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text


def test_pending_handson_record_does_not_certify(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.hr.models import ApprovalState

    reservation, _room, species, skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    _certify(db, seeded_company, user, skill, species, state=ApprovalState.submitted)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_certification_for_a_different_species_does_not_transfer(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _room, _species, skill, task_type = _setup(db, seeded_company)
    other_species = _make_species(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    _certify(db, seeded_company, user, skill, other_species)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_allow_overtime_does_not_bypass_skill_mismatch(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _room, _species, _skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, allow_overtime=True),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_materialized_tasks_inherit_is_non_skilled(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import FacilityTask

    reservation, _room, _species, _skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)
    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(task_type.id, user.id, is_non_skilled=True),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    tasks = (
        db.query(FacilityTask)
        .filter(FacilityTask.schedule_detail_id == resp.json()["id"])
        .all()
    )
    assert tasks
    assert all(task.is_non_skilled for task in tasks)


# ── assign_task_personnel ──────────────────────────────────────────────────


def _standalone_task(client, db, company, headers, *, hour, **task_overrides):
    reservation, room, species, skill, task_type = _setup(db, company)
    payload = {
        "reservation_id": str(reservation.id),
        "task_type_id": str(task_type.id),
        "room_id": str(room.id),
        "scheduled_start": _iso(SKILL_DAY, hour),
        "scheduled_end": _iso(SKILL_DAY, hour, 30),
    }
    payload.update(task_overrides)
    resp = client.post("/facility/tasks", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json(), reservation, species, skill


def test_assign_task_rejects_uncertified_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _species, _skill = _standalone_task(
        client, db, seeded_company, facility_coordinator_headers, hour=9
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_assign_task_force_does_not_bypass_skill_mismatch(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _species, _skill = _standalone_task(
        client, db, seeded_company, facility_coordinator_headers, hour=10
    )
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign?force=true",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_assign_task_force_bypasses_leave_but_not_skill_when_both_apply(
    client, db, seeded_company, facility_coordinator_headers
):
    """The two-conflict case that pins the design down: with `force`, the leave
    conflict is knowingly accepted, and what still comes back is the skill
    mismatch — not a `leave_conflict`."""
    task, _reservation, _species, _skill = _standalone_task(
        client, db, seeded_company, facility_coordinator_headers, hour=11
    )
    user = _make_user(client, db, seeded_company)
    _approve_leave(db, seeded_company, user, start=SKILL_DAY, end=SKILL_DAY)

    # Without force, the timing conflict is what blocks first.
    plain = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert plain.status_code == 409, plain.text
    assert plain.json()["code"] == "leave_conflict"

    # With force, leave is bypassed — and the non-overridable gate remains.
    forced = client.post(
        f"/facility/tasks/{task['id']}/assign?force=true",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert forced.status_code == 409, forced.text
    assert forced.json()["code"] == "skill_mismatch"


def test_assign_task_force_bypasses_leave_when_assignee_is_certified(
    client, db, seeded_company, facility_coordinator_headers
):
    """The control for the test above: `force` still works as it always did on
    a pure timing conflict."""
    task, _reservation, species, skill = _standalone_task(
        client, db, seeded_company, facility_coordinator_headers, hour=12
    )
    user = _make_user(client, db, seeded_company)
    _certify(db, seeded_company, user, skill, species)
    _approve_leave(db, seeded_company, user, start=SKILL_DAY, end=SKILL_DAY)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign?force=true",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["attendee_user_ids"] == [str(user.id)]


def test_assign_task_allows_certified_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, species, skill = _standalone_task(
        client, db, seeded_company, facility_coordinator_headers, hour=13
    )
    user = _make_user(client, db, seeded_company)
    _certify(db, seeded_company, user, skill, species)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text


def test_assign_non_skilled_task_allows_uncertified_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    task, _reservation, _species, _skill = _standalone_task(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        hour=14,
        is_non_skilled=True,
    )
    assert task["is_non_skilled"] is True
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text


# ── child tasks ────────────────────────────────────────────────────────────


def _setup_child_task(client, db, company, headers, *, hour=9):
    """A child task under a skill-gated schedule detail, staffed by a user
    certified for both the parent and child task types' skills."""
    reservation, _room, species, parent_skill, parent_type = _setup(db, company)
    child_skill = _make_training_skill(db, company)
    child_type = _make_task_type(db, company, skill=child_skill)
    certified = _make_user(client, db, company)
    _certify(db, company, certified, parent_skill, species)
    _certify(db, company, certified, child_skill, species)

    schedule_detail = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(
            parent_type.id, certified.id, start_time=f"{hour:02d}:00:00"
        ),
        headers=headers,
    )
    assert schedule_detail.status_code == 201, schedule_detail.text
    return (
        schedule_detail.json(),
        reservation,
        species,
        child_skill,
        child_type,
        certified,
    )


def test_create_child_task_rejects_uncertified_assignee(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail, _reservation, _species, _child_skill, child_type, _certified = (
        _setup_child_task(client, db, seeded_company, facility_coordinator_headers)
    )
    stranger = _make_user(client, db, seeded_company)

    resp = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(stranger.id)],
            "start_date": SKILL_DAY.isoformat(),
            "start_time": "09:00:00",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_assign_child_task_rejects_uncertified_assignee_even_with_force(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail, _reservation, _species, _child_skill, child_type, certified = (
        _setup_child_task(
            client, db, seeded_company, facility_coordinator_headers, hour=10
        )
    )
    child_task = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(certified.id)],
            "start_date": SKILL_DAY.isoformat(),
            "start_time": "10:00:00",
            # `certified` is now a real attendee on the parent occurrence's
            # event at this same time (personnel_links are attached at
            # generation time) — allow_overtime acknowledges the
            # deliberate overlap.
            "allow_overtime": True,
        },
        headers=facility_coordinator_headers,
    )
    assert child_task.status_code == 201, child_task.text
    stranger = _make_user(client, db, seeded_company)

    plain = client.post(
        f"/facility/child-tasks/{child_task.json()['id']}/assign",
        json={"user_id": str(stranger.id)},
        headers=facility_coordinator_headers,
    )
    assert plain.status_code == 409, plain.text
    assert plain.json()["code"] == "skill_mismatch"

    forced = client.post(
        f"/facility/child-tasks/{child_task.json()['id']}/assign?force=true",
        json={"user_id": str(stranger.id)},
        headers=facility_coordinator_headers,
    )
    assert forced.status_code == 409, forced.text
    assert forced.json()["code"] == "skill_mismatch"


def test_child_task_inherits_non_skilled_from_parent_schedule_detail(
    client, db, seeded_company, facility_coordinator_headers
):
    """Flagging the parent detail non-skilled clears every child task under
    it, for both creation and later assignment — without each child task
    needing its own flag."""
    reservation, _room, _species, _skill, parent_type = _setup(db, seeded_company)
    child_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    schedule_detail = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json=_schedule_detail_payload(parent_type.id, user.id, is_non_skilled=True),
        headers=facility_coordinator_headers,
    )
    assert schedule_detail.status_code == 201, schedule_detail.text

    child_task = client.post(
        f"/facility/schedule-details/{schedule_detail.json()['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(user.id)],
            "start_date": SKILL_DAY.isoformat(),
            "start_time": "09:00:00",
            # `user` is now a real attendee on the parent occurrence's event
            # at this same time (personnel_links are attached at generation
            # time) — allow_overtime acknowledges the deliberate overlap.
            "allow_overtime": True,
        },
        headers=facility_coordinator_headers,
    )
    assert child_task.status_code == 201, child_task.text

    other = _make_user(client, db, seeded_company)
    assign = client.post(
        f"/facility/child-tasks/{child_task.json()['id']}/assign",
        json={"user_id": str(other.id)},
        headers=facility_coordinator_headers,
    )
    assert assign.status_code == 200, assign.text


def test_child_task_own_non_skilled_flag_waives_certification(
    client, db, seeded_company, facility_coordinator_headers
):
    """The parent schedule is NOT waived; ticking "No certification
    required" on the child task itself lets an uncertified person take it,
    at creation and on a later assignment."""
    schedule_detail, _reservation, _species, _child_skill, child_type, _certified = (
        _setup_child_task(
            client, db, seeded_company, facility_coordinator_headers, hour=11
        )
    )
    stranger = _make_user(client, db, seeded_company)

    child_task = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={
            "task_type_id": str(child_type.id),
            "personnel_user_ids": [str(stranger.id)],
            "start_date": SKILL_DAY.isoformat(),
            "start_time": "13:00:00",
            "is_non_skilled": True,
        },
        headers=facility_coordinator_headers,
    )
    assert child_task.status_code == 201, child_task.text
    assert child_task.json()["is_non_skilled"] is True

    another = _make_user(client, db, seeded_company)
    assign = client.post(
        f"/facility/child-tasks/{child_task.json()['id']}/assign",
        json={"user_id": str(another.id)},
        headers=facility_coordinator_headers,
    )
    assert assign.status_code == 200, assign.text


def test_blood_collection_own_non_skilled_flag_waives_certification(
    client, db, seeded_company, facility_coordinator_headers
):
    schedule_detail, _reservation, _species, _child_skill, child_type, _certified = (
        _setup_child_task(
            client, db, seeded_company, facility_coordinator_headers, hour=12
        )
    )
    stranger = _make_user(client, db, seeded_company)
    payload = {
        "kind": "blood_collection",
        "task_type_id": str(child_type.id),
        "personnel_user_ids": [str(stranger.id)],
        "time_point_value": 3,
        "time_point_unit": "hours",
        "relative_to": "after_dose",
        "allow_overtime": True,
    }

    rejected = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json=payload,
        headers=facility_coordinator_headers,
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "skill_mismatch"

    waived = client.post(
        f"/facility/schedule-details/{schedule_detail['id']}/child-tasks",
        json={**payload, "is_non_skilled": True},
        headers=facility_coordinator_headers,
    )
    assert waived.status_code == 201, waived.text


# ── dry-run probe ──────────────────────────────────────────────────────────


def test_dry_run_surfaces_skill_mismatch_when_task_type_given(
    client, db, seeded_company, facility_coordinator_headers
):
    _reservation, _room, species, _skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [str(user.id)],
            "start_at": _iso(SKILL_DAY, 9),
            "end_at": _iso(SKILL_DAY, 9, 30),
            "task_type_id": str(task_type.id),
            "species_id": str(species.id),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "skill_mismatch"


def test_dry_run_without_task_type_only_checks_timing(
    client, db, seeded_company, facility_coordinator_headers
):
    """Back-compatible: the probe as ERP-526 shipped it, with no competency
    inputs, still answers only the timing question."""
    _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [str(user.id)],
            "start_at": _iso(SKILL_DAY, 20),
            "end_at": _iso(SKILL_DAY, 20, 30),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 204, resp.text


def test_dry_run_is_non_skilled_waives_the_probe(
    client, db, seeded_company, facility_coordinator_headers
):
    _reservation, _room, species, _skill, task_type = _setup(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    resp = client.post(
        "/facility/schedule-details/check-availability",
        json={
            "user_ids": [str(user.id)],
            "start_at": _iso(SKILL_DAY, 21),
            "end_at": _iso(SKILL_DAY, 21, 30),
            "task_type_id": str(task_type.id),
            "species_id": str(species.id),
            "is_non_skilled": True,
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 204, resp.text
