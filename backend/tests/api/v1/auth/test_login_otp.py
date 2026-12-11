"""Email OTP as the second step of password login (LOGIN_OTP_ENABLED).

The suite runs with the flag off (tests/conftest.py); every test here turns it
on. Codes are made deterministic by patching the generator (the `otp_on` and
`codes` fixtures live in this folder's conftest.py), so a test knows exactly
which code was "emailed".
"""

from datetime import UTC, datetime, timedelta

import pytest

_COOKIE = "kamilora_refresh_token"


def _login(client, user, password=None):
    return client.post(
        "/auth/token",
        data={"username": user["email"], "password": password or user["password"]},
    )


def _confirm(client, challenge_id, otp):
    return client.post(
        "/auth/confirm-2fa", json={"challenge_id": challenge_id, "otp": otp}
    )


def _user(db, email):
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == email).first()
    db.refresh(user)
    return user


pytestmark = pytest.mark.usefixtures("otp_on")


class TestStepOne:
    def test_correct_password_returns_challenge_and_no_session(
        self, client, verified_user, codes, mock_send_email_fn
    ):
        resp = _login(client, verified_user)
        assert resp.status_code == 202, resp.text
        body = resp.json()
        assert body["otp_required"] is True
        assert body["challenge_id"]
        assert body["expires_in"] == 300
        assert body["email_hint"].endswith("@test.com")
        assert verified_user["email"] not in body["email_hint"]
        assert "access_token" not in body
        assert resp.cookies.get(_COOKIE) is None
        # The code went out by email.
        assert mock_send_email_fn.called
        assert codes[0] in mock_send_email_fn.call_args.args[2]

    def test_wrong_password_still_counts_towards_lockout(
        self, client, db, verified_user, codes
    ):
        resp = _login(client, verified_user, password="WrongPassword1!")
        assert resp.status_code == 400
        assert _user(db, verified_user["email"]).failed_login_attempts == 1
        assert codes == []

    def test_unverified_user_gets_no_code(self, client, registered_user, codes):
        resp = _login(client, registered_user)
        assert resp.status_code == 400
        assert codes == []

    def test_new_login_supersedes_old_challenge(self, client, verified_user, codes):
        first = _login(client, verified_user).json()["challenge_id"]
        _login(client, verified_user)
        resp = _confirm(client, first, codes[0])
        assert resp.status_code == 400
        assert resp.json()["code"] == "otp_expired"


class TestStepTwo:
    def test_correct_code_issues_session(self, client, db, verified_user, codes):
        challenge = _login(client, verified_user).json()["challenge_id"]
        resp = _confirm(client, challenge, codes[0])
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["access_token"]
        assert "refresh_token" not in body
        assert resp.cookies.get(_COOKIE)
        assert body["permissions"] is not None
        assert _user(db, verified_user["email"]).last_login is not None

    def test_session_from_otp_login_can_refresh(self, client, verified_user, codes):
        challenge = _login(client, verified_user).json()["challenge_id"]
        cookie = _confirm(client, challenge, codes[0]).cookies.get(_COOKIE)
        resp = client.post("/auth/refresh-token", cookies={_COOKIE: cookie})
        assert resp.status_code == 200

    def test_code_is_single_use(self, client, verified_user, codes):
        challenge = _login(client, verified_user).json()["challenge_id"]
        assert _confirm(client, challenge, codes[0]).status_code == 200
        again = _confirm(client, challenge, codes[0])
        assert again.status_code == 400
        assert again.json()["code"] == "otp_expired"

    def test_wrong_code_counts_down(self, client, db, verified_user, codes):
        from api.v1.auth.audit import AuthEvent

        challenge = _login(client, verified_user).json()["challenge_id"]
        resp = _confirm(client, challenge, "000000")
        assert resp.status_code == 400
        body = resp.json()
        assert body["code"] == "otp_invalid"
        assert body["details"]["attempts_left"] == 4

        user = _user(db, verified_user["email"])
        assert (
            db.query(AuthEvent)
            .filter(AuthEvent.user_id == user.id, AuthEvent.event_type == "otp_failed")
            .count()
            == 1
        )
        # A right code still works after a wrong one.
        assert _confirm(client, challenge, codes[0]).status_code == 200

    def test_five_wrong_codes_burn_the_challenge(
        self, client, db, verified_user, codes
    ):
        challenge = _login(client, verified_user).json()["challenge_id"]
        for _ in range(4):
            assert _confirm(client, challenge, "000000").json()["code"] == "otp_invalid"
        last = _confirm(client, challenge, "000000")
        assert last.json()["code"] == "otp_attempts_exceeded"
        # Even the right code is now refused.
        assert _confirm(client, challenge, codes[0]).json()["code"] == "otp_expired"
        # The burned challenge counts as one failed login.
        assert _user(db, verified_user["email"]).failed_login_attempts == 1

    def test_expired_code_is_refused(self, client, db, verified_user, codes):
        from api.v1.auth.models import LoginChallenge

        challenge = _login(client, verified_user).json()["challenge_id"]
        row = db.query(LoginChallenge).filter(LoginChallenge.id == challenge).first()
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

        resp = _confirm(client, challenge, codes[0])
        assert resp.status_code == 400
        assert resp.json()["code"] == "otp_expired"

    def test_unknown_challenge_is_refused(self, client):
        resp = _confirm(client, "00000000-0000-0000-0000-000000000000", "123456")
        assert resp.status_code == 400
        assert resp.json()["code"] == "otp_expired"

    def test_user_locked_after_code_sent_is_refused(
        self, client, db, verified_user, codes
    ):
        challenge = _login(client, verified_user).json()["challenge_id"]
        user = _user(db, verified_user["email"])
        user.is_locked = True
        db.commit()

        resp = _confirm(client, challenge, codes[0])
        assert resp.status_code == 403
        assert resp.cookies.get(_COOKIE) is None


class TestResend:
    def _age_last_send(self, db, challenge_id, seconds=31):
        from api.v1.auth.models import LoginChallenge

        row = db.query(LoginChallenge).filter(LoginChallenge.id == challenge_id).first()
        row.last_sent_at = datetime.now(UTC) - timedelta(seconds=seconds)
        db.commit()

    def test_resend_too_soon_is_refused(self, client, verified_user, codes):
        challenge = _login(client, verified_user).json()["challenge_id"]
        resp = client.post("/auth/resend-2fa-otp", json={"challenge_id": challenge})
        assert resp.status_code == 429
        assert resp.json()["code"] == "otp_resend_too_soon"

    def test_resend_replaces_the_code(self, client, db, verified_user, codes):
        challenge = _login(client, verified_user).json()["challenge_id"]
        self._age_last_send(db, challenge)
        resp = client.post("/auth/resend-2fa-otp", json={"challenge_id": challenge})
        assert resp.status_code == 200, resp.text
        assert len(codes) == 2

        assert _confirm(client, challenge, codes[0]).json()["code"] == "otp_invalid"
        assert _confirm(client, challenge, codes[1]).status_code == 200

    def test_resend_limit(self, client, db, verified_user, codes):
        challenge = _login(client, verified_user).json()["challenge_id"]
        for _ in range(3):
            self._age_last_send(db, challenge)
            r = client.post("/auth/resend-2fa-otp", json={"challenge_id": challenge})
            assert r.status_code == 200
        self._age_last_send(db, challenge)
        resp = client.post("/auth/resend-2fa-otp", json={"challenge_id": challenge})
        assert resp.status_code == 429
        assert resp.json()["code"] == "otp_resend_limit"


class TestFlagOff:
    def test_flag_off_logs_in_directly(self, client, verified_user, monkeypatch):
        from core.config import config

        monkeypatch.setattr(config, "LOGIN_OTP_ENABLED", False)
        resp = _login(client, verified_user)
        assert resp.status_code == 200
        assert resp.json()["access_token"]
        assert resp.cookies.get(_COOKIE)
