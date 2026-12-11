"""Idle timeout and maximum session length (auth/session_limits.py).

The browser signs out on the minute; these cover the server's half, which is
what makes the limits binding: the stamps every session carries, the refresh
refused at a limit, the activity ping, the `sxp` claim, the audit trail, and
the settings that turn each limit off.
"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from api.v1.auth import models, service
from api.v1.auth.audit import AuthEvent, EventType
from api.v1.auth.session_limits import IDLE_GRACE
from api.v1.users.models import User
from core.config import _check_session_limits, config

_COOKIE = "kamilora_refresh_token"


def _login(client, user):
    resp = client.post(
        "/auth/token", data={"username": user["email"], "password": user["password"]}
    )
    assert resp.status_code == 200, resp.text
    return resp.cookies.get(_COOKIE), resp.json()["access_token"]


def _refresh(client, cookie):
    return client.post("/auth/refresh-token", cookies={_COOKIE: cookie})


def _row(db, cookie) -> models.RefreshToken:
    db.expire_all()
    return db.query(models.RefreshToken).filter_by(token=cookie).one()


def _set(db, cookie, **stamps):
    row = _row(db, cookie)
    for name, value in stamps.items():
        setattr(row, name, value)
    db.commit()


def _events(db, email, event_type):
    db.expire_all()
    user = db.query(User).filter(User.email == email).one()
    return (
        db.query(AuthEvent)
        .filter(AuthEvent.user_id == user.id, AuthEvent.event_type == event_type)
        .all()
    )


def _now():
    return datetime.now(UTC)


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _claims(access_token):
    return jwt.decode(access_token, options={"verify_signature": False})


@pytest.fixture
def limits(monkeypatch):
    """The defaults, set explicitly so a changed default cannot move a test."""
    monkeypatch.setattr(config, "SESSION_IDLE_TIMEOUT_MINUTES", 30)
    monkeypatch.setattr(config, "SESSION_IDLE_WARNING_SECONDS", 60)
    monkeypatch.setattr(config, "SESSION_MAX_HOURS", 24)


class TestStamps:
    def test_login_stamps_the_session(self, client, db, verified_user, limits):
        before = _now()
        cookie, access = _login(client, verified_user)
        row = _row(db, cookie)
        assert _aware(row.session_started_at) >= before - timedelta(seconds=1)
        assert _aware(row.last_activity_at) >= before - timedelta(seconds=1)

        sxp = _claims(access)["sxp"]
        expected = row.session_started_at.timestamp() + 24 * 3600
        assert abs(sxp - expected) <= 1

    def test_refresh_carries_both_stamps_and_does_not_count_as_activity(
        self, client, db, verified_user, limits
    ):
        cookie, _ = _login(client, verified_user)
        started = _now() - timedelta(hours=2)
        active = _now() - timedelta(minutes=10)
        _set(db, cookie, session_started_at=started, last_activity_at=active)

        resp = _refresh(client, cookie)
        assert resp.status_code == 200, resp.text
        new = _row(db, resp.cookies.get(_COOKIE))
        assert abs((_aware(new.session_started_at) - started).total_seconds()) < 1
        # The timer refresh is not a person: activity stays where it was.
        assert abs((_aware(new.last_activity_at) - active).total_seconds()) < 1
        # The session's end does not move with the renewal.
        sxp = _claims(resp.json()["access_token"])["sxp"]
        assert abs(sxp - (started + timedelta(hours=24)).timestamp()) <= 1


class TestIdleTimeout:
    def test_refresh_refused_after_the_idle_limit(
        self, client, db, verified_user, limits
    ):
        cookie, _ = _login(client, verified_user)
        idle_for = timedelta(minutes=30) + IDLE_GRACE + timedelta(minutes=1)
        _set(db, cookie, last_activity_at=_now() - idle_for)

        resp = _refresh(client, cookie)
        assert resp.status_code == 401
        assert resp.json()["code"] == "session_idle"
        assert _row(db, cookie).revoked is True
        # Refused for good, not just this once.
        assert _refresh(client, cookie).status_code == 401

        events = _events(db, verified_user["email"], EventType.session_idle_timeout)
        assert len(events) == 1
        assert events[0].detail["source"] == "server"
        assert events[0].detail["idle_minutes"] >= 33

    def test_within_the_grace_the_session_still_renews(
        self, client, db, verified_user, limits
    ):
        cookie, _ = _login(client, verified_user)
        _set(db, cookie, last_activity_at=_now() - timedelta(minutes=31))
        assert _refresh(client, cookie).status_code == 200

    def test_the_activity_ping_keeps_the_session_alive(
        self, client, db, verified_user, limits
    ):
        cookie, access = _login(client, verified_user)
        _set(db, cookie, last_activity_at=_now() - timedelta(minutes=29))

        resp = client.post(
            "/auth/activity",
            headers={"Authorization": f"Bearer {access}"},
            cookies={_COOKIE: cookie},
        )
        assert resp.status_code == 204
        assert _now() - _aware(_row(db, cookie).last_activity_at) < timedelta(seconds=5)

    def test_the_ping_follows_a_rotation_to_the_live_session(
        self, client, db, verified_user, limits
    ):
        cookie, access = _login(client, verified_user)
        rotated = _refresh(client, cookie)
        assert rotated.status_code == 200
        live = rotated.cookies.get(_COOKIE)
        _set(db, live, last_activity_at=_now() - timedelta(minutes=20))

        # A tab still holding the pre-rotation cookie pings.
        client.post(
            "/auth/activity",
            headers={"Authorization": f"Bearer {access}"},
            cookies={_COOKIE: cookie},
        )
        assert _now() - _aware(_row(db, live).last_activity_at) < timedelta(seconds=5)

    def test_the_ping_never_revives_a_session_past_its_limit(
        self, client, db, verified_user, limits
    ):
        cookie, access = _login(client, verified_user)
        stale = _now() - timedelta(minutes=40)
        _set(db, cookie, last_activity_at=stale)
        client.post(
            "/auth/activity",
            headers={"Authorization": f"Bearer {access}"},
            cookies={_COOKIE: cookie},
        )
        assert (
            abs((_aware(_row(db, cookie).last_activity_at) - stale).total_seconds()) < 1
        )
        assert _refresh(client, cookie).status_code == 401

    def test_zero_turns_the_idle_limit_off(
        self, client, db, verified_user, limits, monkeypatch
    ):
        monkeypatch.setattr(config, "SESSION_IDLE_TIMEOUT_MINUTES", 0)
        cookie, _ = _login(client, verified_user)
        _set(db, cookie, last_activity_at=_now() - timedelta(hours=5))
        assert _refresh(client, cookie).status_code == 200


class TestMaximumSessionLength:
    def test_refresh_refused_after_the_maximum(self, client, db, verified_user, limits):
        cookie, _ = _login(client, verified_user)
        _set(db, cookie, session_started_at=_now() - timedelta(hours=24, minutes=1))

        resp = _refresh(client, cookie)
        assert resp.status_code == 401
        assert resp.json()["code"] == "session_max_age"
        events = _events(db, verified_user["email"], EventType.session_max_age)
        assert len(events) == 1
        assert events[0].detail["source"] == "server"

    def test_activity_does_not_extend_the_maximum(
        self, client, db, verified_user, limits
    ):
        cookie, _ = _login(client, verified_user)
        _set(
            db,
            cookie,
            session_started_at=_now() - timedelta(hours=25),
            last_activity_at=_now(),
        )
        assert _refresh(client, cookie).json()["code"] == "session_max_age"

    def test_an_access_token_past_the_session_end_is_refused(
        self, client, db, verified_user, limits
    ):
        user = db.query(User).filter(User.email == verified_user["email"]).one()
        token = service.create_access_token(
            email=user.email,
            user_id=user.id,
            groups=[],
            user_agent="testclient",
            session_expires_at=_now() - timedelta(seconds=1),
        )
        resp = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401
        assert resp.json()["code"] == "session_max_age"

        fresh = service.create_access_token(
            email=user.email,
            user_id=user.id,
            groups=[],
            user_agent="testclient",
            session_expires_at=_now() + timedelta(hours=1),
        )
        ok = client.get("/users/me", headers={"Authorization": f"Bearer {fresh}"})
        assert ok.status_code == 200

    def test_zero_turns_the_maximum_off(
        self, client, db, verified_user, limits, monkeypatch
    ):
        monkeypatch.setattr(config, "SESSION_MAX_HOURS", 0)
        cookie, access = _login(client, verified_user)
        assert "sxp" not in _claims(access)
        _set(db, cookie, session_started_at=_now() - timedelta(days=3))
        assert _refresh(client, cookie).status_code == 200


class TestLogoutReason:
    def test_an_idle_sign_out_is_logged_as_one(self, client, db, verified_user, limits):
        cookie, _ = _login(client, verified_user)
        resp = client.post(
            "/auth/logout", json={"reason": "idle"}, cookies={_COOKIE: cookie}
        )
        assert resp.status_code == 200
        assert _row(db, cookie).revoked is True
        events = _events(db, verified_user["email"], EventType.session_idle_timeout)
        assert len(events) == 1
        assert events[0].detail["source"] == "browser"

    def test_every_tab_signing_out_together_logs_it_once(
        self, client, db, verified_user, limits
    ):
        cookie, _ = _login(client, verified_user)
        for _ in range(3):
            client.post(
                "/auth/logout", json={"reason": "max_age"}, cookies={_COOKIE: cookie}
            )
        assert len(_events(db, verified_user["email"], EventType.session_max_age)) == 1

    def test_a_plain_logout_is_still_a_logout(self, client, db, verified_user, limits):
        cookie, _ = _login(client, verified_user)
        before = len(_events(db, verified_user["email"], EventType.logout))
        client.post("/auth/logout", cookies={_COOKIE: cookie})
        assert len(_events(db, verified_user["email"], EventType.logout)) == before + 1
        assert not _events(db, verified_user["email"], EventType.session_idle_timeout)


class TestSettings:
    def test_the_session_user_carries_the_limits(self, client, verified_user, limits):
        _, access = _login(client, verified_user)
        me = client.get("/users/me", headers={"Authorization": f"Bearer {access}"})
        body = me.json()
        assert body["session_idle_timeout_minutes"] == 30
        assert body["session_idle_warning_seconds"] == 60
        assert body["session_max_hours"] == 24

    @pytest.mark.parametrize(
        ("idle", "warning", "max_hours"),
        [(3, 60, 24), (-1, 60, 24), (30, 5, 24), (5, 300, 24), (30, 60, -1)],
    )
    def test_unworkable_limits_refuse_to_start(self, idle, warning, max_hours):
        cfg = type(
            "Cfg",
            (),
            {
                "SESSION_IDLE_TIMEOUT_MINUTES": idle,
                "SESSION_IDLE_WARNING_SECONDS": warning,
                "SESSION_MAX_HOURS": max_hours,
            },
        )
        with pytest.raises(RuntimeError, match="Invalid session limits"):
            _check_session_limits(cfg)

    @pytest.mark.parametrize(
        ("idle", "warning", "max_hours"), [(30, 60, 24), (0, 5, 0), (5, 60, 1)]
    )
    def test_workable_limits_start(self, idle, warning, max_hours):
        cfg = type(
            "Cfg",
            (),
            {
                "SESSION_IDLE_TIMEOUT_MINUTES": idle,
                "SESSION_IDLE_WARNING_SECONDS": warning,
                "SESSION_MAX_HOURS": max_hours,
            },
        )
        _check_session_limits(cfg)
