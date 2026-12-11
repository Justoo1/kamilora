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


def _make_synapse_user(client, db, seeded_company, full_name: str | None = None):
    """Register + verify a user, attach them to the seeded company, log in, and
    return their id, email and bearer headers. Synapse endpoints gate on
    authentication + tenant only, so no security group is needed."""
    from api.v1.user_profiles.models import UserProfile

    email = f"synapse_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id
    if full_name:
        profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
        if profile is not None:
            profile.full_name = full_name
    db.commit()
    db.refresh(user)

    headers = bearer_for_email(email)
    return {"id": user.id, "email": email, "headers": headers}


@pytest.fixture
def user_a(client, db, seeded_company):
    return _make_synapse_user(client, db, seeded_company, full_name="Alice Tester")


@pytest.fixture
def user_b(client, db, seeded_company):
    return _make_synapse_user(client, db, seeded_company, full_name="Bob Tester")


@pytest.fixture
def companyless_headers(client, db):
    email = f"synapse_nocompany_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)
    user.company_id = None
    db.commit()

    return bearer_for_email(email)
