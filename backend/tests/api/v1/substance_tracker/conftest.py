"""Fixtures for Substance Tracker API tests.

One role fixture per group in ``substance_tracker/permissions.py``. The groups
are asserted to exist rather than created here: they are synced from
``APP_PERMISSIONS`` at application startup, and a missing one means the registry
and the tests have drifted apart.

Several fixtures also hold a Study Radar group. That is not incidental — the
tests create studies to link material against, and Chatter grants thread
access from the parent record's own app, so reading a study's history needs
Study Radar's ``read``.
"""

from __future__ import annotations

import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture(scope="module")
def seeded_company(db):
    """The shared test tenant, matched by name so parallel xdist workers do not
    pick up each other's company."""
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


@pytest.fixture(scope="module")
def seeded_substance_config(db, seeded_company):
    """This module's pick lists and numbering sequences for the test tenant.

    Study Radar is seeded too, because the substance tests create studies to
    link material against. Products' own defaults are seeded first, not just
    this one call's — same idempotent, every-company call `pt_costing`'s own
    conftest makes — because `seed_substance_tracker_for_company` tops up the
    Weight/Volume UoM categories it needs to already exist (real startup
    order: `app.py`'s `_seed_products` always runs before
    `_seed_substance_tracker`).
    """
    from api.v1.products.seed import seed_products_defaults
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.study_radar.seed import seed_study_radar_for_company
    from api.v1.substance_tracker.seed import seed_substance_tracker_for_company

    seed_sequences_for_company(db, seeded_company.id)
    seed_products_defaults(db)
    seed_study_radar_for_company(db, seeded_company.id)
    seed_substance_tracker_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


def _make_user(client, db, seeded_company, *, slug: str, groups: list[tuple[str, str]]):
    """Register a verified user holding ``(app_name, group_name)`` pairs."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"st_{slug}_{uuid.uuid4().hex[:8]}@test.com"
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
            f"({app_name}, {group_name}) should be auto-synced at startup "
            "from APP_PERMISSIONS"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


def _role(slug: str, groups: list[tuple[str, str]]):
    @pytest.fixture
    def _fixture(client, db, seeded_company):
        creds = _make_user(client, db, seeded_company, slug=slug, groups=groups)
        return _login(client, creds)

    return _fixture


#: Pharmacy Manager, plus the Study Radar access the tests need to create a
#: study to link material against.
st_manager_headers = _role(
    "manager",
    [
        ("substance_tracker", "Pharmacy Manager"),
        ("substance_tracker", "Controlled Substance Manager"),
        ("study_radar", "Study Admin"),
    ],
)

#: Bench staff: may draw material, may not add it, and the controlled register
#: is closed to them.
st_user_headers = _role("user", [("substance_tracker", "Pharmacy User")])

#: Maintains the ordinary registers but holds no controlled verb — the fixture
#: that proves the controlled check narrows rather than replaces.
st_no_controlled_headers = _role(
    "no_controlled", [("substance_tracker", "Pharmacy Manager")]
)

#: Read-only.
st_readonly_headers = _role("readonly", [("substance_tracker", "Pharmacy Archivist")])


@pytest.fixture
def st_outsider_headers(client, db, seeded_company):
    """A verified user with no Pharmacy group at all.

    Deny by default (spec 8). The legacy module left every pick list and every
    usage log world-writable to any authenticated user, which is exactly what
    this fixture exists to catch.
    """
    creds = _make_user(client, db, seeded_company, slug="outsider", groups=[])
    return _login(client, creds)
