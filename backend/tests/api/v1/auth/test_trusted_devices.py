"""Trusted browsers: a correct sign-in code with "Trust this browser" ticked
sets an HttpOnly cookie; later password logins presenting it skip the code.

Cookies are passed explicitly (and the client jar cleared) so each test says
exactly which browser it is.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

_TRUSTED = "kamilora_trusted_device"
_REFRESH = "kamilora_refresh_token"

pytestmark = pytest.mark.usefixtures("otp_on")


def _login(client, user, *, password=None, trusted=None):
    client.cookies.clear()
    cookies = {_TRUSTED: trusted} if trusted else None
    return client.post(
        "/auth/token",
        data={"username": user["email"], "password": password or user["password"]},
        cookies=cookies,
    )


def _confirm(client, challenge_id, code, trust):
    resp = client.post(
        "/auth/confirm-2fa",
        json={"challenge_id": challenge_id, "otp": code, "trust_device": trust},
    )
    client.cookies.clear()
    return resp


def _set_cookie_header(resp, name):
    return next(
        (h for h in resp.headers.get_list("set-cookie") if h.startswith(f"{name}=")),
        None,
    )


def _trust_browser(client, user, codes):
    """Full code login with trust ticked; returns (raw cookie token, access token)."""
    challenge = _login(client, user).json()["challenge_id"]
    resp = _confirm(client, challenge, codes[-1], trust=True)
    assert resp.status_code == 200, resp.text
    return resp.cookies.get(_TRUSTED), resp.json()["access_token"]


def _user_row(db, email):
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == email).first()
    db.refresh(user)
    return user


def _email(prefix: str) -> str:
    import uuid

    return f"{prefix}_{uuid.uuid4().hex[:8]}@test.com"


def _make_user(client, db, email, company_id=None):
    from api.v1.users.models import User
    from core.security import generate_otp

    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    row = db.query(User).filter(User.email == email).first()
    client.post(
        "/auth/verify-email", json={"email": email, "otp": generate_otp(row.secret)}
    )
    if company_id is not None:
        row.company_id = company_id
        db.commit()
    return {"email": email, "password": password}


@pytest.fixture
def admin_headers(db, admin_user):
    """Admin bearer minted directly: the shared `admin_headers` logs in
    through /auth/token, which only returns a challenge with OTP on."""
    from tests.helpers.users import bearer

    row = _user_row(db, admin_user["email"])
    return bearer(row.email, row.id)


class TestRegisterTrust:
    def test_trust_sets_secure_httponly_cookie_and_stores_only_a_hash(
        self, client, db, verified_user, codes
    ):
        from api.v1.auth.models import TrustedDevice

        challenge = _login(client, verified_user).json()["challenge_id"]
        resp = client.post(
            "/auth/confirm-2fa",
            json={"challenge_id": challenge, "otp": codes[0], "trust_device": True},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0"},
        )
        client.cookies.clear()
        assert resp.status_code == 200, resp.text

        header = _set_cookie_header(resp, _TRUSTED)
        assert header is not None
        lowered = header.lower()
        assert "httponly" in lowered
        assert f"max-age={30 * 86400}" in lowered
        assert "path=/auth" in lowered or "path=/api/auth" in lowered

        raw = resp.cookies.get(_TRUSTED)
        assert raw and len(raw) >= 60
        assert "trusted_device_token" not in resp.json()

        user = _user_row(db, verified_user["email"])
        rows = db.query(TrustedDevice).filter(TrustedDevice.user_id == user.id).all()
        assert len(rows) == 1
        assert rows[0].token_hash == hashlib.sha256(raw.encode()).hexdigest()
        assert rows[0].token_hash != raw
        assert rows[0].label == "Chrome on Windows"
        expires = rows[0].expires_at
        expires = expires if expires.tzinfo else expires.replace(tzinfo=UTC)
        assert timedelta(days=29) < expires - datetime.now(UTC) <= timedelta(days=30)

    def test_untrusted_confirm_sets_no_cookie(self, client, db, verified_user, codes):
        from api.v1.auth.models import TrustedDevice

        challenge = _login(client, verified_user).json()["challenge_id"]
        resp = _confirm(client, challenge, codes[0], trust=False)
        assert resp.status_code == 200
        assert _set_cookie_header(resp, _TRUSTED) is None
        user = _user_row(db, verified_user["email"])
        assert (
            db.query(TrustedDevice).filter(TrustedDevice.user_id == user.id).count()
            == 0
        )


class TestSkipCode:
    def test_trusted_browser_skips_the_code(
        self, client, verified_user, codes, mock_send_email_fn
    ):
        raw, _ = _trust_browser(client, verified_user, codes)
        mock_send_email_fn.reset_mock()

        resp = _login(client, verified_user, trusted=raw)
        assert resp.status_code == 200, resp.text
        assert resp.json()["access_token"]
        assert resp.cookies.get(_REFRESH)
        assert not mock_send_email_fn.called

    def test_wrong_password_with_trusted_cookie_is_still_refused(
        self, client, db, verified_user, codes
    ):
        raw, _ = _trust_browser(client, verified_user, codes)
        resp = _login(client, verified_user, password="WrongPassword1!", trusted=raw)
        assert resp.status_code == 400
        assert _user_row(db, verified_user["email"]).failed_login_attempts == 1

    def test_locked_account_with_trusted_cookie_is_refused(
        self, client, db, verified_user, codes
    ):
        raw, _ = _trust_browser(client, verified_user, codes)
        user = _user_row(db, verified_user["email"])
        user.is_locked = True
        db.commit()
        assert _login(client, verified_user, trusted=raw).status_code == 403

    def test_garbage_cookie_asks_for_code_and_is_cleared(self, client, verified_user):
        resp = _login(client, verified_user, trusted="not-a-real-token")
        assert resp.status_code == 202
        header = _set_cookie_header(resp, _TRUSTED)
        assert header is not None and "max-age=0" in header.lower()

    def test_expired_cookie_asks_for_code(self, client, db, verified_user, codes):
        from api.v1.auth.models import TrustedDevice

        raw, _ = _trust_browser(client, verified_user, codes)
        row = (
            db.query(TrustedDevice)
            .filter(
                TrustedDevice.token_hash == hashlib.sha256(raw.encode()).hexdigest()
            )
            .first()
        )
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        assert _login(client, verified_user, trusted=raw).status_code == 202

    def test_cookie_trusted_for_another_user_does_not_skip(
        self, client, db, verified_user, codes
    ):
        raw, _ = _trust_browser(client, verified_user, codes)
        other = _make_user(client, db, _email("other_trusted"))
        resp = _login(client, other, trusted=raw)
        assert resp.status_code == 202
        # Still trusted for its own user, so it's left in place.
        assert _set_cookie_header(resp, _TRUSTED) is None

    def test_flag_off_ignores_the_cookie(self, client, verified_user, monkeypatch):
        from core.config import config

        monkeypatch.setattr(config, "LOGIN_OTP_ENABLED", False)
        resp = _login(client, verified_user, trusted="anything")
        assert resp.status_code == 200


class TestManageMyDevices:
    def test_list_marks_current_and_hides_hash(self, client, verified_user, codes):
        raw, access = _trust_browser(client, verified_user, codes)
        resp = client.get(
            "/auth/trusted-devices",
            headers={"Authorization": f"Bearer {access}"},
            cookies={_TRUSTED: raw},
        )
        client.cookies.clear()
        assert resp.status_code == 200
        [device] = resp.json()
        assert device["current"] is True
        assert "token_hash" not in device
        assert raw not in resp.text

    def test_remove_one_then_code_is_needed_again(self, client, verified_user, codes):
        raw, access = _trust_browser(client, verified_user, codes)
        headers = {"Authorization": f"Bearer {access}"}
        [device] = client.get("/auth/trusted-devices", headers=headers).json()

        resp = client.delete(
            f"/auth/trusted-devices/{device['id']}",
            headers=headers,
            cookies={_TRUSTED: raw},
        )
        client.cookies.clear()
        assert resp.status_code == 204
        assert _login(client, verified_user, trusted=raw).status_code == 202

    def test_cannot_remove_someone_elses_device(self, client, db, verified_user, codes):
        raw, access = _trust_browser(client, verified_user, codes)
        [device] = client.get(
            "/auth/trusted-devices", headers={"Authorization": f"Bearer {access}"}
        ).json()

        from tests.helpers.users import bearer

        other = _make_user(client, db, _email("other_remove"))
        other_row = _user_row(db, other["email"])
        resp = client.delete(
            f"/auth/trusted-devices/{device['id']}",
            headers=bearer(other_row.email, other_row.id),
        )
        assert resp.status_code == 404
        assert _login(client, verified_user, trusted=raw).status_code == 200

    def test_remove_all_clears_cookie(self, client, verified_user, codes):
        raw, access = _trust_browser(client, verified_user, codes)
        resp = client.delete(
            "/auth/trusted-devices", headers={"Authorization": f"Bearer {access}"}
        )
        assert resp.status_code == 204
        header = _set_cookie_header(resp, _TRUSTED)
        assert header is not None and "max-age=0" in header.lower()
        assert _login(client, verified_user, trusted=raw).status_code == 202


class TestAdminForget:
    def test_admin_forgets_a_users_devices(
        self, client, db, verified_user, codes, admin_headers, seeded_company
    ):
        raw, _ = _trust_browser(client, verified_user, codes)
        target = _user_row(db, verified_user["email"])
        target.company_id = seeded_company.id
        db.commit()

        resp = client.delete(
            f"/auth/trusted-devices/users/{target.id}", headers=admin_headers
        )
        assert resp.status_code == 204
        assert _login(client, verified_user, trusted=raw).status_code == 202

    def test_admin_cannot_reach_other_company(self, client, db, codes, admin_headers):
        # A separate user with no company (verified_user would be the admin
        # themself — both fixtures share `unique_email`).
        outsider = _make_user(client, db, _email("outsider"))
        raw, _ = _trust_browser(client, outsider, codes)
        target = _user_row(db, outsider["email"])
        resp = client.delete(
            f"/auth/trusted-devices/users/{target.id}", headers=admin_headers
        )
        assert resp.status_code == 404
        assert _login(client, outsider, trusted=raw).status_code == 200

    def test_non_admin_is_refused(self, client, db, verified_user, codes):
        raw, access = _trust_browser(client, verified_user, codes)
        target = _user_row(db, verified_user["email"])
        resp = client.delete(
            f"/auth/trusted-devices/users/{target.id}",
            headers={"Authorization": f"Bearer {access}"},
        )
        assert resp.status_code == 403


class TestAutomaticRevocation:
    def test_password_change_revokes(self, client, verified_user, codes):
        raw, access = _trust_browser(client, verified_user, codes)
        resp = client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "BrandNewPass123!",
                "new_password_confirm": "BrandNewPass123!",
            },
            headers={"Authorization": f"Bearer {access}"},
        )
        assert resp.status_code == 200, resp.text
        relogin = _login(
            client, verified_user, password="BrandNewPass123!", trusted=raw
        )
        assert relogin.status_code == 202

    def test_password_reset_revokes(self, client, db, verified_user, codes):
        from api.v1.users.services import reset_password
        from core.security import generate_confirmation_token

        raw, _ = _trust_browser(client, verified_user, codes)
        reset_password(
            generate_confirmation_token(verified_user["email"]),
            "ResetPassword123!",
            db,
        )
        relogin = _login(
            client, verified_user, password="ResetPassword123!", trusted=raw
        )
        assert relogin.status_code == 202

    def test_deactivation_revokes(
        self, client, db, verified_user, codes, admin_headers
    ):
        from api.v1.auth.models import TrustedDevice

        _trust_browser(client, verified_user, codes)
        target = _user_row(db, verified_user["email"])
        resp = client.patch(
            f"/users/{target.id}", json={"active": False}, headers=admin_headers
        )
        assert resp.status_code == 200, resp.text
        db.expire_all()
        live = (
            db.query(TrustedDevice)
            .filter(
                TrustedDevice.user_id == target.id, TrustedDevice.revoked_at.is_(None)
            )
            .count()
        )
        assert live == 0
