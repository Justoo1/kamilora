"""Employee Leave / PTO — Sprint 4 (Facility ERP-514) prerequisite."""

import uuid
from datetime import date

from api.v1.hr.models import Employee, EmploymentType, LeaveStatus
from api.v1.hr.services import get_approved_leave_overlap


def _make_employee(db, company, **overrides):
    defaults = {
        "first_name": "Test",
        "last_name": f"Employee-{uuid.uuid4().hex[:6]}",
        "employment_type": EmploymentType.full_time,
    }
    defaults.update(overrides)
    employee = Employee(company_id=company.id, **defaults)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _leave_payload(employee_id, **overrides):
    payload = {
        "employee_id": str(employee_id),
        "leave_type": "vacation",
        "start_date": "2026-06-01",
        "end_date": "2026-06-05",
    }
    payload.update(overrides)
    return payload


def test_create_and_get_leave(client, db, seeded_company, hr_manager_headers):
    employee = _make_employee(db, seeded_company)

    resp = client.post(
        "/hr/leaves", json=_leave_payload(employee.id), headers=hr_manager_headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "pending"
    leave_id = body["id"]

    resp = client.get(f"/hr/leaves/{leave_id}", headers=hr_manager_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["employee_id"] == str(employee.id)


def test_create_leave_end_before_start_rejected(
    client, db, seeded_company, hr_manager_headers
):
    employee = _make_employee(db, seeded_company)
    resp = client.post(
        "/hr/leaves",
        json=_leave_payload(
            employee.id, start_date="2026-06-05", end_date="2026-06-01"
        ),
        headers=hr_manager_headers,
    )
    assert resp.status_code == 422, resp.text


def test_list_leaves_filters_by_employee_and_status(
    client, db, seeded_company, hr_manager_headers, hr_viewer_headers
):
    employee_a = _make_employee(db, seeded_company)
    employee_b = _make_employee(db, seeded_company)
    client.post(
        "/hr/leaves", json=_leave_payload(employee_a.id), headers=hr_manager_headers
    )
    client.post(
        "/hr/leaves", json=_leave_payload(employee_b.id), headers=hr_manager_headers
    )

    resp = client.get(
        "/hr/leaves",
        params={"employee_id": str(employee_a.id)},
        headers=hr_viewer_headers,
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) == 1
    assert rows[0]["employee_id"] == str(employee_a.id)


def test_update_leave_status(client, db, seeded_company, hr_manager_headers):
    employee = _make_employee(db, seeded_company)
    create_resp = client.post(
        "/hr/leaves", json=_leave_payload(employee.id), headers=hr_manager_headers
    )
    leave_id = create_resp.json()["id"]

    resp = client.patch(
        f"/hr/leaves/{leave_id}",
        json={"status": "approved"},
        headers=hr_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "approved"


def test_leave_read_requires_time_off_permission(
    client, db, seeded_company, hr_manager_headers, companyless_user_headers
):
    employee = _make_employee(db, seeded_company)
    create_resp = client.post(
        "/hr/leaves", json=_leave_payload(employee.id), headers=hr_manager_headers
    )
    leave_id = create_resp.json()["id"]

    resp = client.get(f"/hr/leaves/{leave_id}", headers=companyless_user_headers)
    assert resp.status_code == 403, resp.text


def test_leave_tenant_isolation(client, db, seeded_company, hr_manager_headers):
    from api.v1.company.models import Company
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:8]}"
    )
    db.add(other_company)
    db.commit()

    employee = _make_employee(db, seeded_company)
    create_resp = client.post(
        "/hr/leaves", json=_leave_payload(employee.id), headers=hr_manager_headers
    )
    leave_id = create_resp.json()["id"]

    email = f"hr_other_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    other_user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(other_user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(other_user)
    other_user.company_id = other_company.id
    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "hr_time_off",
            SecurityGroup.name == "Time Off Admin",
        )
        .first()
    )
    db.add(
        UserGroup(user_id=other_user.id, group_id=group.id, company_id=other_company.id)
    )
    db.commit()
    login_resp = client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    other_headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    resp = client.get(f"/hr/leaves/{leave_id}", headers=other_headers)
    assert resp.status_code == 404, resp.text


def test_get_approved_leave_overlap(db, seeded_company):
    from api.v1.users.models import User

    user = User(
        id=uuid.uuid4(),
        email=f"leave_user_{uuid.uuid4().hex[:8]}@test.com",
        company_id=seeded_company.id,
        active=True,
    )
    db.add(user)
    db.flush()
    employee = _make_employee(db, seeded_company, user_id=user.id)

    from api.v1.hr.models import EmployeeLeave

    approved_overlapping = EmployeeLeave(
        company_id=seeded_company.id,
        employee_id=employee.id,
        start_date=date(2026, 6, 3),
        end_date=date(2026, 6, 7),
        status=LeaveStatus.approved,
    )
    pending_overlapping = EmployeeLeave(
        company_id=seeded_company.id,
        employee_id=employee.id,
        start_date=date(2026, 6, 3),
        end_date=date(2026, 6, 7),
        status=LeaveStatus.pending,
    )
    approved_non_overlapping = EmployeeLeave(
        company_id=seeded_company.id,
        employee_id=employee.id,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 5),
        status=LeaveStatus.approved,
    )
    db.add_all([approved_overlapping, pending_overlapping, approved_non_overlapping])
    db.commit()

    overlaps = get_approved_leave_overlap(
        db,
        company_id=seeded_company.id,
        employee_user_ids=[user.id],
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 5),
    )
    assert [o.id for o in overlaps] == [approved_overlapping.id]


def test_get_missing_competencies(db, seeded_company):
    """The cross-module competency read Facility's skill/competency gate calls
    (check_task_competency). Same shape as get_approved_leave_overlap above:
    matched through Employee.user_id, no HTTP endpoint of its own."""
    from api.v1.hr.models import ApprovalState, HandsOnRecord, Species, TrainingSkill
    from api.v1.hr.services import get_missing_competencies
    from api.v1.users.models import User

    def _user():
        user = User(
            id=uuid.uuid4(),
            email=f"comp_user_{uuid.uuid4().hex[:8]}@test.com",
            company_id=seeded_company.id,
            active=True,
        )
        db.add(user)
        db.flush()
        return user

    skill = TrainingSkill(
        company_id=seeded_company.id, name=f"Skill {uuid.uuid4().hex[:6]}"
    )
    species = Species(
        company_id=seeded_company.id, name=f"Species {uuid.uuid4().hex[:6]}"
    )
    other_species = Species(
        company_id=seeded_company.id, name=f"Species {uuid.uuid4().hex[:6]}"
    )
    db.add_all([skill, species, other_species])
    db.flush()

    certified = _user()
    pending = _user()
    wrong_species = _user()
    uncertified = _user()
    no_employee_record = _user()

    for user, state, record_species in (
        (certified, ApprovalState.approved, species),
        (pending, ApprovalState.submitted, species),
        (wrong_species, ApprovalState.approved, other_species),
    ):
        employee = _make_employee(db, seeded_company, user_id=user.id)
        db.add(
            HandsOnRecord(
                company_id=seeded_company.id,
                employee_id=employee.id,
                skill_id=skill.id,
                species_id=record_species.id,
                state_perform=state,
            )
        )
    _make_employee(db, seeded_company, user_id=uncertified.id)
    db.commit()

    missing = get_missing_competencies(
        db,
        company_id=seeded_company.id,
        employee_user_ids=[
            certified.id,
            pending.id,
            wrong_species.id,
            uncertified.id,
            no_employee_record.id,
        ],
        skill_id=skill.id,
        species_id=species.id,
    )
    # Only an *approved* record for this exact skill × species clears a user;
    # a user with no Employee row at all has no training data to clear them.
    assert set(missing) == {
        pending.id,
        wrong_species.id,
        uncertified.id,
        no_employee_record.id,
    }
    assert certified.id not in missing

    assert (
        get_missing_competencies(
            db,
            company_id=seeded_company.id,
            employee_user_ids=[],
            skill_id=skill.id,
            species_id=species.id,
        )
        == []
    )
