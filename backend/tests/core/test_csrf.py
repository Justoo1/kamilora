"""
CSRF protection middleware tests.

The global test suite disables CSRF via CSRF_ENABLED=false in conftest.py so
existing tests are unaffected. This module enables CSRF locally for each test
class/function using the csrf_client fixture, mirroring the pattern used in
test_rate_limiting.py for rate-limit tests.
"""

import pytest

from tests.helpers.clients import fresh_client

_CSRF_COOKIE = "kamilora_csrf_token"
_CSRF_HEADER = "X-CSRF-Token"


@pytest.fixture()
def csrf_client(app):
    """TestClient with CSRF protection temporarily enabled.

    Mutates the class-level config attribute and restores it on teardown,
    so parallel test runs are unaffected.
    """
    from core.config import config

    original = config.CSRF_ENABLED
    config.CSRF_ENABLED = True
    c = fresh_client(app, raise_server_exceptions=False)
    yield c
    c.close()
    config.CSRF_ENABLED = original


def _login(client, email: str, password: str) -> tuple[str, str]:
    """Log in and return (access_token, csrf_token).

    POST /auth/token is CSRF-exempt (bootstrap path), so this always succeeds
    regardless of whether CSRF is enabled.
    """
    resp = client.post("/auth/token", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # csrf_token is available both in the JSON body and in the cookie jar
    csrf_token = resp.cookies.get(_CSRF_COOKIE) or body.get("csrf_token")
    assert csrf_token, "No CSRF token received after login"
    return body["access_token"], csrf_token


# ── Core blocking behaviour ────────────────────────────────────────────────────


class TestCSRFBlocking:
    def test_delete_without_csrf_header_returns_403(
        self, csrf_client, verified_user, db
    ):
        """
        Core requirement: DELETE /users/delete/{id} with a valid Bearer token
        but NO X-CSRF-Token header must return 403 Forbidden — even though the
        auth cookie IS present in the TestClient's cookie jar from login.
        """
        access_token, _csrf = _login(
            csrf_client, verified_user["email"], verified_user["password"]
        )
        auth_headers = {"Authorization": f"Bearer {access_token}"}

        me = csrf_client.get("/users/me", headers=auth_headers)
        assert me.status_code == 200, me.text
        user_id = me.json()["id"]

        # kamilora_refresh_token cookie IS present (set during login).
        # Bearer token IS valid. X-CSRF-Token header is ABSENT.
        resp = csrf_client.delete(f"/users/delete/{user_id}", headers=auth_headers)

        assert resp.status_code == 403
        assert resp.json()["detail"] == "CSRF token missing"

    def test_delete_with_wrong_csrf_token_returns_403(
        self, csrf_client, verified_user, db
    ):
        """Sending a CSRF header that does not match the cookie returns 403 with 'invalid' detail."""
        access_token, _real_csrf = _login(
            csrf_client, verified_user["email"], verified_user["password"]
        )
        me = csrf_client.get(
            "/users/me", headers={"Authorization": f"Bearer {access_token}"}
        )
        assert me.status_code == 200
        user_id = me.json()["id"]

        # Cookie jar holds the real kamilora_csrf_token from login.
        # We send a deliberately wrong value in the header.
        resp = csrf_client.delete(
            f"/users/delete/{user_id}",
            headers={
                "Authorization": f"Bearer {access_token}",
                _CSRF_HEADER: "not-the-right-token",
            },
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "CSRF token invalid"

    def test_delete_with_valid_csrf_token_succeeds(
        self, csrf_client, verified_user, db
    ):
        """DELETE with a valid Bearer token AND the matching X-CSRF-Token succeeds."""
        access_token, csrf_token = _login(
            csrf_client, verified_user["email"], verified_user["password"]
        )
        me = csrf_client.get(
            "/users/me", headers={"Authorization": f"Bearer {access_token}"}
        )
        assert me.status_code == 200
        user_id = me.json()["id"]

        resp = csrf_client.delete(
            f"/users/delete/{user_id}",
            headers={
                "Authorization": f"Bearer {access_token}",
                _CSRF_HEADER: csrf_token,
            },
        )
        assert resp.status_code == 200

    def test_post_without_csrf_header_returns_403(self, csrf_client, verified_user, db):
        """Non-exempt POST endpoints (e.g. /users/change-password) are also blocked."""
        access_token, _csrf = _login(
            csrf_client, verified_user["email"], verified_user["password"]
        )
        resp = csrf_client.post(
            "/users/change-password",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "current_password": verified_user["password"],
                "new_password": "NewSecurePass1!",
            },
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "CSRF token missing"


# ── Exempt paths ──────────────────────────────────────────────────────────────


class TestCSRFExemptPaths:
    def test_login_exempt_from_csrf(self, csrf_client):
        """POST /auth/token must not be blocked by CSRF (it has no token yet)."""
        resp = csrf_client.post(
            "/auth/token",
            data={"username": "nobody@example.com", "password": "wrong"},
        )
        # 400 / 401 / 422 from bad credentials — NOT 403 from CSRF
        assert resp.status_code != 403

    def test_options_preflight_never_blocked(self, csrf_client):
        """OPTIONS (CORS preflight) is a safe method and must never be CSRF-blocked."""
        resp = csrf_client.options("/users/me")
        assert resp.status_code != 403

    def test_get_requests_never_blocked(self, csrf_client, verified_user, db):
        """GET requests are safe methods — CSRF middleware must pass them through."""
        access_token, _ = _login(
            csrf_client, verified_user["email"], verified_user["password"]
        )
        resp = csrf_client.get(
            "/users/me", headers={"Authorization": f"Bearer {access_token}"}
        )
        assert resp.status_code == 200

    def test_csrf_token_endpoint_reachable_without_token(self, csrf_client):
        """GET /auth/csrf-token is itself exempt and always returns 200."""
        resp = csrf_client.get("/auth/csrf-token")
        assert resp.status_code == 200
        assert "csrf_token" in resp.json()


# ── Token issuance ────────────────────────────────────────────────────────────


class TestCSRFTokenIssuance:
    def test_login_sets_csrf_cookie(self, csrf_client, verified_user):
        """POST /auth/token response must set the kamilora_csrf_token cookie."""
        resp = csrf_client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert resp.status_code == 200
        assert resp.cookies.get(_CSRF_COOKIE) is not None

    def test_login_returns_csrf_token_in_body(self, csrf_client, verified_user):
        """POST /auth/token JSON body must include a non-null csrf_token field."""
        resp = csrf_client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "csrf_token" in data
        assert data["csrf_token"] is not None

    def test_csrf_cookie_matches_body_value(self, csrf_client, verified_user):
        """The csrf_token in the JSON body must equal the kamilora_csrf_token cookie value."""
        resp = csrf_client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert resp.status_code == 200
        assert resp.cookies.get(_CSRF_COOKIE) == resp.json()["csrf_token"]

    def test_csrf_token_endpoint_returns_and_sets_cookie(self, csrf_client):
        """GET /auth/csrf-token returns token in body and sets matching cookie."""
        resp = csrf_client.get("/auth/csrf-token")
        assert resp.status_code == 200
        body = resp.json()
        assert "csrf_token" in body
        assert resp.cookies.get(_CSRF_COOKIE) == body["csrf_token"]

    def test_refresh_rotates_csrf_token(self, csrf_client, verified_user, db):
        """POST /auth/refresh-token issues a new CSRF token alongside the new access token."""
        # Login — captures initial CSRF token
        login_resp = csrf_client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert login_resp.status_code == 200
        initial_csrf = login_resp.json()["csrf_token"]

        # Refresh — POST /auth/refresh-token is CSRF-checked;
        # the cookie jar already holds the token from login so this should pass.
        refresh_resp = csrf_client.post(
            "/auth/refresh-token",
            headers={_CSRF_HEADER: initial_csrf},
        )
        assert refresh_resp.status_code == 200
        new_csrf = refresh_resp.json().get("csrf_token")
        assert new_csrf is not None
        # A fresh token is issued on every rotation
        assert new_csrf != initial_csrf


# ── Feature-flag guard ────────────────────────────────────────────────────────


class TestCSRFDisabledByDefault:
    def test_existing_tests_unaffected(self, client, verified_user, db):
        """
        The global 'client' fixture has CSRF disabled (CSRF_ENABLED=false in conftest).
        DELETE must succeed without an X-CSRF-Token header, verifying that the feature
        flag correctly protects all existing tests from breakage.
        """
        login = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        access_token = login.json()["access_token"]
        me = client.get(
            "/users/me", headers={"Authorization": f"Bearer {access_token}"}
        ).json()
        user_id = me["id"]

        resp = client.delete(
            f"/users/delete/{user_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert resp.status_code == 200
