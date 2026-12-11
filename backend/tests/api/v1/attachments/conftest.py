import uuid

import pytest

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


def _make_user(
    client, db, seeded_company, *, hr_group: str | None = None, full_name=None
):
    """Register + verify a user, link to the seeded company, optionally assign an
    ``hr_employees`` security group, log in, and return id/email/headers.

    Reuses `hr_employees`/employees as the attachment target throughout this
    suite: it is a stable, already Chatter-registered model (`register_chatter_model`
    in `api/v1/hr/models.py`), so these tests exercise the generic permission
    delegation without needing a model of their own.
    """
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.user_profiles.models import UserProfile

    email = f"attachments_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id
    if full_name:
        profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
        if profile is not None:
            profile.full_name = full_name

    if hr_group is not None:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "hr_employees",
                SecurityGroup.name == hr_group,
            )
            .first()
        )
        assert group is not None, (
            f"'{hr_group}' should be auto-synced at startup from APP_PERMISSIONS"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )
    db.commit()
    db.refresh(user)

    headers = bearer_for_email(email)
    return {"id": user.id, "email": email, "headers": headers}


@pytest.fixture
def hr_admin(client, db, seeded_company):
    # Employee Admin → read/create/update/delete on hr_employees.
    return _make_user(
        client, db, seeded_company, hr_group="Employee Admin", full_name="Hannah Admin"
    )


@pytest.fixture
def hr_viewer(client, db, seeded_company):
    # Employee User → read only.
    return _make_user(
        client, db, seeded_company, hr_group="Employee User", full_name="Vera Viewer"
    )


@pytest.fixture
def outsider(client, db, seeded_company):
    # Authenticated, in the company, but with no hr_employees access at all.
    return _make_user(client, db, seeded_company, full_name="Olly Outsider")


@pytest.fixture
def platform_admin(client, db, seeded_company):
    """A platform administrator — the only caller the Settings → Technical
    admin attachments list/bulk-delete accept (`require_admin`)."""
    email = f"attachments_admin_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, is_admin=True)
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()
    db.refresh(user)
    return {"id": user.id, "email": email, "headers": bearer_for_email(email)}


@pytest.fixture
def seeded_employee(client, hr_admin):
    """Create an employee via the API and return its response dict."""
    response = client.post(
        "/hr/employees",
        json={
            "first_name": "Ed",
            "last_name": "Player",
            "job_title": "Engineer",
            "work_email": "ed.player@test.com",
        },
        headers=hr_admin["headers"],
    )
    assert response.status_code in (200, 201), response.text
    return response.json()
