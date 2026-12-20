"""Admin-only section on the user form: an allowed sign-in IP list, set
through PATCH /users/{id} (users/services.py::update_user)."""

import uuid

import pytest

from api.v1.auth.audit import AuthEvent, EventType
from api.v1.users.models import User


@pytest.fixture
def admin_headers(client, db, privileged_user, seeded_company):
    """`privileged_user` only grants a generic group — PATCH /users/{id} is
    gated by `require_admin` (the raw `is_admin` column), so flip it here the
    same way test_users.py's own admin tests do."""
    user = db.query(User).filter(User.email == privileged_user["email"]).first()
    user.is_admin = True
    user.company_id = seeded_company.id
    db.commit()

    login = client.post(
        "/auth/token",
        data={
            "username": privileged_user["email"],
            "password": privileged_user["password"],
        },
    )
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def target_user(db, fresh_email, seeded_company):
    """A second, unrelated account to edit — a distinct email from the
    admin's own, so the two accounts never collide. In the admin's company:
    an administrator reaches only their own school's accounts (Phase 15)."""
    user = User(
        id=uuid.uuid4(), email=fresh_email, active=True, company_id=seeded_company.id
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


class TestUpdateAllowedIps:
    def test_admin_can_set_allowed_ips(self, client, db, admin_headers, target_user):
        resp = client.patch(
            f"/users/{target_user.id}",
            json={"allowed_ips": ["203.0.113.5", "10.0.0.0/8"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert sorted(resp.json()["allowed_ips"]) == ["10.0.0.0/8", "203.0.113.5"]

        db.refresh(target_user)
        assert sorted(target_user.allowed_ips) == ["10.0.0.0/8", "203.0.113.5"]

    def test_invalid_entry_is_rejected_with_a_field_message(
        self, client, admin_headers, target_user
    ):
        resp = client.patch(
            f"/users/{target_user.id}",
            json={"allowed_ips": ["not-an-ip"]},
            headers=admin_headers,
        )
        assert resp.status_code == 422, resp.text
        assert "allowed_ips" in resp.json()["details"]["fields"]

    def test_clearing_the_list_removes_the_restriction(
        self, client, db, admin_headers, target_user
    ):
        target_user.allowed_ips = ["203.0.113.5"]
        db.commit()

        resp = client.patch(
            f"/users/{target_user.id}", json={"allowed_ips": []}, headers=admin_headers
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["allowed_ips"] is None

        db.refresh(target_user)
        assert target_user.allowed_ips is None

    def test_omitting_the_field_leaves_it_untouched(
        self, client, db, admin_headers, target_user
    ):
        target_user.allowed_ips = ["203.0.113.5"]
        db.commit()

        resp = client.patch(
            f"/users/{target_user.id}",
            json={"full_name": "Renamed"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text

        db.refresh(target_user)
        assert target_user.allowed_ips == ["203.0.113.5"]

    def test_change_is_logged_to_the_audit_trail(
        self, client, db, admin_headers, target_user
    ):
        resp = client.patch(
            f"/users/{target_user.id}",
            json={"allowed_ips": ["203.0.113.5"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == target_user.id,
                AuthEvent.event_type == EventType.ip_allowlist_changed,
            )
            .first()
        )
        assert event is not None
        assert event.detail["allowed_ips"] == ["203.0.113.5"]

    def test_non_admin_cannot_set_allowed_ips(self, client, auth_token, target_user):
        resp = client.patch(
            f"/users/{target_user.id}",
            json={"allowed_ips": ["203.0.113.5"]},
            headers={"Authorization": f"Bearer {auth_token}"},
        )
        assert resp.status_code == 403
