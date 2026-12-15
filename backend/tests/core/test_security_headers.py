"""Tests for AUTH-6: Security headers middleware and tightened CORS."""

from core.config import config

EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "accelerometer=(), autoplay=(), camera=(), encrypted-media=(), fullscreen=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), midi=(), payment=(), picture-in-picture=(), publickey-credentials-get=(), sync-xhr=(), usb=(), xr-spatial-tracking=(), interest-cohort=()",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none';",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "cross-origin-embedder-policy": "require-corp",
}


class TestSecurityHeadersOnAuthEndpoints:
    """Security headers must appear on every response, including errors."""

    def test_headers_on_failed_login(self, client):
        resp = client.post(
            "/auth/token",
            data={"username": "nobody@test.com", "password": "wrong"},
        )
        for header, value in EXPECTED_HEADERS.items():
            assert resp.headers.get(header) == value, f"Missing or wrong: {header}"

    def test_headers_on_register(self, client):
        resp = client.post(
            "/auth/register",
            json={"email": "headertest@test.com", "password": "TestPass123!"},
        )
        for header, value in EXPECTED_HEADERS.items():
            assert resp.headers.get(header) == value, f"Missing or wrong: {header}"

    def test_headers_on_health(self, client):
        resp = client.get("/health")
        for header, value in EXPECTED_HEADERS.items():
            assert resp.headers.get(header) == value, f"Missing or wrong: {header}"

    def test_no_hsts_over_plain_http(self, client):
        """HSTS must not be sent when the request arrived over plain HTTP."""
        resp = client.get("/health")
        assert resp.headers.get("strict-transport-security") is None

    def test_hsts_sent_when_forwarded_proto_is_https(self, client):
        """SEC-016: HSTS must be present whenever the request is over HTTPS,
        regardless of DEBUG flag."""
        resp = client.get("/health", headers={"X-Forwarded-Proto": "https"})
        assert resp.headers.get("strict-transport-security") == (
            "max-age=31536000; includeSubDomains; preload"
        )


class TestTightenedCORS:
    """CORS should use explicit methods and headers, not wildcards."""

    def test_preflight_allows_post(self, client):
        resp = client.options(
            "/auth/token",
            headers={
                "Origin": config.ALLOWED_ORIGINS[0],
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Content-Type",
            },
        )
        allowed = resp.headers.get("access-control-allow-methods", "")
        assert "POST" in allowed

    def test_preflight_allows_explicit_headers(self, client):
        resp = client.options(
            "/auth/token",
            headers={
                "Origin": config.ALLOWED_ORIGINS[0],
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Content-Type",
            },
        )
        allowed = resp.headers.get("access-control-allow-headers", "")
        assert "authorization" in allowed.lower()
        assert "content-type" in allowed.lower()
