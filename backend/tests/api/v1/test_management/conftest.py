import re
import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

BASE = "/test_management"

# Odoo's Test System Groups (migration 8b4e1d7c3a95) and Kamilora's Viewer.
APP = "test_management"
USER = (APP, "Test System User")
SUPER_USER = (APP, "Test System Super User")
ARCHIVIST = (APP, "Test System Archivist")
VACCINATION_MANAGER = (APP, "Vaccination Manager")
VACCINATION_REPORT = (APP, "Vaccination Report Group")
PAIN_REPORTING = (APP, "Pain Reporting")
VIEWER = (APP, "Test System Viewer")
# What the old Manager and Admin became, so the fixtures below keep
# meaning the people they always did.
MANAGER_GROUPS = [USER, SUPER_USER, ARCHIVIST]
ADMIN_GROUPS = [
    *MANAGER_GROUPS,
    VACCINATION_MANAGER,
    VACCINATION_REPORT,
    PAIN_REPORTING,
]


#: The fourteen record kinds entered in Veterinary Care since 2026-11-18.
MOVED_KINDS = (
    "temperatures",
    "blood-work",
    "wormings",
    "vaccinations",
    "tb-tests",
    "fecal-tests",
    "procedures",
    "supplementations",
    "veterinary-treatments",
    "notable-events",
    "birth-records",
    "cage-movements",
    "physical-exams",
    "dental-records",
)
_MOVED_WRITE = re.compile(
    rf"^{BASE}/test-systems/(?P<animal>[^/]+)/(?P<kind>{'|'.join(MOVED_KINDS)})(?P<rest>/.*)?$"
)


class _RecordsEnteredInVeterinaryCare:
    """The test client, with a record's write sent where the app now sends it.

    These tests were written when a vaccination, a physical exam or a cage
    movement was added on the test system's page, by POST, PATCH and DELETE
    under /test_management/test-systems/{id}/<kind>. Those routes are gone:
    the fourteen kinds are entered in Veterinary Care, whose routes call this
    module's services. What the tests are about (those services: validation,
    due dates, the audit trail, reports) is unchanged, so they keep their
    URLs and a write is sent to /veterinary/animals/{id}/records/<kind>.
    Reads are left alone: this module still serves them.
    """

    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        return getattr(self._client, name)

    @staticmethod
    def _moved(url: str) -> str:
        found = _MOVED_WRITE.match(url)
        if found is None:
            return url
        return (
            f"/veterinary/animals/{found['animal']}/records/{found['kind']}"
            f"{found['rest'] or ''}"
        )

    def post(self, url, *args, **kwargs):
        return self._client.post(self._moved(url), *args, **kwargs)

    def patch(self, url, *args, **kwargs):
        return self._client.patch(self._moved(url), *args, **kwargs)

    def delete(self, url, *args, **kwargs):
        return self._client.delete(self._moved(url), *args, **kwargs)


# The scope of the client it wraps, so module-scoped fixtures can ask for it.
@pytest.fixture(scope="session")
def client(client):
    return _RecordsEnteredInVeterinaryCare(client)


def _make_role_user(client, db, company, *, groups):
    """A real user in real security groups.

    Never `is_admin`: the server short-circuits every permission check for an
    admin, so an admin proves only that the route exists. A role fixture is the
    only thing that can show a screen is reachable by the people meant to use
    it — and, more importantly, unreachable by the people who are not.
    """
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"tms_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)
    user.company_id = company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, f"({app_name}, {group_name}) should be auto-synced"
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.flush()
    # What granting those groups in Settings does: the groups that come with
    # them (a Test System User is a Veterinary User, a Super User a Veterinary
    # Manager: veterinary/permissions.py GROUP_LINKS) and their companions.
    from api.v1.security_groups.services import sync_companion_groups

    sync_companion_groups(db, user)

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password, "user_id": user.id}


def _login(client, creds):
    return bearer_for_email(creds["email"])


@pytest.fixture
def tms_company(db):
    """A tenant of this module's own, with its sequences and exam parts.

    Not the shared `seeded_company`: several of these tests count rows (how
    many animals of a species, how many available) and a shared tenant makes
    those counts depend on what every other suite happened to leave behind.
    """
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.test_management.seed import _seed_colony_statuses, _seed_exam_parts

    company = Company(id=uuid.uuid4(), company_name=f"TMS Test {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    seed_sequences_for_company(db, company.id)
    _seed_exam_parts(db, company.id)
    _seed_colony_statuses(db, company.id)
    db.commit()
    return company


@pytest.fixture
def other_company(db):
    """A second tenant, for the cross-tenant assertions."""
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.test_management.seed import _seed_colony_statuses, _seed_exam_parts

    company = Company(id=uuid.uuid4(), company_name=f"TMS Other {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    seed_sequences_for_company(db, company.id)
    _seed_exam_parts(db, company.id)
    _seed_colony_statuses(db, company.id)
    db.commit()
    return company


@pytest.fixture
def admin_headers(client, db, tms_company):
    return _login(
        client,
        _make_role_user(client, db, tms_company, groups=ADMIN_GROUPS),
    )


@pytest.fixture
def manager_headers(client, db, tms_company):
    return _login(
        client,
        _make_role_user(client, db, tms_company, groups=MANAGER_GROUPS),
    )


@pytest.fixture
def user_headers(client, db, tms_company):
    return _login(
        client,
        _make_role_user(client, db, tms_company, groups=[USER]),
    )


@pytest.fixture
def viewer_headers(client, db, tms_company):
    return _login(
        client,
        _make_role_user(client, db, tms_company, groups=[VIEWER]),
    )


@pytest.fixture
def other_tenant_headers(client, db, other_company):
    """Every test management group in a DIFFERENT company — every right, no business
    seeing the first tenant's rows. Cross-tenant assertions need this shape so
    a 404 is provably about tenancy and not about a missing permission."""
    return _login(
        client,
        _make_role_user(client, db, other_company, groups=ADMIN_GROUPS),
    )


# ── Domain fixtures ──────────────────────────────────────────────────────────


def make_species(db, company_id, name=None):
    """HR owns the species catalog; this module only points at it."""
    from api.v1.hr.models import Species

    species = Species(
        company_id=company_id, name=name or f"Species {uuid.uuid4().hex[:6]}"
    )
    db.add(species)
    db.commit()
    db.refresh(species)
    return species


@pytest.fixture
def species(db, tms_company):
    return make_species(db, tms_company.id, name="Beagle Dog")


@pytest.fixture
def other_species(db, other_company):
    return make_species(db, other_company.id, name="Foreign Dog")


@pytest.fixture
def test_system(client, admin_headers, species):
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "sex": "female"},
    )
    assert response.status_code == 201, response.text
    return response.json()
