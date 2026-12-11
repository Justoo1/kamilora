"""GET /users/directory — the name-and-email picker source (NAP-201).

The defect this closes: every user picker in the product read `/users/all`,
which is gated on the `users` app right. A module role such as
`partners: Contact Admin` holds no `users` group, so the partner Linked User
picker 403'd and rendered empty with no error.

Two properties carry the fix, and both are asserted below:

* the gate is authentication + a tenant, not an app right — so a module role
  can use it (`test_module_role_can_read_the_directory`), and
* the payload is narrow enough for that to be safe
  (`test_response_carries_only_directory_fields`).

Tenant scoping is asserted at both layers. The endpoint is unpaginated, so
unlike `/users/all` an absence assertion here is a real window onto the query
rather than one page of it.
"""

import uuid

import pytest

from api.v1.company.models import Company
from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.users.models import User
from api.v1.users.services import get_user_directory
from core.security import generate_otp

DIRECTORY_FIELDS = {"id", "email", "full_name", "active"}


def _tenant_with_users(db):
    """A fresh company holding one active and one deactivated user."""
    company = Company(id=uuid.uuid4(), company_name=f"Dir {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.flush()
    live = User(
        id=uuid.uuid4(),
        email=f"live-{uuid.uuid4().hex[:8]}@example.com",
        active=True,
        company_id=company.id,
    )
    dormant = User(
        id=uuid.uuid4(),
        email=f"dormant-{uuid.uuid4().hex[:8]}@example.com",
        active=False,
        company_id=company.id,
    )
    db.add_all([live, dormant])
    db.commit()
    return company, live, dormant


@pytest.fixture
def module_role_headers(client, db, seeded_company):
    """A verified in-tenant user holding `partners: Contact Admin` and nothing
    on the `users` app — the exact shape of caller that used to be refused."""
    email = f"dir_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "partners",
            SecurityGroup.name == "Contact Admin",
        )
        .first()
    )
    assert group is not None, "partners groups should be auto-synced at startup"

    user.company_id = seeded_company.id
    db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id))
    db.commit()

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


class TestDirectoryQuery:
    def test_returns_only_the_callers_tenant(self, db):
        company, live, dormant = _tenant_with_users(db)
        _, outsider, _ = _tenant_with_users(db)

        emails = {u.email for u in get_user_directory(db, company_id=company.id)}
        assert emails == {live.email, dormant.email}
        assert outsider.email not in emails

    def test_active_only_drops_deactivated_users(self, db):
        company, live, _ = _tenant_with_users(db)

        emails = {
            u.email
            for u in get_user_directory(db, company_id=company.id, active_only=True)
        }
        assert emails == {live.email}

    def test_defaults_to_including_deactivated_users(self, db):
        company, _, dormant = _tenant_with_users(db)

        emails = {u.email for u in get_user_directory(db, company_id=company.id)}
        assert dormant.email in emails


class TestDirectoryEndpoint:
    def test_module_role_can_read_the_directory(self, client, module_role_headers):
        """The regression. A Contact Admin holds no `users` group."""
        response = client.get("/users/directory", headers=module_role_headers)
        assert response.status_code == 200, response.text
        assert isinstance(response.json(), list)
        assert len(response.json()) >= 1

    def test_the_same_caller_is_still_refused_by_users_all(
        self, client, module_role_headers
    ):
        """Pins the difference the fix relies on: the narrow endpoint opened up,
        the administrative one did not."""
        assert client.get("/users/all", headers=module_role_headers).status_code == 403

    def test_response_carries_only_directory_fields(self, client, module_role_headers):
        """What makes the open gate safe. Groups, is_admin, lock state and
        verification state must not travel on this route."""
        response = client.get("/users/directory", headers=module_role_headers)
        assert response.status_code == 200
        for entry in response.json():
            assert set(entry) == DIRECTORY_FIELDS

    def test_the_caller_can_find_themselves(
        self, client, db, module_role_headers, seeded_company
    ):
        response = client.get("/users/directory", headers=module_role_headers)
        listed = {e["email"] for e in response.json()}
        in_tenant = {
            row[0]
            for row in db.query(User.email)
            .filter(User.company_id == seeded_company.id)
            .all()
        }
        assert listed == in_tenant

    def test_other_tenants_never_appear(self, client, db, module_role_headers):
        _, outsider, _ = _tenant_with_users(db)

        response = client.get("/users/directory", headers=module_role_headers)
        assert response.status_code == 200
        assert outsider.email not in {e["email"] for e in response.json()}

    def test_active_only_is_honoured_over_http(self, client, module_role_headers):
        response = client.get(
            "/users/directory?active_only=true", headers=module_role_headers
        )
        assert response.status_code == 200
        assert all(e["active"] for e in response.json())

    def test_unauthenticated_is_refused(self, client):
        assert client.get("/users/directory").status_code in (401, 403)

    def test_caller_without_a_company_is_refused(
        self, client, companyless_directory_headers
    ):
        response = client.get("/users/directory", headers=companyless_directory_headers)
        assert response.status_code == 403


@pytest.fixture
def companyless_directory_headers(client, db):
    """A verified user with no tenant. `CurrentCompany` must still refuse them —
    an open app-right gate is not an open tenant gate."""
    email = f"nocompany_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = None
    db.commit()

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
