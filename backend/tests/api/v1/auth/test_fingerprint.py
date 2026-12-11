"""Tests for SEC-022: Device/Fingerprint Binding for Access Tokens.

Covers:
- generate_fingerprint utility (stability, sensitivity, salting)
- create_access_token embeds 'fpt' claim when user_agent is supplied
- get_current_user / verify_token accepts matching User-Agent
- get_current_user / verify_token rejects a mismatched User-Agent (401)
- Tokens without 'fpt' (legacy / no UA) still pass (backward compat)
- curl / non-browser UA cannot replay a Chrome token
"""

from uuid import uuid4

import jwt
import pytest

from api.v1.auth.service import create_access_token, verify_token
from core.security import generate_fingerprint

_CHROME_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0"
_FIREFOX_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0"
_CURL_UA = "curl/8.7.1"


# ── Fingerprint utility ───────────────────────────────────────────────────────


class TestGenerateFingerprint:
    def test_same_ua_produces_same_hash(self):
        assert generate_fingerprint(_CHROME_UA) == generate_fingerprint(_CHROME_UA)

    def test_different_ua_produces_different_hash(self):
        assert generate_fingerprint(_CHROME_UA) != generate_fingerprint(_FIREFOX_UA)

    def test_curl_produces_different_hash_than_browser(self):
        assert generate_fingerprint(_CURL_UA) != generate_fingerprint(_CHROME_UA)

    def test_empty_ua_is_stable(self):
        assert generate_fingerprint("") == generate_fingerprint("")

    def test_empty_ua_differs_from_real_ua(self):
        assert generate_fingerprint("") != generate_fingerprint(_CHROME_UA)

    def test_output_is_hex_string(self):
        result = generate_fingerprint(_CHROME_UA)
        int(result, 16)  # raises ValueError if not valid hex

    def test_output_length_is_32_chars(self):
        # 16-byte digest → 32 hex characters
        assert len(generate_fingerprint(_CHROME_UA)) == 32


# ── JWT fpt claim embedding ───────────────────────────────────────────────────


class TestCreateAccessTokenFpt:
    def test_fpt_claim_present_when_ua_provided(self):
        from core.config import config

        token = create_access_token(
            email="test@example.com",
            user_id=uuid4(),
            groups=[],
            user_agent=_CHROME_UA,
        )
        payload = jwt.decode(token, config.SECRET_KEY, algorithms=["HS256"])
        assert "fpt" in payload
        assert payload["fpt"] == generate_fingerprint(_CHROME_UA)

    def test_fpt_claim_absent_when_ua_not_provided(self):
        from core.config import config

        token = create_access_token(
            email="test@example.com",
            user_id=uuid4(),
            groups=[],
        )
        payload = jwt.decode(token, config.SECRET_KEY, algorithms=["HS256"])
        assert "fpt" not in payload

    def test_fpt_differs_between_chrome_and_firefox(self):
        from core.config import config

        chrome_token = create_access_token(
            email="test@example.com", user_id=uuid4(), groups=[], user_agent=_CHROME_UA
        )
        firefox_token = create_access_token(
            email="test@example.com", user_id=uuid4(), groups=[], user_agent=_FIREFOX_UA
        )
        chrome_fpt = jwt.decode(chrome_token, config.SECRET_KEY, algorithms=["HS256"])[
            "fpt"
        ]
        firefox_fpt = jwt.decode(
            firefox_token, config.SECRET_KEY, algorithms=["HS256"]
        )["fpt"]
        assert chrome_fpt != firefox_fpt


# ── verify_token fingerprint validation ──────────────────────────────────────


class TestVerifyTokenFingerprint:
    def _make_token(self, user_agent=None):
        return create_access_token(
            email="fp@example.com",
            user_id=uuid4(),
            groups=[],
            user_agent=user_agent,
        )

    def test_matching_ua_passes(self):
        token = self._make_token(user_agent=_CHROME_UA)
        result = verify_token(token, user_agent=_CHROME_UA)
        assert result.email == "fp@example.com"

    def test_mismatched_ua_raises_401(self):
        from fastapi import HTTPException

        token = self._make_token(user_agent=_CHROME_UA)
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token, user_agent=_FIREFOX_UA)
        assert exc_info.value.status_code == 401

    def test_curl_replay_of_chrome_token_raises_401(self):
        from fastapi import HTTPException

        token = self._make_token(user_agent=_CHROME_UA)
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token, user_agent=_CURL_UA)
        assert exc_info.value.status_code == 401

    def test_no_ua_provided_raises_401_when_token_has_fpt(self):
        """If the caller doesn't supply a UA, treat it as empty string → mismatch."""
        from fastapi import HTTPException

        token = self._make_token(user_agent=_CHROME_UA)
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token, user_agent=None)
        assert exc_info.value.status_code == 401

    def test_legacy_token_without_fpt_passes_without_ua(self):
        """Tokens issued before fingerprinting was deployed must not break."""
        token = self._make_token(user_agent=None)
        result = verify_token(token, user_agent=None)
        assert result.email == "fp@example.com"

    def test_legacy_token_without_fpt_passes_with_any_ua(self):
        """Legacy token + new request with any UA: still accepted."""
        token = self._make_token(user_agent=None)
        result = verify_token(token, user_agent=_CURL_UA)
        assert result.email == "fp@example.com"

    def test_error_message_guides_user_to_relogin(self):
        from fastapi import HTTPException

        token = self._make_token(user_agent=_CHROME_UA)
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token, user_agent=_CURL_UA)
        assert "log in again" in exc_info.value.detail.lower()


# ── End-to-end via HTTP ───────────────────────────────────────────────────────


class TestFingerprintEndToEnd:
    """Integration tests: login → use token with same/different UA."""

    def test_token_accepted_with_same_ua(self, client, verified_user):
        ua = _CHROME_UA
        login_resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"User-Agent": ua},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]

        me_resp = client.get(
            "/auth/events/me",
            headers={"Authorization": f"Bearer {token}", "User-Agent": ua},
        )
        assert me_resp.status_code == 200

    def test_token_rejected_when_ua_changes(self, client, verified_user):
        login_resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"User-Agent": _CHROME_UA},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]

        # Replay the token from a different User-Agent (simulates theft / UA change)
        me_resp = client.get(
            "/auth/events/me",
            headers={"Authorization": f"Bearer {token}", "User-Agent": _CURL_UA},
        )
        assert me_resp.status_code == 401

    def test_firefox_cannot_replay_chrome_token(self, client, verified_user):
        login_resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"User-Agent": _CHROME_UA},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]

        replay_resp = client.get(
            "/auth/events/me",
            headers={"Authorization": f"Bearer {token}", "User-Agent": _FIREFOX_UA},
        )
        assert replay_resp.status_code == 401
