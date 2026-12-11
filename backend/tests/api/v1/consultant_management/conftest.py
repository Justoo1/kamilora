import uuid

import pytest

from core.security import hash_password
from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    existing = db.query(Company).first()
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


_CONSULTANT_ROLE_GROUPS = {
    "viewer": [
        ("consultant_management", "Consultant User"),
        ("consultant_tags", "Consultant Tag User"),
    ],
    "manager": [
        ("consultant_management", "Consultant Manager"),
        ("consultant_tags", "Consultant Tag Manager"),
    ],
    "admin": [
        ("consultant_management", "Consultant Admin"),
        ("consultant_tags", "Consultant Tag Admin"),
    ],
}


def _make_consultant_role_user(client, db, seeded_company, role: str):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"consultant_{role}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id

    for app_name, group_name in _CONSULTANT_ROLE_GROUPS[role]:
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

    return {"email": email, "password": password, "user_id": str(user.id)}


def _login(client, creds):
    return bearer_for_email(creds["email"])


@pytest.fixture
def consultant_viewer_headers(client, db, seeded_company):
    creds = _make_consultant_role_user(client, db, seeded_company, "viewer")
    return _login(client, creds)


@pytest.fixture
def consultant_manager_headers(client, db, seeded_company):
    creds = _make_consultant_role_user(client, db, seeded_company, "manager")
    return _login(client, creds)


@pytest.fixture
def consultant_admin_creds(client, db, seeded_company):
    return _make_consultant_role_user(client, db, seeded_company, "admin")


@pytest.fixture
def consultant_admin_headers(client, consultant_admin_creds):
    return _login(client, consultant_admin_creds)


@pytest.fixture
def consultant_admin_with_pin(db, consultant_admin_creds):
    """Give the admin fixture user a known signature PIN for sign-off tests."""
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == consultant_admin_creds["email"]).first()
    user.validation_pin = hash_password("123456")
    db.commit()
    return consultant_admin_creds


@pytest.fixture
def seeded_employee(db, seeded_company):
    from api.v1.hr.models import Employee, EmploymentType

    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name="Manager",
        last_name="One",
        employment_type=EmploymentType.full_time,
        job_title="VP Engineering",
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    yield emp


@pytest.fixture
def seeded_partner(db, seeded_company):
    from api.v1.partners.models import Partner

    partner = Partner(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name="Staffing Agency LLC",
        partner_type="company",
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    yield partner
