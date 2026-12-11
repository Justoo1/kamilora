"""Session limits set on Settings → Technical → Session Management
(auth/session_settings.py, auth/session_limits.py).

The page's row lies over the environment field by field; these check that
each figure really applies from the row (not only that it is stored), that a
change reaches a live session at its next renewal, the bounds, that only an
administrator may change it, that one company's row never touches another's
users, the audit trail, and the preview of sessions a change would end.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from api.v1.auth import models
from api.v1.auth.audit import AuthEvent, EventType
from api.v1.auth.session_limits import (
    IDLE_GRACE,
    policy_for_company,
    policy_for_user,
)
from api.v1.company.models import Company
from api.v1.users.models import User
from core.config import config
from core.security import generate_otp

_COOKIE = "kamilora_refresh_token"
URL = "/auth/session-settings"


@pytest.fixture(autouse=True)
def no_rows(db):
    """`db` is shared across a worker's tests: a row left behind would set the
    limits for every later test in the test tenant."""
    db.query(models.SessionSettings).delete()
    db.commit()
    yield
    db.rollback()
    db.query(models.SessionSettings).delete()
    db.commit()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(config, "SESSION_IDLE_TIMEOUT_MINUTES", 30)
    monkeypatch.setattr(config, "SESSION_IDLE_WARNING_SECONDS", 60)
    monkeypatch.setattr(config, "SESSION_MAX_HOURS", 24)


@pytest.fixture
def member(client, db, user_password, seeded_company):
    """A plain account in the test tenant: no administrator, no groups. Its own
    email: `verified_user` and `admin_user` share `unique_email`, so in one
    test they are the same person."""
    email = f"member_{uuid.uuid4().hex[:8]}@test.com"
    client.post("/auth/register", json={"email": email, "password": user_password})
    user = db.query(User).filter(User.email == email).one()
    client.post(
        "/auth/verify-email", json={"email": email, "otp": generate_otp(user.secret)}
    )
    db.expire_all()
    user = db.query(User).filter(User.email == email).one()
    user.company_id = seeded_company.id
    db.commit()
    return {"email": email, "password": user_password}


@pytest.fixture
def other_company(db):
    company = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.commit()
    return company


def _set_row(db, company_id, **values):
    row = (
        db.query(models.SessionSettings)
        .filter(models.SessionSettings.company_id == company_id)
        .first()
    ) or models.SessionSettings(company_id=company_id)
    for name, value in values.items():
        setattr(row, name, value)
    db.add(row)
    db.commit()
    return row


def _login(client, user):
    resp = client.post(
        "/auth/token", data={"username": user["email"], "password": user["password"]}
    )
    assert resp.status_code == 200, resp.text
    return resp.cookies.get(_COOKIE), resp.json()["access_token"]


def _token_row(db, cookie) -> models.RefreshToken:
    db.expire_all()
    return db.query(models.RefreshToken).filter_by(token=cookie).one()


def _age(db, cookie, **stamps):
    row = _token_row(db, cookie)
    for name, value in stamps.items():
        setattr(row, name, value)
    db.commit()


def _refresh(client, cookie):
    return client.post("/auth/refresh-token", cookies={_COOKIE: cookie})


def _now():
    return datetime.now(UTC)


def _user_id(db, email):
    return db.query(User.id).filter(User.email == email).scalar()


class TestPolicy:
    def test_no_row_follows_the_environment(self, db, seeded_company, env):
        policy = policy_for_company(db, seeded_company.id)
        assert (
            policy.idle_timeout_minutes,
            policy.idle_warning_seconds,
            policy.max_hours,
        ) == (30, 60, 24)

    def test_a_row_overrides_field_by_field(self, db, seeded_company, env):
        _set_row(db, seeded_company.id, idle_timeout_minutes=10)
        policy = policy_for_company(db, seeded_company.id)
        assert (
            policy.idle_timeout_minutes,
            policy.idle_warning_seconds,
            policy.max_hours,
        ) == (10, 60, 24)

    def test_a_user_without_a_company_follows_the_environment(
        self, db, verified_user, seeded_company, env
    ):
        _set_row(db, seeded_company.id, idle_timeout_minutes=10)
        policy = policy_for_user(db, _user_id(db, verified_user["email"]))
        assert policy.idle_timeout_minutes == 30

    def test_another_companys_row_never_applies(
        self, client, db, member, other_company, env
    ):
        _set_row(db, other_company.id, idle_timeout_minutes=5, max_session_hours=1)
        assert (
            policy_for_user(db, _user_id(db, member["email"])).idle_timeout_minutes
            == 30
        )

        cookie, _ = _login(client, member)
        _age(db, cookie, last_activity_at=_now() - timedelta(minutes=20))
        assert _refresh(client, cookie).status_code == 200


class TestEnforcedFromTheRow:
    def test_refresh_refused_at_the_rows_idle_limit(
        self, client, db, member, seeded_company, env
    ):
        _set_row(db, seeded_company.id, idle_timeout_minutes=10)
        cookie, _ = _login(client, member)
        # Inside the environment's 30 minutes, past the row's 10 + grace.
        _age(
            db,
            cookie,
            last_activity_at=_now()
            - timedelta(minutes=10)
            - IDLE_GRACE
            - timedelta(seconds=5),
        )

        resp = _refresh(client, cookie)
        assert resp.status_code == 401, resp.text
        assert resp.json()["code"] == "session_idle"
        assert "10 minutes" in resp.json()["message"]

    def test_the_access_token_carries_the_rows_maximum(
        self, client, db, member, seeded_company, env
    ):
        _set_row(db, seeded_company.id, max_session_hours=2)
        cookie, access = _login(client, member)
        started = _token_row(db, cookie).session_started_at
        started = started if started.tzinfo else started.replace(tzinfo=UTC)
        sxp = jwt.decode(access, options={"verify_signature": False})["sxp"]
        assert abs(sxp - (started + timedelta(hours=2)).timestamp()) < 2

    def test_a_change_reaches_a_live_session_at_its_next_renewal(
        self, client, db, member, seeded_company, env
    ):
        cookie, _ = _login(client, member)  # signed in under the 24-hour default
        _age(db, cookie, session_started_at=_now() - timedelta(minutes=90))
        assert _refresh(client, cookie).status_code == 200

        cookie = _token_row_latest(db, member["email"]).token
        _set_row(db, seeded_company.id, max_session_hours=1)
        resp = _refresh(client, cookie)
        assert resp.status_code == 401, resp.text
        assert resp.json()["code"] == "session_max_age"

    def test_off_on_the_page_turns_the_idle_limit_off(
        self, client, db, member, seeded_company, env
    ):
        _set_row(db, seeded_company.id, idle_timeout_minutes=0)
        cookie, _ = _login(client, member)
        _age(db, cookie, last_activity_at=_now() - timedelta(hours=3))
        assert _refresh(client, cookie).status_code == 200

    def test_the_session_user_carries_the_rows_limits(
        self, client, db, member, seeded_company, env
    ):
        _set_row(
            db,
            seeded_company.id,
            idle_timeout_minutes=12,
            idle_warning_seconds=45,
            max_session_hours=0,
        )
        _, access = _login(client, member)
        me = client.get(
            "/users/me", headers={"Authorization": f"Bearer {access}"}
        ).json()
        assert me["session_idle_timeout_minutes"] == 12
        assert me["session_idle_warning_seconds"] == 45
        assert me["session_max_hours"] == 0


def _token_row_latest(db, email) -> models.RefreshToken:
    db.expire_all()
    return (
        db.query(models.RefreshToken)
        .filter(
            models.RefreshToken.user_id == _user_id(db, email),
            models.RefreshToken.revoked.isnot(True),
        )
        .order_by(models.RefreshToken.created_at.desc())
        .first()
    )


class TestPage:
    def test_shows_the_environment_values_until_changed(
        self, client, admin_auth_headers, env
    ):
        resp = client.get(URL, headers=admin_auth_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert (
            body["idle_timeout_minutes"],
            body["idle_warning_seconds"],
            body["max_session_hours"],
        ) == (30, 60, 24)
        assert body["defaults"] == {
            "idle_timeout_minutes": 30,
            "idle_warning_seconds": 60,
            "max_session_hours": 24,
        }
        assert body["customized"] == []
        assert body["updated_by_name"] is None

    def test_saves_only_what_changed_and_null_goes_back_to_the_default(
        self, client, db, admin_auth_headers, admin_user, seeded_company, env
    ):
        resp = client.patch(
            URL, json={"idle_timeout_minutes": 20}, headers=admin_auth_headers
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["idle_timeout_minutes"] == 20
        assert body["max_session_hours"] == 24
        assert body["customized"] == ["idle_timeout_minutes"]
        assert body["updated_by_name"]

        db.expire_all()
        row = (
            db.query(models.SessionSettings)
            .filter_by(company_id=seeded_company.id)
            .one()
        )
        assert (
            row.idle_timeout_minutes,
            row.idle_warning_seconds,
            row.max_session_hours,
        ) == (20, None, None)
        assert row.updated_by_id == _user_id(db, admin_user["email"])

        resp = client.patch(
            URL, json={"idle_timeout_minutes": None}, headers=admin_auth_headers
        )
        assert resp.json()["idle_timeout_minutes"] == 30
        assert resp.json()["customized"] == []

    def test_zero_turns_the_limits_off(self, client, admin_auth_headers, env):
        resp = client.patch(
            URL,
            json={"idle_timeout_minutes": 0, "max_session_hours": 0},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert (
            resp.json()["idle_timeout_minutes"],
            resp.json()["max_session_hours"],
        ) == (0, 0)

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            (
                "idle_timeout_minutes",
                4,
                "Idle timeout must be between 5 and 1,440 minutes.",
            ),
            (
                "idle_timeout_minutes",
                1441,
                "Idle timeout must be between 5 and 1,440 minutes.",
            ),
            (
                "idle_warning_seconds",
                9,
                "Idle warning must be between 10 and 600 seconds.",
            ),
            (
                "idle_warning_seconds",
                0,
                "Idle warning must be between 10 and 600 seconds.",
            ),
            (
                "max_session_hours",
                721,
                "Maximum session must be between 1 and 720 hours.",
            ),
            (
                "max_session_hours",
                -1,
                "Maximum session must be between 1 and 720 hours.",
            ),
        ],
    )
    def test_out_of_bounds_is_refused_under_the_field(
        self, client, admin_auth_headers, env, field, value, message
    ):
        resp = client.patch(URL, json={field: value}, headers=admin_auth_headers)
        assert resp.status_code == 422, resp.text
        assert _field_errors(resp)[field] == message

    def test_every_bad_field_is_reported_at_once(self, client, admin_auth_headers, env):
        resp = client.patch(
            URL,
            json={"idle_timeout_minutes": 4, "max_session_hours": 721},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 422
        assert set(_field_errors(resp)) == {"idle_timeout_minutes", "max_session_hours"}

    def test_a_fraction_is_refused(self, client, admin_auth_headers, env):
        resp = client.patch(
            URL, json={"idle_timeout_minutes": 7.5}, headers=admin_auth_headers
        )
        assert resp.status_code == 422
        assert (
            _field_errors(resp)["idle_timeout_minutes"]
            == "Idle timeout must be a whole number."
        )

    def test_the_warning_must_be_shorter_than_the_timeout(
        self, client, db, admin_auth_headers, seeded_company, env
    ):
        resp = client.patch(
            URL,
            json={"idle_timeout_minutes": 5, "idle_warning_seconds": 300},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 422, resp.text
        assert _field_errors(resp)["idle_warning_seconds"] == (
            "Idle warning must be shorter than the idle timeout."
        )
        # Against the stored timeout too, not only one sent alongside.
        assert (
            client.patch(
                URL, json={"idle_timeout_minutes": 5}, headers=admin_auth_headers
            ).status_code
            == 200
        )
        resp = client.patch(
            URL, json={"idle_warning_seconds": 300}, headers=admin_auth_headers
        )
        assert resp.status_code == 422
        db.expire_all()
        assert (
            db.query(models.SessionSettings)
            .filter_by(company_id=seeded_company.id)
            .one()
            .idle_warning_seconds
            is None
        )

    def test_a_non_administrator_is_refused(self, client, privileged_auth_headers, env):
        """privileged_user holds every app's permissions but is not an
        administrator: Technical settings stay with administrators."""
        assert client.get(URL, headers=privileged_auth_headers).status_code == 403
        assert (
            client.patch(
                URL, json={"idle_timeout_minutes": 5}, headers=privileged_auth_headers
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"{URL}/preview",
                json={"idle_timeout_minutes": 5},
                headers=privileged_auth_headers,
            ).status_code
            == 403
        )

    def test_a_save_is_audited_with_readable_old_and_new_values(
        self, client, db, admin_auth_headers, admin_user, env
    ):
        resp = client.patch(
            URL,
            json={"idle_timeout_minutes": 20, "max_session_hours": 0},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        events = _settings_events(db, admin_user["email"])
        assert len(events) == 1
        assert events[0].detail["changes"] == [
            {
                "field": "Idle timeout",
                "from": "30 minutes (default)",
                "to": "20 minutes",
            },
            {"field": "Maximum session", "from": "24 hours (default)", "to": "Off"},
        ]

        # Saving the same values again changes nothing and logs nothing.
        client.patch(URL, json={"idle_timeout_minutes": 20}, headers=admin_auth_headers)
        assert len(_settings_events(db, admin_user["email"])) == 1


def _field_errors(resp) -> dict:
    body = resp.json()
    detail = body.get("detail")
    if isinstance(detail, dict) and "fields" in detail:
        return detail["fields"]
    return (body.get("details") or {}).get("fields") or {}


def _settings_events(db, email):
    db.expire_all()
    return (
        db.query(AuthEvent)
        .filter(
            AuthEvent.user_id == _user_id(db, email),
            AuthEvent.event_type == EventType.session_settings_changed,
        )
        .all()
    )


class TestPreview:
    def test_counts_a_session_the_change_would_end(
        self, client, db, member, admin_auth_headers, env
    ):
        cookie, _ = _login(client, member)
        payload = {"idle_timeout_minutes": 20}
        before = client.post(
            f"{URL}/preview", json=payload, headers=admin_auth_headers
        ).json()

        # Idle 25 minutes: inside today's 30, past 20 + grace.
        _age(db, cookie, last_activity_at=_now() - timedelta(minutes=25))
        after = client.post(
            f"{URL}/preview", json=payload, headers=admin_auth_headers
        ).json()
        assert after["sessions_ending"] == before["sessions_ending"] + 1
        assert after["includes_you"] is False
        assert after["ends_within_minutes"] == config.ACCESS_TOKEN_EXPIRE_MINUTES

    def test_says_when_it_includes_the_administrators_own_session(
        self, client, db, admin_user, admin_auth_headers, env
    ):
        cookie, _ = _login(client, admin_user)
        _age(db, cookie, session_started_at=_now() - timedelta(hours=3))
        ending = client.post(
            f"{URL}/preview", json={"max_session_hours": 2}, headers=admin_auth_headers
        ).json()
        assert ending["includes_you"] is True
        staying = client.post(
            f"{URL}/preview", json={"max_session_hours": 5}, headers=admin_auth_headers
        ).json()
        assert staying["includes_you"] is False

    def test_a_preview_saves_nothing(
        self, client, db, admin_auth_headers, seeded_company, env
    ):
        resp = client.post(
            f"{URL}/preview",
            json={"idle_timeout_minutes": 20},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        db.expire_all()
        assert (
            db.query(models.SessionSettings)
            .filter_by(company_id=seeded_company.id)
            .first()
            is None
        )

    def test_a_preview_checks_the_same_rules_as_a_save(
        self, client, admin_auth_headers, env
    ):
        resp = client.post(
            f"{URL}/preview",
            json={"idle_timeout_minutes": 5, "idle_warning_seconds": 300},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 422
        assert "idle_warning_seconds" in _field_errors(resp)
