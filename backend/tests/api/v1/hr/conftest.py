import uuid
from datetime import date

import pytest

from core.security import hash_password
from tests.helpers.users import bearer_for_email, create_verified_user

#: Every role fixture's signature PIN (signing re-authenticates with it).
FIXTURE_PIN = "2468"


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    # By name, not .first() — see the root conftest's fixture for why.
    existing = (
        db.query(Company).filter(Company.company_name == "Kamilora Test Tenant").first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


_HR_ROLE_GROUPS = {
    "viewer": [
        ("hr_employees", "Employee User"),
        ("hr_departments", "Department User"),
        ("hr_payroll", "Payroll User"),
        ("hr_time_off", "Time Off User"),
        ("hr_configuration", "Configuration User"),
        ("hr_training_config", "Training Config User"),
        ("hr_training", "Trainee"),
    ],
    "manager": [
        ("hr_employees", "Employee Manager"),
        ("hr_departments", "Department Manager"),
        ("hr_payroll", "Payroll Manager"),
        ("hr_time_off", "Time Off Manager"),
        ("hr_configuration", "Configuration Manager"),
        ("hr_training_config", "Training Config Manager"),
        ("hr_training", "Training Manager"),
        # Approving is now a separated duty, further split into independent
        # perform/train tracks; the manager/admin fixtures hold both halves
        # of both approver roles so existing approval/sign tests (which don't
        # care about track isolation) keep working. test_training_rbac.py has
        # its own dedicated single-track fixtures for testing the split itself.
        ("hr_training", "Training Approver - Perform"),
        ("hr_training", "Training Approver - Train"),
        ("hr_curriculum", "Curriculum Approver - Perform"),
        ("hr_curriculum", "Curriculum Approver - Train"),
    ],
    "admin": [
        ("hr_employees", "Employee Admin"),
        ("hr_departments", "Department Admin"),
        ("hr_payroll", "Payroll Admin"),
        ("hr_time_off", "Time Off Admin"),
        ("hr_configuration", "Configuration Admin"),
        ("hr_training_config", "Training Config Admin"),
        ("hr_training", "Training Admin"),
        ("hr_training", "Training Approver - Perform"),
        ("hr_training", "Training Approver - Train"),
        ("hr_curriculum", "Curriculum Approver - Perform"),
        ("hr_curriculum", "Curriculum Approver - Train"),
    ],
}
# Employee Admin plus the separate grant that may filter for inactive people.
_HR_ROLE_GROUPS["inactive_viewer"] = [
    *_HR_ROLE_GROUPS["admin"],
    ("hr_employees", "Employee Inactive Viewer"),
]


def _make_hr_role_user(client, db, seeded_company, role: str):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"hr_{role}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id
    # Signing re-authenticates with the account signature PIN.
    user.validation_pin = hash_password(FIXTURE_PIN)

    for app_name, group_name in _HR_ROLE_GROUPS[role]:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, (
            f"{app_name}/{group_name} should be auto-synced at startup from APP_PERMISSIONS"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )
    db.commit()
    db.refresh(user)

    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


def employee_headers(employee_id) -> dict[str, str]:
    """Bearer headers for the user linked to this employee record: the only
    person who may apply the employee signature (services.employee_sign). A
    record with no user gets a verified one of its own, linked, with the
    fixture signature PIN; a linked user without a PIN is given it."""
    from api.v1.hr.models import Employee
    from api.v1.users.models import User
    from core.db import SessionLocal

    with SessionLocal() as s:
        emp = s.get(Employee, uuid.UUID(str(employee_id)))
        assert emp is not None, f"no employee {employee_id}"
        user = s.get(User, emp.user_id) if emp.user_id else None
        if user is None:
            user = create_verified_user(
                s,
                email=f"emp_{uuid.uuid4().hex[:10]}@test.com",
                company_id=emp.company_id,
            )
            emp.user_id = user.id
        if not user.validation_pin:
            user.validation_pin = hash_password(FIXTURE_PIN)
        s.commit()
        return bearer_for_email(user.email)


@pytest.fixture
def isolated_hr_company(db):
    """A tenant of this test's own, for the org-chart layout tests.

    The org chart renders only the root with the most descendants and prunes
    every other disconnected root — a deliberate DHTMLX constraint, see
    `services._reconcile_saved_layout`. A test that builds a small tree in the
    shared "Kamilora Test Tenant" therefore has its whole subtree vanish the moment
    another suite leaves a larger rooted tree in that tenant, which is why such
    tests pass alone and fail in a full run. Own tenant, own roster, no
    cross-suite dependency on who happens to have the most reports.
    """
    from api.v1.company.models import Company

    company = Company(id=uuid.uuid4(), company_name=f"Org Chart {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture
def isolated_hr_admin_headers(client, db, isolated_hr_company):
    """An HR admin belonging to `isolated_hr_company`."""
    creds = _make_hr_role_user(client, db, isolated_hr_company, "admin")
    return _login(client, creds)


@pytest.fixture
def hr_viewer_headers(client, db, seeded_company):
    creds = _make_hr_role_user(client, db, seeded_company, "viewer")
    return _login(client, creds)


@pytest.fixture
def hr_manager_headers(client, db, seeded_company):
    creds = _make_hr_role_user(client, db, seeded_company, "manager")
    return _login(client, creds)


@pytest.fixture
def hr_admin_headers(client, db, seeded_company):
    creds = _make_hr_role_user(client, db, seeded_company, "admin")
    return _login(client, creds)


@pytest.fixture
def hr_inactive_viewer_headers(client, db, seeded_company):
    creds = _make_hr_role_user(client, db, seeded_company, "inactive_viewer")
    return _login(client, creds)


@pytest.fixture
def companyless_user_headers(client, db, unique_email, user_password):
    user = create_verified_user(db, email=unique_email, password=user_password)
    db.refresh(user)
    user.company_id = None
    db.commit()

    return bearer_for_email(unique_email)


@pytest.fixture
def seeded_employee_with_personal_data(db, seeded_company):
    from api.v1.hr.models import Employee, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name="Private",
        last_name="Person",
        employment_type=EmploymentType.full_time,
        date_of_birth=date(1990, 6, 15),
        personal_email="private@personal.com",
        personal_phone="+1-555-0000",
        gender="female",
        nationality="Canadian",
        notes="Sensitive notes here.",
    )
    db.add(emp)
    db.commit()
    yield emp
    db.delete(emp)
    db.commit()
