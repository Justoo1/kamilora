"""Tests for AUTH-12: last_login tracking on User model."""

from core.security import generate_otp


def _login(client, email, password):
    return client.post("/auth/token", data={"username": email, "password": password})


class TestLastLoginOnPasswordLogin:
    def test_last_login_set_after_login(self, client, db, verified_user):
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        db.refresh(user)
        assert user.last_login is None

        response = _login(client, verified_user["email"], verified_user["password"])
        assert response.status_code == 200

        db.refresh(user)
        assert user.last_login is not None

    def test_last_login_updates_on_subsequent_login(self, client, db, verified_user):
        from api.v1.users.models import User

        _login(client, verified_user["email"], verified_user["password"])
        user = db.query(User).filter(User.email == verified_user["email"]).first()
        db.refresh(user)
        first_login = user.last_login

        _login(client, verified_user["email"], verified_user["password"])
        db.refresh(user)
        assert user.last_login >= first_login


class TestLastLoginInUserResponse:
    def test_last_login_in_me_endpoint(self, client, db, verified_user):
        login_resp = _login(client, verified_user["email"], verified_user["password"])
        token = login_resp.json()["access_token"]

        response = client.get(
            "/users/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "last_login" in data
        assert data["last_login"] is not None

    def test_last_login_null_before_first_login(
        self, client, db, unique_email, user_password
    ):
        client.post(
            "/auth/register",
            json={"email": unique_email, "password": user_password},
        )
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == unique_email).first()
        otp = generate_otp(user.secret)
        resp = client.post(
            "/auth/verify-email",
            json={"email": unique_email, "otp": otp},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["last_login"] is None
