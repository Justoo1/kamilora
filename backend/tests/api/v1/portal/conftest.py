"""Portal test world: the fees world (Primary 3A, 2025/26, Kofi Mensah, Ama
Owusu and Yaw Boateng, each with a primary guardian; Yaw's has no email),
portal role users, and helpers to invite a family and sign in as them.

Celery runs in-process in tests, so an invitation reaches
``core.mail_engines.send_email`` (patched by ``sent``) and its link is read
from the email.
"""

import re
import uuid
from unittest.mock import patch

import pytest

from tests.api.v1.fees import conftest as fees_conftest
from tests.api.v1.school import conftest as school_conftest
from tests.helpers.users import bearer_for_email, create_verified_user

TODAY = school_conftest.TODAY
fixed_today = school_conftest.fixed_today
school = school_conftest.school
manager = school_conftest.manager
setup = school_conftest.setup
new_student = school_conftest.new_student
thread = school_conftest.thread

clock = fees_conftest.clock
fixed_fees_today = fees_conftest.fixed_fees_today
fee_manager = fees_conftest.fee_manager
books = fees_conftest.books
configured = fees_conftest.configured
structure = fees_conftest.structure
fees_world = fees_conftest.world
guardian = fees_conftest.guardian
run_billing = fees_conftest.run_billing
pay = fees_conftest.pay

P = "/portal"


@pytest.fixture
def world(db, fees_world):
    """The fees world with addresses unique to this test (a sign-in's email
    is unique across the whole database): ``world["emails"]`` by child."""
    from api.v1.partners.models import Partner

    tag = uuid.uuid4().hex[:6]
    emails = {}
    for first, link in fees_world["parents"].items():
        partner = db.get(Partner, uuid.UUID(link["partner_id"]))
        if partner.email:
            local, _, domain = partner.email.partition("@")
            partner.email = f"{local}.{tag}@{domain}"
        emails[first] = partner.email
    db.commit()
    return {**fees_world, "emails": emails}


@pytest.fixture
def admin(db, school):
    email = f"ptl_admin_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=school.id)
    user.is_admin = True
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id), "email": email}


PASSWORD = "Sunny-Day-2026!"


@pytest.fixture(autouse=True)
def fixed_portal_today(monkeypatch):
    from api.v1.portal.services import family

    monkeypatch.setattr(family, "company_today", lambda db, company_id: TODAY)


def make_portal_user(db, company, group: str | None):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    email = f"ptl_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "portal", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(portal, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
        db.flush()
        sync_companion_groups(db, db.get(User, user.id))
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id), "email": email}


@pytest.fixture
def ptl_manager(db, school):
    return make_portal_user(db, school, "Portal Manager")


@pytest.fixture
def ptl_user(db, school):
    return make_portal_user(db, school, "Portal User")


@pytest.fixture
def ptl_viewer(db, school):
    return make_portal_user(db, school, "Portal Viewer")


@pytest.fixture
def ptl_outsider(db, school):
    return make_portal_user(db, school, None)


class Outbox:
    """What reached the mail engine, after the email kind's switch: each
    call has ``kwargs`` with ``to``, ``subject`` and ``html_body``."""

    def __init__(self):
        self.call_args_list = []

    @property
    def called(self) -> bool:
        return bool(self.call_args_list)

    def reset_mock(self):
        self.call_args_list.clear()


@pytest.fixture
def sent():
    from types import SimpleNamespace

    box = Outbox()

    def record(to, subject, html_body, *args, **kwargs):
        box.call_args_list.append(
            SimpleNamespace(
                kwargs={"to": to, "subject": subject, "html_body": html_body}
            )
        )

    with patch("tasks.email.send_email", side_effect=record):
        yield box


# ── Shortcuts ─────────────────────────────────────────────────────────────────


def ppost(client, headers, path, body=None, status=200):
    r = client.post(f"{P}{path}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def pget(client, headers, path, expect=200, **params):
    r = client.get(f"{P}{path}", headers=headers, params=params)
    assert r.status_code == expect, r.text
    return r.json()


def last_token(sent, to: str) -> str:
    """The invitation token in the latest email to ``to``."""
    for call in reversed(sent.call_args_list):
        if call.kwargs["to"].lower() == to.lower():
            m = re.search(
                r"/portal/welcome\?token=([^\"<&\s]+)", call.kwargs["html_body"]
            )
            assert m, "the invitation carries its link"
            return m.group(1)
    raise AssertionError(f"no email to {to}")


def accept(client, token, status=200):
    r = client.post(
        f"{P}/public/welcome",
        json={"token": token, "password": PASSWORD, "password_confirm": PASSWORD},
    )
    assert r.status_code == status, r.text
    return r.json()


def family_headers(client, token) -> dict:
    """Accept an invitation and return the family's bearer headers."""
    body = accept(client, token)
    return {"Authorization": f"Bearer {body['access_token']}"}


def partner_id(world, first: str) -> str:
    return world["parents"][first]["partner_id"]


def invite_parent(client, headers, world, first: str, status=200):
    return ppost(
        client,
        headers,
        "/accounts/invite",
        {"partner_id": partner_id(world, first)},
        status,
    )


@pytest.fixture
def kwame(client, ptl_manager, world, sent):
    """Kofi's father, invited and signed in."""
    invite_parent(client, ptl_manager["headers"], world, "Kofi")
    return family_headers(client, last_token(sent, world["emails"]["Kofi"]))


@pytest.fixture
def efua(client, ptl_manager, world, sent):
    """Ama's mother, invited and signed in."""
    invite_parent(client, ptl_manager["headers"], world, "Ama")
    return family_headers(client, last_token(sent, world["emails"]["Ama"]))
