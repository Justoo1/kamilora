"""Fixtures for QADM API tests.

Same role-fixture-per-group pattern as study_radar's conftest.py: groups are
asserted to exist (synced from APP_PERMISSIONS at startup) rather than
created here, so a missing one means the registry and the tests have
drifted apart.
"""

from __future__ import annotations

import uuid

import pytest

from core.security import hash_password
from tests.helpers.users import bearer_for_email, create_verified_user

#: Every role fixture's signature PIN (signing re-authenticates with it).
SIGNATURE_PIN = "2468"


@pytest.fixture(scope="module")
def seeded_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "QADM Test Tenant").first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="QADM Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture(scope="module")
def seeded_config(db, seeded_company):
    """QADM's audit numbering draws from the `qadm_audit` sequence, and audit
    creation resolves `audit_type`/`in_life_audit_type` codes against the
    Audit Type / In-Life Audit Type catalogs — both need seeding since this
    fixture creates the company directly rather than through
    `company/services.py::get_or_create`."""
    from api.v1.qadm.services.audit_types import seed_audit_types_for_company
    from api.v1.sequences.seed import seed_sequences_for_company

    seed_sequences_for_company(db, seeded_company.id)
    seed_audit_types_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


def _make_qadm_user(
    client, db, seeded_company, *, fixture_slug: str, groups: list[str]
):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"qadm_{fixture_slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id
    # Signing re-authenticates with the account signature PIN.
    user.validation_pin = hash_password(SIGNATURE_PIN)

    for group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "qadm", SecurityGroup.name == group_name)
            .first()
        )
        assert group is not None, (
            f"('qadm', {group_name!r}) should be auto-synced at startup "
            "from APP_PERMISSIONS"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {
        "email": email,
        "password": password,
        "pin": SIGNATURE_PIN,
        "user_id": str(user.id),
    }


def _login(client, creds):
    return bearer_for_email(creds["email"])


def _role_fixture(slug: str, groups: list[str]):
    @pytest.fixture
    def _fixture(client, db, seeded_company):
        creds = _make_qadm_user(
            client, db, seeded_company, fixture_slug=slug, groups=groups
        )
        headers = _login(client, creds)
        return {
            **headers,
            "_password": creds["password"],
            "_pin": creds["pin"],
            "_user_id": creds["user_id"],
        }

    return _fixture


qadm_auditor_headers = _role_fixture("auditor", ["QA Auditor"])
qadm_lead_headers = _role_fixture("lead", ["QA Lead"])
qadm_admin_headers = _role_fixture("admin", ["Quality Admin"])
# Standalone add-ons (Document Format) — deliberately hold nothing else,
# so tests using these prove the add-on is usable on its own and that it
# does NOT implicitly grant a neighboring stage's verb.
qadm_report_dm_headers = _role_fixture("report_dm", ["Report Production DM"])
qadm_report_sd_headers = _role_fixture("report_sd", ["Report Production SD"])
qadm_capa_action_owner_headers = _role_fixture(
    "capa_action_owner", ["CAPA Action Owner"]
)
qadm_deviation_reporter_headers = _role_fixture(
    "deviation_reporter", ["Deviation Reporter"]
)

_META_KEYS = {"_password", "_pin", "_user_id"}


#: A 1×1 PNG — stands in for a drawn signature on signing steps that need one
#: (audit completion, document format completion).
SIGNATURE_PNG = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
    "nGNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg=="
)


def with_password(headers: dict) -> str:
    """Pull the plaintext test password back out of a role-fixture's headers dict."""
    return headers["_password"]


def with_pin(headers: dict) -> str:
    """Pull the plaintext signature PIN back out of a role-fixture's headers dict."""
    return headers["_pin"]


def user_id(headers: dict) -> str:
    """Pull the user id back out of a role-fixture's headers dict."""
    return headers["_user_id"]


def auth_only(headers: dict) -> dict:
    """The subset of a role-fixture dict that is actually valid as request headers."""
    return {k: v for k, v in headers.items() if k not in _META_KEYS}
