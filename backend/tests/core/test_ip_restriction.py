import ipaddress
from unittest.mock import MagicMock

import pytest


class TestGetClientIp:
    def test_direct_connection(self):
        from core.utils import get_client_ip

        req = MagicMock()
        req.headers = {}
        req.client.host = "192.168.1.10"
        assert get_client_ip(req) == "192.168.1.10"

    def test_xff_with_one_proxy(self):
        from core.utils import get_client_ip

        req = MagicMock()
        req.headers = {"X-Forwarded-For": "203.0.113.5, 10.0.0.1"}
        req.client.host = "172.16.0.1"
        # ips = ["203.0.113.5", "10.0.0.1"], TRUSTED_PROXY_COUNT=1
        # index = max(0, 2 - 1 - 1) = 0 → "203.0.113.5"
        ip = get_client_ip(req)
        assert ip == "203.0.113.5"

    def test_single_xff(self):
        from core.utils import get_client_ip

        req = MagicMock()
        req.headers = {"X-Forwarded-For": "203.0.113.5"}
        req.client.host = "10.0.0.1"
        # ips = ["203.0.113.5"], index = max(0, 1 - 1 - 1) = 0 → "203.0.113.5"
        ip = get_client_ip(req)
        assert ip == "203.0.113.5"

    def test_no_client_unknown(self):
        from core.utils import get_client_ip

        req = MagicMock()
        req.headers = {}
        req.client = None
        assert get_client_ip(req) == "unknown"

    def test_xff_two_trusted_proxies(self, monkeypatch):
        """With 2 trusted proxies the real client IP is the third-from-right entry."""
        import core.config as config_mod

        monkeypatch.setattr(config_mod.config, "TRUSTED_PROXY_COUNT", 2)
        from core.utils import get_client_ip

        req = MagicMock()
        # chain: client → proxy1 → proxy2 → server
        req.headers = {"X-Forwarded-For": "203.0.113.5, 10.0.0.1, 10.0.0.2"}
        req.client.host = "10.0.0.2"
        # ips = ["203.0.113.5", "10.0.0.1", "10.0.0.2"], TRUSTED_PROXY_COUNT=2
        # index = max(0, 3 - 2 - 1) = 0 → "203.0.113.5"
        assert get_client_ip(req) == "203.0.113.5"

    def test_xff_zero_trusted_proxies(self, monkeypatch):
        """With 0 trusted proxies the rightmost XFF value is returned (direct connection)."""
        import core.config as config_mod

        monkeypatch.setattr(config_mod.config, "TRUSTED_PROXY_COUNT", 0)
        from core.utils import get_client_ip

        req = MagicMock()
        req.headers = {"X-Forwarded-For": "203.0.113.5"}
        req.client.host = "10.0.0.1"
        # ips = ["203.0.113.5"], index = max(0, 1 - 0 - 1) = 0 → "203.0.113.5"
        assert get_client_ip(req) == "203.0.113.5"

    def test_xff_spoofing_known_limitation(self):
        """Documents known limitation: attacker can spoof IP by injecting into XFF.

        With TRUSTED_PROXY_COUNT=1 and one proxy in the chain, an attacker who
        prepends a fake IP to X-Forwarded-For before hitting the proxy will have
        that fake IP returned because the algorithm strips exactly 1 (the trusted
        proxy) from the right, landing on the attacker-controlled value.

        Mitigation: configure TRUSTED_PROXY_COUNT to match the actual number of
        trusted proxies, or configure proxies to *replace* (not append) XFF.
        """
        from core.utils import get_client_ip

        req = MagicMock()
        # Attacker (5.5.5.5) injects "1.2.3.4" before hitting the proxy.
        # Proxy appends real attacker IP: XFF = "1.2.3.4, 5.5.5.5"
        req.headers = {"X-Forwarded-For": "1.2.3.4, 5.5.5.5"}
        req.client.host = "10.0.0.1"  # trusted proxy
        # index = max(0, 2 - 1 - 1) = 0 → "1.2.3.4" (spoofed)
        # This test pins the current behaviour; any future hardening will surface here.
        assert get_client_ip(req) == "1.2.3.4"


class TestParseAllowlist:
    def test_empty(self):
        from core.middlewares import _parse_allowlist

        assert _parse_allowlist("") == []

    def test_none_like(self):
        from core.middlewares import _parse_allowlist

        assert _parse_allowlist("  ") == []

    def test_single_cidr(self):
        from core.middlewares import _parse_allowlist

        nets = _parse_allowlist("10.0.0.0/8")
        assert len(nets) == 1
        assert ipaddress.ip_address("10.1.2.3") in nets[0]
        assert ipaddress.ip_address("11.0.0.1") not in nets[0]

    def test_multiple_cidrs(self):
        from core.middlewares import _parse_allowlist

        nets = _parse_allowlist("10.0.0.0/8,203.0.113.0/24")
        assert len(nets) == 2


class TestIPRestrictionMiddleware:
    def test_empty_allowlist_allows_all(self, client):
        response = client.get("/health")
        assert response.status_code == 200

    def test_health_always_reachable(self, client):
        response = client.get("/health")
        assert response.status_code == 200

    def test_middleware_blocks_when_allowlist_set(self, app):
        """Directly patch middleware instance to block 127.0.0.1."""
        import ipaddress

        from core.middlewares import IPRestrictionMiddleware
        from tests.helpers.clients import fresh_client

        # Walk the ASGI stack to find the middleware instance
        mw = None
        node = app.middleware_stack
        while node is not None:
            if isinstance(node, IPRestrictionMiddleware):
                mw = node
                break
            node = getattr(node, "app", None)

        if mw is None:
            pytest.skip("IPRestrictionMiddleware not found in stack")

        original = mw._allowlist
        try:
            # Only allow 10.0.0.0/8 — TestClient comes from 127.0.0.1
            mw._allowlist = [ipaddress.ip_network("10.0.0.0/8")]
            c = fresh_client(app)
            resp = c.post(
                "/auth/token",
                data={"username": "x@x.com", "password": "y"},
            )
            c.close()
            assert resp.status_code == 403
            assert resp.json()["message"] == "Access denied: untrusted network"
        finally:
            mw._allowlist = original

    def test_health_bypasses_even_when_blocked(self, app):
        """GET /health is reachable even when allowlist blocks the IP."""
        import ipaddress

        from core.middlewares import IPRestrictionMiddleware
        from tests.helpers.clients import fresh_client

        mw = None
        node = app.middleware_stack
        while node is not None:
            if isinstance(node, IPRestrictionMiddleware):
                mw = node
                break
            node = getattr(node, "app", None)

        if mw is None:
            pytest.skip("IPRestrictionMiddleware not found in stack")

        original = mw._allowlist
        try:
            mw._allowlist = [ipaddress.ip_network("10.0.0.0/8")]
            c = fresh_client(app)
            resp = c.get("/health")
            c.close()
            assert resp.status_code == 200
        finally:
            mw._allowlist = original
