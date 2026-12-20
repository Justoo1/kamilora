"""Tests for AUTH-11: login audit trail / event logging."""

from core.security import generate_otp

_COOKIE = "kamilora_refresh_token"


def _login(client, email, password, **kwargs):
    return client.post(
        "/auth/token", data={"username": email, "password": password}, **kwargs
    )


class TestLoginSuccessEvent:
    def test_login_creates_event(self, client, db, verified_user):
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        response = _login(client, verified_user["email"], verified_user["password"])
        assert response.status_code == 200

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id, AuthEvent.event_type == "login_success"
            )
            .order_by(AuthEvent.created_at.desc())
            .first()
        )
        assert event is not None
        assert event.ip_address is not None


class TestLoginFailureEvent:
    def test_wrong_password_creates_event(self, client, db, verified_user):
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        _login(client, verified_user["email"], "WrongPassword123!")

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id, AuthEvent.event_type == "login_failure"
            )
            .first()
        )
        assert event is not None


class TestAccountLockedEvent:
    def test_lockout_creates_event(self, client, db, verified_user):
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        for _ in range(5):
            _login(client, verified_user["email"], "WrongPassword123!")

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id, AuthEvent.event_type == "account_locked"
            )
            .first()
        )
        assert event is not None


class TestLogoutEvent:
    def test_logout_creates_event(self, client, db, verified_user):
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        login_resp = _login(client, verified_user["email"], verified_user["password"])
        refresh_token = login_resp.cookies.get(_COOKIE)

        client.post("/auth/logout", cookies={_COOKIE: refresh_token})

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(AuthEvent.user_id == user.id, AuthEvent.event_type == "logout")
            .first()
        )
        assert event is not None


class TestTokenRefreshedEvent:
    def test_refresh_creates_event(self, client, db, verified_user):
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        login_resp = _login(client, verified_user["email"], verified_user["password"])
        refresh_token = login_resp.cookies.get(_COOKIE)

        resp = client.post("/auth/refresh-token", cookies={_COOKIE: refresh_token})
        assert resp.status_code == 200

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id, AuthEvent.event_type == "token_refreshed"
            )
            .first()
        )
        assert event is not None


class TestPasswordChangedEvent:
    def test_change_password_creates_event(self, client, db, verified_user):
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        login_resp = _login(client, verified_user["email"], verified_user["password"])
        token = login_resp.json()["access_token"]

        client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "NewSecurePass456!",
                "new_password_confirm": "NewSecurePass456!",
            },
            headers={"Authorization": f"Bearer {token}"},
        )

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id, AuthEvent.event_type == "password_changed"
            )
            .first()
        )
        assert event is not None


class TestGroupChangedEvent:
    def test_add_groups_creates_event(self, client, db, admin_user, admin_auth_headers):
        from uuid import uuid4

        from api.v1.auth.audit import AuthEvent
        from api.v1.security_groups.models import SecurityGroup
        from api.v1.users.models import User

        email = f"grp_test_{uuid4().hex[:6]}@test.com"
        client.post(
            "/auth/register",
            json={"email": email, "password": "TestPassword123!"},
        )
        user = db.query(User).filter(User.email == email).first()
        otp = generate_otp(user.secret)
        client.post("/auth/verify-email", json={"email": email, "otp": otp})
        db.refresh(user)
        # An administrator reaches only their own company's accounts.
        user.company_id = (
            db.query(User.company_id).filter(User.email == admin_user["email"]).scalar()
        )
        db.commit()

        group = SecurityGroup(
            id=uuid4(),
            name=f"test_group_{uuid4().hex[:6]}",
            app_name="test_app",
            permissions="read",
        )
        db.add(group)
        db.commit()

        client.patch(
            f"/users/add-to-groups/{user.id}",
            json={"group_ids": [str(group.id)]},
            headers=admin_auth_headers,
        )

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id, AuthEvent.event_type == "group_changed"
            )
            .first()
        )
        assert event is not None
        assert event.detail["action"] == "add"
        assert event.detail["actor_id"] is not None


class TestEventsEndpoints:
    def test_get_my_events(self, client, db, verified_user):
        login_resp = _login(client, verified_user["email"], verified_user["password"])
        token = login_resp.json()["access_token"]

        resp = client.get(
            "/auth/events/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        events = resp.json()
        assert isinstance(events, list)
        assert len(events) >= 1
        assert events[0]["event_type"] == "login_success"

    def test_get_my_events_unauthenticated(self, client):
        resp = client.get("/auth/events/me")
        assert resp.status_code == 401

    def test_admin_get_user_events(self, client, db, admin_auth_headers, verified_user):
        from api.v1.users.models import User

        _login(client, verified_user["email"], verified_user["password"])

        user = db.query(User).filter(User.email == verified_user["email"]).first()

        resp = client.get(
            f"/auth/events/{user.id}",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200
        events = resp.json()
        assert isinstance(events, list)
        assert len(events) >= 1

    def test_non_admin_cannot_get_other_user_events(
        self, client, db, verified_user, auth_headers
    ):
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()

        resp = client.get(
            f"/auth/events/{user.id}",
            headers=auth_headers,
        )
        assert resp.status_code == 403
