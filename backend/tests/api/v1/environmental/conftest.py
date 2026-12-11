"""Fixtures for Environmental monitoring tests.

Same role-fixture-per-group pattern as deviation_tracker's conftest: groups are
*asserted* to exist (synced from APP_PERMISSIONS at startup) rather than created
here, so a missing one means the registry and the tests have drifted apart
rather than quietly passing against a group the test invented.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from core.security import generate_otp


@pytest.fixture(scope="module")
def seeded_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company)
        .filter(Company.company_name == "Environmental Test Tenant")
        .first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Environmental Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture(scope="module")
def other_company(db):
    """A second tenant, for isolation tests."""
    from api.v1.company.models import Company

    existing = (
        db.query(Company)
        .filter(Company.company_name == "Environmental Other Tenant")
        .first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Environmental Other Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_env_user(client, db, company, *, fixture_slug: str, groups: list[str]):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"env_{fixture_slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()

    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)

    user.company_id = company.id

    for group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "environmental",
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, (
            f"('environmental', {group_name!r}) should be auto-synced at "
            "startup from APP_PERMISSIONS"
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password, "user_id": str(user.id)}


def _login(client, creds):
    response = client.post(
        "/auth/token",
        data={"username": creds["email"], "password": creds["password"]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _role_fixture(
    slug: str, groups: list[str], company_fixture: str = "seeded_company"
):
    @pytest.fixture
    def _fixture(client, db, request):
        company = request.getfixturevalue(company_fixture)
        creds = _make_env_user(client, db, company, fixture_slug=slug, groups=groups)
        headers = _login(client, creds)
        return {**headers, "_password": creds["password"], "_user_id": creds["user_id"]}

    return _fixture


env_viewer_headers = _role_fixture("viewer", ["Environmental Viewer"])
env_technician_headers = _role_fixture("technician", ["Environmental Technician"])
env_manager_headers = _role_fixture("manager", ["Environmental Manager"])
env_admin_headers = _role_fixture("admin", ["Environmental Admin"])
# Standalone add-on: deliberately holds nothing from the base ladder, so tests
# using it prove the add-on works alone and grants no ladder verb implicitly.
env_alarm_recipient_headers = _role_fixture(
    "alarm_recipient", ["Environmental Alarm Recipient"]
)
env_other_tenant_headers = _role_fixture(
    "other_admin", ["Environmental Admin"], company_fixture="other_company"
)


@pytest.fixture
def make_device(db):
    """Create a device directly, bypassing the API.

    Most tests here are about the ingest and alarm machinery rather than the
    HTTP surface, and going through the API would make every one of them also
    a test of the permission layer.
    """
    from api.v1.environmental.models import Device

    created = []

    def _make(company_id, serial: str | None = None, **fields):
        device = Device(
            company_id=company_id,
            serial_number=serial or f"SN{uuid.uuid4().hex[:10].upper()}",
            **fields,
        )
        db.add(device)
        db.commit()
        db.refresh(device)
        created.append(device)
        return device

    yield _make

    for device in created:
        db.delete(device)
    db.commit()


@pytest.fixture
def make_vendor_readings():
    """Build a run of :class:`VendorReading` at a fixed cadence."""
    from api.v1.environmental.domain.enums import Metric
    from api.v1.environmental.services.hobolink import VendorReading

    def _make(
        serial: str,
        *,
        count: int = 6,
        start: datetime | None = None,
        step: timedelta = timedelta(minutes=5),
        metric: Metric = Metric.temperature,
        value: float = 21.5,
        values: list[float] | None = None,
        sensor_sn: str = "",
    ) -> list[VendorReading]:
        base = start or datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
        out = []
        for i in range(count):
            out.append(
                VendorReading(
                    logger_sn=serial,
                    sensor_sn=sensor_sn,
                    metric=metric,
                    reading_at=base + step * i,
                    value=values[i] if values is not None else value,
                )
            )
        return out

    return _make


@pytest.fixture(autouse=True)
def pinned_notification_config():
    """Pin the alarm-email settings for every test in this package.

    These are *runtime* dials an operator is expected to change — and on
    2026-10-09 one of them, ``ENVIRONMENTAL_EMAIL_ENABLED``, was documented as
    the lever to pull during an email flood. Pulling it broke five tests,
    because they read ambient config.

    That failure mode is worse than it looks. The tests go red for a reason
    that has nothing to do with the code under test, CI results start depending
    on whoever's ``.env`` the container happened to load, and the obvious way to
    make them green again is to re-enable email *in the middle of the incident
    the switch was thrown for*.

    So the package pins its own values. A test that is specifically about one of
    these dials overrides it with ``patch.object`` locally, which also makes
    that test's subject obvious from its body.
    """
    from core.config import config

    with (
        patch.object(config, "ENVIRONMENTAL_EMAIL_ENABLED", True),
        patch.object(config, "ENVIRONMENTAL_EMAIL_DAILY_BUDGET", 1_000_000),
        patch.object(config, "ENVIRONMENTAL_EMAIL_CRITICAL_RESERVE", 0),
    ):
        yield
