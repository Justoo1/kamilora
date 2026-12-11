"""Fixtures for Chemical Inventory API tests.

Mirrors ``substance_tracker``'s own ``conftest.py`` shape closely: a
module-scoped tenant matched by name (so parallel xdist workers do not pick
up each other's company), a module-scoped seed fixture, and one role fixture
per group in ``chem_inventory/permissions.py``.

``Chemical.storage_location_id`` points into Substance Tracker's shared
``st_reference_value`` table rather than a table of this module's own, so
this module's seed alone is not enough to create a chemical; Substance
Tracker's seed has to run for the same company too (see
``seeded_chem_inventory_config`` below). Its unit fields point into
``products``' ``uoms`` table instead — the fine-grained units they need
(mg/µg/mL/µL) are topped up there by Substance Tracker's own seed, so
products' defaults have to be seeded too.
"""

from __future__ import annotations

import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture(scope="module")
def seeded_company(db):
    """The shared test tenant for this module's tests, matched by name so
    parallel xdist workers do not collide — and named distinctly from
    Substance Tracker's own ``"Kamilora Test Tenant"`` so the two modules' test
    runs never share, and cannot corrupt, each other's data."""
    from api.v1.company.models import Company

    existing = (
        db.query(Company)
        .filter(Company.company_name == "Kamilora Chem Test Tenant")
        .first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Chem Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture(scope="module")
def seeded_chem_inventory_config(db, seeded_company):
    """This module's five pick-lists, plus Substance Tracker's own —
    ``storage_location_id`` FKs into Substance Tracker's shared
    ``st_reference_value`` table, which only Substance Tracker's seed
    populates. ``chem_inventory`` has no dependency on the generic
    ``sequences`` module (it numbers chemicals from its own
    ``ChemNumberCounter``), so that seed is not needed here.

    Products' own defaults are seeded too: ``Chemical``'s unit fields FK
    into ``uoms`` now, and Substance Tracker's own seed is what tops up the
    fine-grained units (mg/µg/mL/µL) onto products' Weight/Volume
    categories — those categories have to exist first, same real startup
    order `app.py` enforces (`_seed_products` before `_seed_substance_tracker`).
    """
    from api.v1.chem_inventory.seed import seed_chem_inventory_for_company
    from api.v1.products.seed import seed_products_defaults
    from api.v1.substance_tracker.seed import seed_substance_tracker_for_company

    seed_products_defaults(db)
    seed_substance_tracker_for_company(db, seeded_company.id)
    seed_chem_inventory_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


@pytest.fixture(scope="module")
def chem_storage_location_id(db, seeded_chem_inventory_config):
    """A seeded Substance Tracker storage-location id, fetched directly via
    the ``db`` fixture rather than over HTTP — chem_inventory test users hold
    no substance_tracker permissions, and
    ``GET /substance_tracker/reference-values`` is ``require_st_read``-gated."""
    from api.v1.substance_tracker.models import ReferenceDomain, SubstanceReferenceValue

    value = (
        db.query(SubstanceReferenceValue)
        .filter(
            SubstanceReferenceValue.company_id == seeded_chem_inventory_config.id,
            SubstanceReferenceValue.domain == ReferenceDomain.storage_location.value,
        )
        .first()
    )
    assert value is not None, "substance_tracker seed should provide a storage location"
    return str(value.id)


@pytest.fixture(scope="module")
def chem_unit_id(db, seeded_chem_inventory_config):
    """A seeded Substance Tracker unit id — see ``chem_storage_location_id``."""
    from api.v1.substance_tracker.models import ReferenceDomain, SubstanceReferenceValue

    value = (
        db.query(SubstanceReferenceValue)
        .filter(
            SubstanceReferenceValue.company_id == seeded_chem_inventory_config.id,
            SubstanceReferenceValue.domain == ReferenceDomain.unit.value,
        )
        .first()
    )
    assert value is not None, "substance_tracker seed should provide a unit"
    return str(value.id)


def _make_user(client, db, seeded_company, *, slug: str, groups: list[tuple[str, str]]):
    """Register a verified user holding ``(app_name, group_name)`` pairs."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"chem_{slug}_{uuid.uuid4().hex[:8]}@test.com"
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


#: read, create, update — may run the register but cannot delete or touch
#: the five pick-lists.
chem_user_headers = _role("user", [("chem_inventory", "User")])

#: + delete.
chem_manager_headers = _role("manager", [("chem_inventory", "Manager")])

#: + configure — the only role allowed to write the pick-lists.
chem_super_user_headers = _role("super_user", [("chem_inventory", "Super User")])


@pytest.fixture
def chem_outsider_headers(client, db, seeded_company):
    """A verified user with no chem_inventory group at all — deny by
    default."""
    creds = _make_user(client, db, seeded_company, slug="outsider", groups=[])
    return _login(client, creds)
