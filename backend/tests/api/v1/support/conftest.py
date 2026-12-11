import uuid

import pytest

from core.config import config
from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture(autouse=True)
def _slack_not_configured_by_default(monkeypatch):
    """Force Slack "not configured" for every test in this module by default.

    A developer's local backend/.env may have real SLACK_BOT_TOKEN/
    SLACK_SUPPORT_CHANNEL_ID values for manual testing — without this, tests
    that assert the graceful-degradation path (e.g. slack_sync_status ==
    "failed") pass or fail depending on that ambient, untracked config rather
    than on the code. Tests that need Slack "configured" set their own values
    via monkeypatch after this runs (see test_support_slack_sync.py) — that
    still wins, since it's set later in the same test.
    """
    monkeypatch.setattr(config, "SLACK_BOT_TOKEN", "")
    monkeypatch.setattr(config, "SLACK_SIGNING_SECRET", "")
    monkeypatch.setattr(config, "SLACK_SUPPORT_CHANNEL_ID", "")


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


def _make_user(client, db, company):
    """Register + verify a user and link them to `company`. No security group
    needed — the support module has no RBAC gate."""

    email = f"support_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = company.id
    db.commit()

    headers = bearer_for_email(email)
    return {"id": user.id, "email": email, "headers": headers}


@pytest.fixture
def ticket_author(client, db, seeded_company):
    return _make_user(client, db, seeded_company)


@pytest.fixture
def other_user(client, db, seeded_company):
    """A second user in the same company — used to assert "own tickets only"."""
    return _make_user(client, db, seeded_company)
