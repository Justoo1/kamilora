import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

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


def _make_role_user(client, db, seeded_company, *, groups: list[tuple[str, str]]):
    """Register a verified user, link them to seeded_company, and assign every
    (app_name, group_name) tuple in ``groups``."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"role_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, (
            f"({app_name}, {group_name}) should be auto-synced at startup"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


# Each fixture grants the equivalent tier on both sub-apps (partners +
# partner_tags) so the fixture name keeps representing "this user has X
# level of access across the whole partners module" after the split.


@pytest.fixture
def partners_viewer_headers(client, db, seeded_company):
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("partners", "Contact User"),
            ("partner_tags", "Partner Tag User"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def partners_editor_headers(client, db, seeded_company):
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("partners", "Contact Manager"),
            ("partner_tags", "Partner Tag Manager"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def partners_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("partners", "Contact Admin"),
            ("partner_tags", "Partner Tag Admin"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def companyless_user_headers(client, db, unique_email, user_password):
    """A verified user with no company_id assigned — used to assert that
    get_current_company returns 403 when the tenant link is missing."""

    user = create_verified_user(db, email=unique_email, password=user_password)
    db.refresh(user)
    user.company_id = None
    db.commit()

    return bearer_for_email(unique_email)
