"""
Rate limiting tests.

Each test enables the limiter for the duration of the test and uses a unique
source IP so counters never bleed between test cases.
"""

import uuid

import pytest

from tests.helpers.clients import fresh_client


def _unique_ip() -> str:
    """Generate a unique IPv4 address per test run."""
    n = uuid.uuid4().int
    return f"10.{(n >> 16) % 256}.{(n >> 8) % 256}.{n % 256}"


@pytest.fixture()
def rl_client(app):
    """TestClient with rate limiting temporarily enabled."""
    from core.middlewares import limiter

    original = limiter.enabled
    limiter.enabled = True
    c = fresh_client(app, raise_server_exceptions=False)
    yield c
    c.close()
    limiter.enabled = original


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _hit(client, method, url, n, ip, **kwargs):
    """Send n requests from a given IP; return all responses."""
    headers = {**kwargs.pop("headers", {}), "X-Forwarded-For": ip}
    return [getattr(client, method)(url, headers=headers, **kwargs) for _ in range(n)]


def _assert_not_limited(responses):
    for r in responses:
        assert r.status_code != 429, (
            f"Unexpected 429 on request #{responses.index(r) + 1}"
        )


def _assert_limited(response):
    assert response.status_code == 429
    assert "Retry-After" in response.headers


# ---------------------------------------------------------------------------
# Auth endpoint tests
# ---------------------------------------------------------------------------


class TestLoginRateLimit:
    URL = "/auth/token"
    LIMIT = 10

    def test_allows_up_to_limit(self, rl_client):
        ip = _unique_ip()
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            data={"username": "x@x.com", "password": "wrong"},
        )
        _assert_not_limited(responses)

    def test_blocks_after_limit(self, rl_client):
        ip = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            data={"username": "x@x.com", "password": "wrong"},
        )
        final = rl_client.post(
            self.URL,
            data={"username": "x@x.com", "password": "wrong"},
            headers={"X-Forwarded-For": ip},
        )
        _assert_limited(final)

    def test_different_ips_are_independent(self, rl_client):
        """Counters are per-IP; a second IP must not be blocked."""
        ip_a = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT + 1,
            ip_a,
            data={"username": "x@x.com", "password": "wrong"},
        )
        ip_b = _unique_ip()
        r = rl_client.post(
            self.URL,
            data={"username": "x@x.com", "password": "wrong"},
            headers={"X-Forwarded-For": ip_b},
        )
        assert r.status_code != 429


class TestRegisterRateLimit:
    URL = "/auth/register"
    LIMIT = 5

    def test_allows_up_to_limit(self, rl_client):
        ip = _unique_ip()
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"email": f"{uuid.uuid4().hex}@test.com", "password": "StrongPass1!"},
        )
        _assert_not_limited(responses)

    def test_blocks_after_limit(self, rl_client):
        ip = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"email": f"{uuid.uuid4().hex}@test.com", "password": "StrongPass1!"},
        )
        final = rl_client.post(
            self.URL,
            json={"email": f"{uuid.uuid4().hex}@test.com", "password": "StrongPass1!"},
            headers={"X-Forwarded-For": ip},
        )
        _assert_limited(final)


class TestConfirm2FARateLimit:
    URL = "/auth/confirm-2fa"
    LIMIT = 10

    def test_allows_up_to_limit(self, rl_client):
        ip = _unique_ip()
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"challenge_id": str(uuid.uuid4()), "otp": "000000"},
        )
        _assert_not_limited(responses)

    def test_blocks_after_limit(self, rl_client):
        ip = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"challenge_id": str(uuid.uuid4()), "otp": "000000"},
        )
        final = rl_client.post(
            self.URL,
            json={"challenge_id": str(uuid.uuid4()), "otp": "000000"},
            headers={"X-Forwarded-For": ip},
        )
        _assert_limited(final)


class TestResendOTPRateLimit:
    URL = "/auth/resend-2fa-otp"
    LIMIT = 5

    def test_allows_up_to_limit(self, rl_client):
        ip = _unique_ip()
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"challenge_id": str(uuid.uuid4())},
        )
        _assert_not_limited(responses)

    def test_blocks_after_limit(self, rl_client):
        ip = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"challenge_id": str(uuid.uuid4())},
        )
        final = rl_client.post(
            self.URL,
            json={"challenge_id": str(uuid.uuid4())},
            headers={"X-Forwarded-For": ip},
        )
        _assert_limited(final)


class TestRefreshRateLimit:
    """Refresh is limited per SESSION (refresh cookie), not per IP: one office
    behind a NAT must not share a single small allowance."""

    URL = "/auth/refresh-token"
    LIMIT = 30

    def test_sessions_behind_one_ip_do_not_share_a_budget(self, rl_client):
        ip = _unique_ip()
        # Session A spends its whole allowance (unknown cookie → 401s, which
        # still count).
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            cookies={"kamilora_refresh_token": "session-a"},
        )
        _assert_not_limited(responses)
        _assert_limited(
            rl_client.post(
                self.URL,
                headers={"X-Forwarded-For": ip},
                cookies={"kamilora_refresh_token": "session-a"},
            )
        )
        # Session B on the same IP is unaffected.
        other = rl_client.post(
            self.URL,
            headers={"X-Forwarded-For": ip},
            cookies={"kamilora_refresh_token": "session-b"},
        )
        assert other.status_code != 429


class TestActivateRateLimit:
    URL = "/auth/activate"
    LIMIT = 5

    def test_allows_up_to_limit(self, rl_client):
        ip = _unique_ip()
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"token": "x", "temp_password": "x", "new_password": "ValidPass12!"},
        )
        _assert_not_limited(responses)

    def test_blocks_after_limit(self, rl_client):
        ip = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"token": "x", "temp_password": "x", "new_password": "ValidPass12!"},
        )
        final = rl_client.post(
            self.URL,
            json={"token": "x", "temp_password": "x", "new_password": "ValidPass12!"},
            headers={"X-Forwarded-For": ip},
        )
        _assert_limited(final)


class TestPasswordResetRateLimit:
    URL = "/users/send-password-reset"
    LIMIT = 3

    def test_allows_up_to_limit(self, rl_client):
        ip = _unique_ip()
        responses = _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"email": "x@x.com"},
        )
        _assert_not_limited(responses)

    def test_blocks_after_limit(self, rl_client):
        ip = _unique_ip()
        _hit(
            rl_client,
            "post",
            self.URL,
            self.LIMIT,
            ip,
            json={"email": "x@x.com"},
        )
        final = rl_client.post(
            self.URL,
            json={"email": "x@x.com"},
            headers={"X-Forwarded-For": ip},
        )
        _assert_limited(final)


# ---------------------------------------------------------------------------
# Sanity: rate limiting disabled for the main test suite
# ---------------------------------------------------------------------------


class TestRateLimitingDisabled:
    """Verify RATE_LIMIT_ENABLED=false (set in conftest) makes limits no-ops."""

    def test_login_not_limited_when_disabled(self, client):
        """Regular client (rate limiting off) must never return 429."""
        for _ in range(15):
            r = client.post(
                "/auth/token",
                data={"username": "x@x.com", "password": "wrong"},
            )
            assert r.status_code != 429
