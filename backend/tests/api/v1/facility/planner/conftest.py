"""Fixtures shared by the study planner's tests (phases 2-4)."""

from datetime import date

import pytest

from ..conftest import (
    _login,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_role_user,
    _make_room,
    _make_task_type,
    _make_training_skill,
)

SKILLS = (
    "Animal care",
    "Blood collection",
    "Necropsy",
    "Formulation",
    "Clinical observations",
)


@pytest.fixture
def approver_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("facility", "Facility Plan Approver")]
    )
    return _login(client, creds)


@pytest.fixture
def reservation(db, seeded_company):
    res = _make_reservation(
        db,
        seeded_company,
        _make_partner(db, seeded_company),
        checkin_date=date(2031, 10, 26),
        checkout_date=date(2032, 6, 23),
        no_of_test_systems=40,
    )
    _make_reservation_line(db, seeded_company, res, _make_room(db, seeded_company))
    return res


@pytest.fixture
def task_types(db, seeded_company):
    """A Task Type named as each kind of work the design needs, so the planner
    suggests it without any mapping saved."""
    from api.v1.facility.models import FacilityTaskType
    from api.v1.hr.models import TrainingSkill

    out = {}
    for name in SKILLS:
        skill = (
            db.query(TrainingSkill)
            .filter(
                TrainingSkill.company_id == seeded_company.id,
                TrainingSkill.name == name,
            )
            .first()
        ) or _make_training_skill(db, seeded_company, name=name)
        tt = (
            db.query(FacilityTaskType)
            .filter(
                FacilityTaskType.company_id == seeded_company.id,
                FacilityTaskType.skill_id == skill.id,
            )
            .first()
        ) or _make_task_type(db, seeded_company, skill=skill)
        tt.is_active = True
        db.commit()
        out[name] = tt
    return out


@pytest.fixture
def configured(db, seeded_company, reservation, task_types):
    """What a facility sets up before planning rooms and staff: the reservation's
    species, and lab rooms whose Room Rules allow every kind of work."""
    from api.v1.facility.planner.models import FacilityRoomTaskType
    from api.v1.hr.models import Species

    from ..conftest import _make_room_type

    # A name of its own: other Facility tests make a "Rat" in the same company.
    rat = Species(company_id=seeded_company.id, name=f"Rat {reservation.id.hex[:8]}")
    db.add(rat)
    db.flush()
    reservation.species_id = rat.id
    lab = _make_room_type(db, seeded_company, name=f"Lab {reservation.id.hex[:6]}")
    for i in range(6):
        room = _make_room(
            db,
            seeded_company,
            room_type_id=lab.id,
            name=f"Lab room {i} {reservation.id.hex[:6]}",
            capacity=50,
        )
        for tt in task_types.values():
            db.add(
                FacilityRoomTaskType(
                    company_id=seeded_company.id, room_id=room.id, task_type_id=tt.id
                )
            )
    db.commit()
    return {"species": rat, "room_type": lab}


@pytest.fixture
def trained_people(db, seeded_company, task_types, configured):
    """Three technicians with approved Hands-On Training in every kind of work,
    for rats, 8 h a day."""
    from api.v1.hr.models import ApprovalState, Employee, EmploymentType, HandsOnRecord
    from tests.helpers.users import create_verified_user

    people = []
    for i in range(3):
        user = create_verified_user(db, company_id=seeded_company.id)
        emp = Employee(
            company_id=seeded_company.id,
            first_name=f"Tech{i}",
            last_name=f"Planner {user.id.hex[:4]}",
            employment_type=EmploymentType.full_time,
            user_id=user.id,
            max_daily_hours=8,
            max_weekly_hours=40,
        )
        db.add(emp)
        db.flush()
        for tt in task_types.values():
            db.add(
                HandsOnRecord(
                    company_id=seeded_company.id,
                    employee_id=emp.id,
                    skill_id=tt.skill_id,
                    species_id=configured["species"].id,
                    state_perform=ApprovalState.approved,
                )
            )
        people.append(user)
    db.commit()
    return people
