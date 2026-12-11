from unittest.mock import MagicMock, patch

_COOKIE = "kamilora_refresh_token"


class TestSSORedirect:
    def test_redirect_to_microsoft(self, client):
        """GET /auth/sso/microsoft redirects to Microsoft."""
        response = client.get("/auth/sso/microsoft", follow_redirects=False)
        assert response.status_code in (302, 307)
        location = response.headers.get("location", "")
        assert "login.microsoftonline.com" in location

    def test_redirect_contains_required_params(self, client):
        """Redirect URL contains openid, email, profile scopes and state."""
        response = client.get("/auth/sso/microsoft", follow_redirects=False)
        location = response.headers.get("location", "")
        assert "openid" in location
        assert "state=" in location
        assert "response_type=code" in location


class TestSSOCallback:
    def _make_claims(self, email="test@example.org", tid=None):
        from core.config import config

        return {
            "email": email,
            "preferred_username": email,
            "tid": tid or config.AZURE_TENANT_ID or "test-tenant",
            "aud": config.AZURE_CLIENT_ID or "test-client",
            "iss": f"https://login.microsoftonline.com/{config.AZURE_TENANT_ID or 'test-tenant'}/v2.0",
            "exp": 9999999999,
            "iat": 1000000000,
        }

    def _valid_state(self):
        from api.v1.auth.service import _sso_serializer

        return _sso_serializer.dumps("sso")

    def test_unprovisioned_email_returns_403(self, client):
        """Email from Azure not in internal DB returns 403."""
        with (
            patch("api.v1.auth.service._validate_id_token") as mock_validate,
            patch("api.v1.auth.service.httpx.post") as mock_post,
        ):
            mock_validate.return_value = self._make_claims("nobody@nowhere.com")
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"id_token": "fake.token.here"}
            mock_post.return_value = mock_resp

            state = self._valid_state()
            resp = client.get(f"/auth/sso/microsoft/callback?code=abc&state={state}")
            assert resp.status_code == 403
            assert "not provisioned" in resp.json()["message"]

    def test_inactive_user_returns_403(self, client, db):
        """Valid Azure email but inactive account returns 403."""
        from uuid import uuid4

        from api.v1.users.models import User
        from core.security import create_new_user_secret, encrypt_secret

        email = f"inactive_{uuid4().hex[:6]}@example.org"
        u = User(
            id=uuid4(),
            email=email,
            password=None,
            sso_only=True,
            email_verified=True,
            active=False,
            secret=encrypt_secret(create_new_user_secret()),
        )
        db.add(u)
        db.commit()

        with (
            patch("api.v1.auth.service._validate_id_token") as mock_validate,
            patch("api.v1.auth.service.httpx.post") as mock_post,
        ):
            mock_validate.return_value = self._make_claims(email)
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"id_token": "fake.token"}
            mock_post.return_value = mock_resp

            state = self._valid_state()
            resp = client.get(f"/auth/sso/microsoft/callback?code=abc&state={state}")
            assert resp.status_code == 403
            assert "disabled" in resp.json()["message"]

    def test_wrong_tenant_rejected(self, client):
        """id_token with wrong tid claim returns 401."""
        with (
            patch("api.v1.auth.service.PyJWKClient") as mock_jwks_client,
            patch("api.v1.auth.service.jwt.decode") as mock_decode,
            patch("api.v1.auth.service.httpx.post") as mock_post,
        ):
            mock_signing_key = MagicMock()
            mock_jwks_client.return_value.get_signing_key_from_jwt.return_value = (
                mock_signing_key
            )
            mock_decode.return_value = {**self._make_claims(), "tid": "wrong-tenant"}
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"id_token": "fake.token"}
            mock_post.return_value = mock_resp

            state = self._valid_state()
            resp = client.get(f"/auth/sso/microsoft/callback?code=abc&state={state}")
            assert resp.status_code == 401

    def test_invalid_state_returns_400(self, client):
        """Tampered CSRF state returns 400."""
        resp = client.get("/auth/sso/microsoft/callback?code=abc&state=tampered-state")
        assert resp.status_code == 400
        assert "SSO state" in resp.json()["message"]

    def test_valid_provisioned_user_redirects_with_access_token(self, client, db):
        """
        Valid Azure callback redirects to the frontend SSO page.

        SEC-009: The refresh_token is delivered via an HttpOnly cookie,
        not as a query param in the redirect URL. Only the access_token
        appears in the Location header so the frontend can store it in memory.
        """
        from uuid import uuid4

        from api.v1.user_profiles.models import UserProfile
        from api.v1.users.models import User
        from core.security import create_new_user_secret, encrypt_secret

        email = f"sso_{uuid4().hex[:6]}@example.org"
        u = User(
            id=uuid4(),
            email=email,
            password=None,
            sso_only=True,
            email_verified=True,
            active=True,
            secret=encrypt_secret(create_new_user_secret()),
        )
        db.add(u)
        db.flush()
        db.add(UserProfile(user_id=u.id, full_name="SSO User"))
        db.commit()

        with (
            patch("api.v1.auth.service._validate_id_token") as mock_validate,
            patch("api.v1.auth.service.httpx.post") as mock_post,
        ):
            mock_validate.return_value = self._make_claims(email)
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"id_token": "fake.token"}
            mock_post.return_value = mock_resp

            state = self._valid_state()
            resp = client.get(
                f"/auth/sso/microsoft/callback?code=abc&state={state}",
                follow_redirects=False,
            )

        # SEC-009: response must be a redirect, not a JSON body
        assert resp.status_code == 302
        location = resp.headers["location"]

        # access_token is passed in the URL so the frontend can store it in memory
        assert "access_token=" in location

        # refresh_token must NOT appear in the URL (it's in the cookie)
        assert "refresh_token" not in location

        # HttpOnly refresh token cookie must be set
        assert resp.cookies.get(_COOKIE) is not None

    def test_sso_callback_refresh_cookie_is_httponly(self, client, db):
        """The Set-Cookie header for the SSO refresh token carries HttpOnly."""
        from uuid import uuid4

        from api.v1.user_profiles.models import UserProfile
        from api.v1.users.models import User
        from core.security import create_new_user_secret, encrypt_secret

        email = f"sso_honly_{uuid4().hex[:6]}@example.org"
        u = User(
            id=uuid4(),
            email=email,
            password=None,
            sso_only=True,
            email_verified=True,
            active=True,
            secret=encrypt_secret(create_new_user_secret()),
        )
        db.add(u)
        db.flush()
        db.add(UserProfile(user_id=u.id, full_name="SSO User"))
        db.commit()

        with (
            patch("api.v1.auth.service._validate_id_token") as mock_validate,
            patch("api.v1.auth.service.httpx.post") as mock_post,
        ):
            mock_validate.return_value = self._make_claims(email)
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"id_token": "fake.token"}
            mock_post.return_value = mock_resp

            state = self._valid_state()
            resp = client.get(
                f"/auth/sso/microsoft/callback?code=abc&state={state}",
                follow_redirects=False,
            )

        set_cookie = resp.headers.get("set-cookie", "")
        assert "httponly" in set_cookie.lower()

    def test_sso_only_user_cannot_use_password_login(self, client, db):
        """SSO-only user is blocked from POST /auth/token."""
        from uuid import uuid4

        from api.v1.users.models import User
        from core.security import create_new_user_secret, encrypt_secret

        email = f"sso_block_{uuid4().hex[:6]}@example.org"
        u = User(
            id=uuid4(),
            email=email,
            password=None,
            sso_only=True,
            email_verified=True,
            active=True,
            secret=encrypt_secret(create_new_user_secret()),
        )
        db.add(u)
        db.commit()

        resp = client.post(
            "/auth/token",
            data={"username": email, "password": "anything"},
        )
        assert resp.status_code == 400

    def test_token_exchange_failure_returns_502(self, client):
        """Azure token endpoint returning non-200 results in 502."""
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.json.return_value = {"error": "invalid_grant"}

        with patch("api.v1.auth.service.httpx.post", return_value=mock_resp):
            state = self._valid_state()
            resp = client.get(f"/auth/sso/microsoft/callback?code=bad&state={state}")
        assert resp.status_code == 502
        assert "exchange" in resp.json()["message"].lower()

    def test_missing_id_token_returns_502(self, client):
        """Azure response without id_token results in 502."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"access_token": "something"}  # no id_token

        with patch("api.v1.auth.service.httpx.post", return_value=mock_resp):
            state = self._valid_state()
            resp = client.get(f"/auth/sso/microsoft/callback?code=abc&state={state}")
        assert resp.status_code == 502
        assert "identity token" in resp.json()["message"].lower()

    def test_missing_code_param_returns_422(self, client):
        """Callback without code query param returns 422."""
        state = self._valid_state()
        resp = client.get(f"/auth/sso/microsoft/callback?state={state}")
        assert resp.status_code == 422
