"""A user with `allowed_ips` set can only sign in from one of those addresses
or ranges; everyone else (the default) can sign in from anywhere."""

from api.v1.auth.audit import AuthEvent, EventType
from api.v1.users.models import User


def _set_allowed_ips(db, email: str, ips: list[str]) -> None:
    user = db.query(User).filter(User.email == email).first()
    user.allowed_ips = ips
    db.commit()


class TestPasswordLoginIpAllowlist:
    def test_login_succeeds_with_no_restriction(self, client, verified_user):
        """Baseline: an account with no allowed_ips (every account today) logs
        in from any address."""
        resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert resp.status_code == 200, resp.text

    def test_login_blocked_from_an_unlisted_ip(self, client, db, verified_user):
        _set_allowed_ips(db, verified_user["email"], ["203.0.113.5"])
        resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert resp.status_code == 403, resp.text
        assert "network" in resp.json()["message"].lower()

    def test_login_allowed_from_an_exact_listed_ip(self, client, db, verified_user):
        _set_allowed_ips(db, verified_user["email"], ["198.51.100.7"])
        resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert resp.status_code == 200, resp.text

    def test_login_allowed_from_within_a_cidr_range(self, client, db, verified_user):
        _set_allowed_ips(db, verified_user["email"], ["198.51.100.0/24"])
        resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"X-Forwarded-For": "198.51.100.200"},
        )
        assert resp.status_code == 200, resp.text

    def test_blocked_login_is_logged_and_does_not_count_as_a_failed_attempt(
        self, client, db, verified_user
    ):
        """A blocked login is a network problem, not a bad-password attempt —
        it must not move the account towards lockout."""
        _set_allowed_ips(db, verified_user["email"], ["203.0.113.5"])
        resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert resp.status_code == 403

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        assert user.failed_login_attempts == 0
        assert user.is_locked is False

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id,
                AuthEvent.event_type == EventType.login_blocked_ip,
            )
            .first()
        )
        assert event is not None
        assert event.ip_address == "198.51.100.7"


class TestLoginOtpIpAllowlist:
    def test_otp_challenge_is_never_started_from_a_blocked_ip(
        self, client, db, verified_user, otp_on
    ):
        """With LOGIN_OTP_ENABLED, the IP check runs before a code is ever
        emailed — a disallowed network never gets as far as a challenge."""
        _set_allowed_ips(db, verified_user["email"], ["203.0.113.5"])
        resp = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert resp.status_code == 403, resp.text
