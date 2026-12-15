from core.security import create_new_user_secret, encrypt_secret, generate_otp

# Cookie name must stay in sync with controllers._COOKIE_NAME
_COOKIE = "kamilora_refresh_token"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _login(client, email, password, **kwargs):
    """Perform a form-encoded login and return the response."""
    return client.post(
        "/auth/token",
        data={"username": email, "password": password},
        **kwargs,
    )


def _refresh(client, token: str, **kwargs):
    """Call /auth/refresh-token with the given token in the HttpOnly cookie."""
    return client.post(
        "/auth/refresh-token",
        cookies={_COOKIE: token},
        **kwargs,
    )


def _logout(client, token: str | None = None, **kwargs):
    """Call /auth/logout, optionally supplying a specific cookie value."""
    cookies = {_COOKIE: token} if token else {}
    return client.post("/auth/logout", cookies=cookies, **kwargs)


class TestRegister:
    def test_success(self, client, unique_email, user_password):
        response = client.post(
            "/auth/register",
            json={
                "email": unique_email,
                "password": user_password,
            },
        )
        assert response.status_code == 201
        assert "message" in response.json()

    def test_duplicate_email(self, client, registered_user):
        response = client.post(
            "/auth/register",
            json={
                "email": registered_user["email"],
                "password": "AnotherPass123!",
            },
        )
        assert response.status_code == 400

    def test_duplicate_email_differing_only_by_case(self, client, registered_user):
        response = client.post(
            "/auth/register",
            json={
                "email": registered_user["email"].upper(),
                "password": "AnotherPass123!",
            },
        )
        assert response.status_code == 400

    def test_invalid_email_format(self, client, user_password):
        response = client.post(
            "/auth/register",
            json={
                "email": "not-an-email",
                "password": user_password,
            },
        )
        assert response.status_code == 422


class TestVerifyEmail:
    def test_success(self, client, registered_user):
        otp = generate_otp(registered_user["secret"])
        response = client.post(
            "/auth/verify-email",
            json={
                "email": registered_user["email"],
                "otp": otp,
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == registered_user["email"]
        assert data["email_verified"] is True
        assert data["active"] is True

    def test_wrong_otp(self, client, registered_user, wrong_otp):
        response = client.post(
            "/auth/verify-email",
            json={
                "email": registered_user["email"],
                "otp": wrong_otp(registered_user["secret"]),
            },
        )
        assert response.status_code == 400

    def test_user_not_found(self, client):
        otp = generate_otp(encrypt_secret(create_new_user_secret()))
        response = client.post(
            "/auth/verify-email",
            json={
                "email": "ghost@example.com",
                "otp": otp,
            },
        )
        assert response.status_code == 404


class TestLogin:
    def test_success(self, client, verified_user):
        response = _login(client, verified_user["email"], verified_user["password"])

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert isinstance(data["permissions"], dict)

        # SEC-009: refresh_token must NOT be in the JSON body
        assert "refresh_token" not in data

        # Refresh token must be delivered via an HttpOnly cookie
        assert response.cookies.get(_COOKIE) is not None

    def test_email_is_case_insensitive(self, client, verified_user):
        email = verified_user["email"]
        for typed in (email.upper(), f"  {email.title()}  "):
            response = _login(client, typed, verified_user["password"])
            assert response.status_code == 200, typed

    def test_refresh_cookie_is_httponly(self, client, verified_user):
        """Set-Cookie header for the refresh token must carry the HttpOnly flag."""
        response = _login(client, verified_user["email"], verified_user["password"])
        set_cookie = response.headers.get("set-cookie", "")
        assert "httponly" in set_cookie.lower()

    def test_wrong_password(self, client, verified_user):
        response = _login(client, verified_user["email"], "WrongPassword!")
        assert response.status_code == 400

    def test_unverified_user_blocked(self, client, registered_user):
        response = _login(client, registered_user["email"], registered_user["password"])
        assert response.status_code == 400

    def test_nonexistent_user(self, client):
        response = _login(client, "nobody@example.com", "Password123!")
        assert response.status_code == 400


class TestRefreshToken:
    def test_deactivated_account_is_refused_with_its_own_code(
        self, client, db, verified_user
    ):
        """Deactivating a user ends their session at its next renewal, with a
        code a device holding offline data acts on (it deletes that data)."""
        from api.v1.users.models import User

        login = _login(client, verified_user["email"], verified_user["password"])
        token = login.cookies.get(_COOKIE)
        user = db.query(User).filter(User.email == verified_user["email"]).first()
        user.active = False
        db.commit()
        try:
            response = _refresh(client, token)
            assert response.status_code == 401, response.text
            assert response.json()["code"] == "account_inactive"
            # The token was used up: trying it again is a plain refusal.
            again = _refresh(client, token)
            assert again.status_code == 401
        finally:
            user.active = True
            db.commit()

    def test_success(self, client, verified_user):
        login = _login(client, verified_user["email"], verified_user["password"])
        refresh_cookie = login.cookies.get(_COOKIE)
        assert refresh_cookie is not None

        response = _refresh(client, refresh_cookie)
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        # SEC-009: new refresh token must also be in a cookie, not the body
        assert "refresh_token" not in data
        assert response.cookies.get(_COOKIE) is not None

    def test_invalid_token(self, client):
        response = _refresh(client, "invalid-token")
        assert response.status_code == 401

    def test_no_cookie_returns_401(self, isolated_client):
        """
        Calling /auth/refresh-token with no cookie at all must return 401.
        Uses isolated_client (no persistent cookies) so a cached login cookie
        from the shared session client cannot interfere.
        This replaces the old BUG-5 test that verified query-param tokens were
        rejected with 422 — the cookie is now the only accepted channel.
        """
        response = isolated_client.post("/auth/refresh-token")
        assert response.status_code == 401

    def test_token_in_query_param_is_ignored(self, isolated_client):
        """
        Token passed as a query param (not a cookie) does not authenticate.
        Uses isolated_client so the shared session cookie doesn't leak in.
        """
        response = isolated_client.post("/auth/refresh-token?refresh_token=some-token")
        assert response.status_code == 401

    def test_rotation_revokes_old_and_issues_new(self, client, db, verified_user):
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.users.models import User as UserModel

        user = (
            db.query(UserModel)
            .filter(UserModel.email == verified_user["email"])
            .first()
        )
        old_token_str = str(uuid.uuid4())
        db.add(
            RT(
                user_id=user.id,
                token=old_token_str,
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
                ip_address="testclient",
            )
        )
        db.commit()

        response = _refresh(client, old_token_str)
        assert response.status_code == 200

        # New refresh token arrives in the cookie, not the JSON body
        new_cookie = response.cookies.get(_COOKIE)
        assert new_cookie is not None
        assert new_cookie != old_token_str
        assert "refresh_token" not in response.json()

        db.expire_all()
        old_db_token = db.query(RT).filter(RT.token == old_token_str).first()
        assert old_db_token.revoked is True

    def test_revoked_token_returns_401(self, client, db, verified_user):
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.users.models import User as UserModel

        user = (
            db.query(UserModel)
            .filter(UserModel.email == verified_user["email"])
            .first()
        )
        token_str = str(uuid.uuid4())
        db.add(
            RT(
                user_id=user.id,
                token=token_str,
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=True,
                ip_address="testclient",
            )
        )
        db.commit()

        response = _refresh(client, token_str)
        assert response.status_code == 401
        # A revoked token means another login kicked this session → the
        # frontend uses `session_revoked` to offer the reclaim modal.
        assert response.json()["code"] == "session_revoked"

    def test_expired_token_returns_401(self, client, db, verified_user):
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.users.models import User as UserModel

        user = (
            db.query(UserModel)
            .filter(UserModel.email == verified_user["email"])
            .first()
        )
        token_str = str(uuid.uuid4())
        db.add(
            RT(
                user_id=user.id,
                token=token_str,
                expires_at=datetime.now(UTC) - timedelta(days=1),
                revoked=False,
                ip_address="testclient",
            )
        )
        db.commit()

        response = _refresh(client, token_str)
        assert response.status_code == 401
        # A naturally-expired (un-revoked) token is an inactivity timeout, NOT
        # a kick → distinct `session_expired` code so the frontend shows the
        # plain "session expired" message instead of the reclaim modal.
        assert response.json()["code"] == "session_expired"


class TestLogout:
    def test_success(self, client, db, verified_user):
        from api.v1.auth.models import RefreshToken as RT

        login = _login(client, verified_user["email"], verified_user["password"])
        refresh_token = login.cookies.get(_COOKIE)
        assert refresh_token is not None

        response = _logout(client, refresh_token)
        assert response.status_code == 200
        assert response.json()["message"] == "Logged out successfully"

        db.expire_all()
        token = db.query(RT).filter(RT.token == refresh_token).first()
        assert token.revoked is True

    def test_invalid_token_returns_401(self, client):
        response = _logout(client, "not-a-real-token")
        assert response.status_code == 401

    def test_no_cookie_returns_200(self, client):
        """Logout with no cookie is a no-op that still returns 200."""
        response = client.post("/auth/logout")
        assert response.status_code == 200


class TestIPVerification:
    def test_refresh_same_ip_succeeds(self, client, verified_user):
        """Refresh from same IP as login succeeds."""
        login = _login(client, verified_user["email"], verified_user["password"])
        token = login.cookies.get(_COOKIE)
        assert token is not None

        resp = _refresh(client, token)
        assert resp.status_code == 200
        assert "access_token" in resp.json()

    def test_refresh_from_new_ip_keeps_session_and_is_audited(
        self, client, db, verified_user
    ):
        """An IP change (Wi-Fi/VPN switch, rotating IPv6) no longer ends the
        session: the refresh succeeds and a session_ip_changed event records
        the old and new address."""
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        login = _login(client, verified_user["email"], verified_user["password"])
        token = login.cookies.get(_COOKIE)
        assert token is not None

        resp = _refresh(client, token, headers={"X-Forwarded-For": "9.9.9.9"})
        assert resp.status_code == 200, resp.text
        assert "access_token" in resp.json()

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id,
                AuthEvent.event_type == "session_ip_changed",
            )
            .first()
        )
        assert event is not None
        assert event.detail["new_ip"] == "9.9.9.9"

    def test_rotated_token_is_bound_to_new_ip(self, client, verified_user):
        """After a refresh from a new IP the next refresh from that IP is a
        plain rotation (no second IP-change event needed)."""
        login = _login(client, verified_user["email"], verified_user["password"])
        first = _refresh(
            client, login.cookies.get(_COOKIE), headers={"X-Forwarded-For": "9.9.9.9"}
        )
        second = _refresh(
            client, first.cookies.get(_COOKIE), headers={"X-Forwarded-For": "9.9.9.9"}
        )
        assert second.status_code == 200

    def test_new_ip_login_revokes_old_ip(self, client, db, verified_user):
        """Per-IP enforcement: login from new IP revokes the old IP's tokens."""
        # Login from testclient IP
        login = _login(client, verified_user["email"], verified_user["password"])
        first_cookie = login.cookies.get(_COOKIE)
        assert first_cookie is not None

        # Login from a different IP — should revoke testclient tokens
        _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Forwarded-For": "6.6.6.6"},
        )

        # Refresh from testclient should fail
        resp = _refresh(client, first_cookie)
        assert resp.status_code == 401


class TestAccountLockout:
    def test_locks_after_five_failed_attempts(self, client, db, verified_user):
        """Account is locked after MAX_FAILED_ATTEMPTS (5) wrong passwords."""
        from api.v1.users.models import User

        for _ in range(5):
            _login(client, verified_user["email"], "WrongPassword!")

        db.expire_all()
        user = db.query(User).filter(User.email == verified_user["email"]).first()
        assert user.is_locked is True

    def test_locked_account_returns_403(self, client, db, verified_user):
        """A locked account gets 403 even with correct password."""
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        user.is_locked = True
        db.commit()

        resp = _login(client, verified_user["email"], verified_user["password"])
        assert resp.status_code == 403
        assert "locked" in resp.json()["message"].lower()

    def test_successful_login_resets_failed_count(self, client, db, verified_user):
        """Successful login resets failed_login_attempts to 0."""
        from api.v1.users.models import User

        for _ in range(3):
            _login(client, verified_user["email"], "WrongPassword!")

        _login(client, verified_user["email"], verified_user["password"])

        db.expire_all()
        user = db.query(User).filter(User.email == verified_user["email"]).first()
        assert user.failed_login_attempts == 0


class TestVerifyTokenEdgeCases:
    def test_malformed_jwt_returns_400(self, client):
        """Malformed JWT used in an authenticated endpoint returns error."""
        resp = client.get(
            "/users/me",
            headers={"Authorization": "Bearer not.a.valid.jwt"},
        )
        assert resp.status_code == 400


class TestPerIPSessionEnforcement:
    """Single-session enforcement: any new login revokes all prior sessions.

    (Class kept for historical context — these tests now validate the
    single-session model that replaced the per-IP one.)
    """

    def test_login_does_not_return_session_id(self, client, verified_user):
        """No session_id in response."""
        resp = _login(client, verified_user["email"], verified_user["password"])
        assert resp.status_code == 200
        data = resp.json()
        assert "session_id" not in data or data.get("session_id") is None

    def test_second_login_revokes_all_prior_tokens(self, client, db, verified_user):
        """A new login revokes every prior active refresh token, regardless of IP."""
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.auth.service import _revoke_other_device_sessions
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()

        # Plant two tokens from different IPs — both should be revoked.
        token_a = str(uuid.uuid4())
        token_b = str(uuid.uuid4())
        db.add(
            RT(
                user_id=user.id,
                token=token_a,
                ip_address="10.0.0.1",
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.add(
            RT(
                user_id=user.id,
                token=token_b,
                ip_address="10.0.0.2",
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.commit()

        _revoke_other_device_sessions(db, user.id, None)
        db.commit()

        db.expire_all()
        a = db.query(RT).filter(RT.token == token_a).first()
        b = db.query(RT).filter(RT.token == token_b).first()
        assert a.revoked is True
        assert b.revoked is True

    def test_same_ip_tokens_also_revoked(self, client, db, verified_user):
        """Single-session: prior tokens from the same IP are also revoked."""
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.auth.service import _revoke_other_device_sessions
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()

        tokens = []
        for _ in range(3):
            t = str(uuid.uuid4())
            db.add(
                RT(
                    user_id=user.id,
                    token=t,
                    ip_address="10.0.0.1",
                    expires_at=datetime.now(UTC) + timedelta(days=7),
                    revoked=False,
                )
            )
            tokens.append(t)
        db.commit()

        _revoke_other_device_sessions(db, user.id, None)
        db.commit()

        db.expire_all()
        for t in tokens:
            row = db.query(RT).filter(RT.token == t).first()
            assert row.revoked is True, (
                "All prior tokens should be revoked under single-session"
            )

    def test_revoked_ip_gets_401_on_refresh(self, client, db, verified_user):
        """Login from a new IP revokes old IP; refresh from old IP returns 401."""
        # Login from testclient IP
        login_resp = _login(client, verified_user["email"], verified_user["password"])
        cookie = login_resp.cookies.get(_COOKIE)
        assert cookie is not None

        # Login from a different IP — this triggers single-session enforcement
        # which revokes testclient IP tokens
        resp2 = _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Forwarded-For": "10.0.0.99"},
        )
        assert resp2.status_code == 200

        # Now refresh from testclient IP using the old cookie — should be revoked
        resp = _refresh(client, cookie)
        assert resp.status_code == 401

    def test_forced_revocation_logs_audit_event(self, client, db, verified_user):
        """Revocation via _revoke_other_device_sessions writes a session_revoked event."""
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.audit import AuthEvent, EventType
        from api.v1.auth.models import RefreshToken as RT
        from api.v1.auth.service import _revoke_other_device_sessions
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()

        # Plant two prior tokens so enforcement has something to revoke.
        db.add(
            RT(
                user_id=user.id,
                token=str(uuid.uuid4()),
                ip_address="192.168.1.1",
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.add(
            RT(
                user_id=user.id,
                token=str(uuid.uuid4()),
                ip_address="192.168.1.2",
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.commit()

        affected, revoked_device_ids = _revoke_other_device_sessions(db, user.id, None)
        db.commit()
        assert affected == 2
        assert revoked_device_ids == []

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id,
                AuthEvent.event_type == EventType.session_revoked,
            )
            .order_by(AuthEvent.created_at.desc())
            .first()
        )
        assert event is not None, "Expected a session_revoked auth event"
        assert event.detail == {
            "reason": "new_login",
            "revoked_count": 2,
            "revoked_device_ids": [],
        }


# ── Single-session enforcement tests ──────────────────────────────────────


class TestSingleSessionEnforcement:
    """Logging in revokes all prior active refresh tokens for the user."""

    def test_second_login_revokes_first_session(self, client, db, verified_user):
        from api.v1.auth.models import RefreshToken

        # First login
        r1 = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert r1.status_code == 200
        first_cookie = r1.cookies.get("kamilora_refresh_token")
        assert first_cookie is not None

        # Second login (any IP, any agent) — must kick the first
        r2 = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert r2.status_code == 200

        # First refresh cookie should now be revoked in the DB
        first_token_row = (
            db.query(RefreshToken).filter(RefreshToken.token == first_cookie).first()
        )
        db.refresh(first_token_row)
        assert first_token_row.revoked is True

    def test_first_login_does_not_publish_revocation(
        self, monkeypatch, client, verified_user
    ):
        """A user logging in for the very first time must NOT publish
        session_revoked — there is no prior session to kick. This is the
        'phantom modal on first login' bug."""
        calls = []
        monkeypatch.setattr(
            "api.v1.auth.service.publish_session_revoked",
            lambda user_id,
            new_session_event_id=None,
            reason="new_login",
            revoked_device_ids=None: calls.append(user_id),
        )

        r = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert r.status_code == 200
        assert calls == [], f"publish_session_revoked called unexpectedly: {calls}"

    def test_second_login_publishes_revocation(
        self, monkeypatch, client, verified_user
    ):
        calls = []
        monkeypatch.setattr(
            "api.v1.auth.service.publish_session_revoked",
            lambda user_id,
            new_session_event_id=None,
            reason="new_login",
            revoked_device_ids=None: calls.append(user_id),
        )

        client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert len(calls) == 1

    def test_refresh_after_kick_returns_session_revoked_code(
        self, client, db, verified_user
    ):
        """After a second login revokes the first session, refreshing with
        the now-revoked cookie must return a 401 carrying the semantic
        `session_revoked` code so the frontend can show the modal."""
        r1 = _login(client, verified_user["email"], verified_user["password"])
        first_cookie = r1.cookies.get(_COOKIE)
        assert first_cookie is not None

        # Second login kicks the first session
        r2 = _login(client, verified_user["email"], verified_user["password"])
        assert r2.status_code == 200

        resp = _refresh(client, first_cookie)
        assert resp.status_code == 401
        body = resp.json()
        assert body["code"] == "session_revoked"
        assert body["message"] == "Session expired. Please login again."

    def test_refresh_with_unknown_token_returns_session_revoked_code(self, client):
        """An unknown/garbage refresh token is indistinguishable from a
        revoked one and should surface the same `session_revoked` code —
        we deliberately do not leak whether the token ever existed."""
        import uuid

        resp = _refresh(client, str(uuid.uuid4()))
        assert resp.status_code == 401
        body = resp.json()
        assert body["code"] == "session_revoked"
        assert body["message"] == "Session expired. Please login again."

    def test_refresh_without_cookie_does_not_use_session_revoked_code(self, client):
        """No refresh cookie: the controller short-circuits before the service
        runs. Response MUST NOT carry `session_revoked` — that would trigger the
        "accessed from another device" modal when no kick happened (the original
        bug). For an authenticated tab a missing cookie means the cookie's
        max-age lapsed, i.e. a natural inactivity timeout, so we surface
        `session_expired` instead; on first visit the bootstrap path treats any
        non-ok refresh as a redirect to /login with no modal."""
        client.cookies.clear()
        resp = client.post("/auth/refresh-token")
        assert resp.status_code == 401
        body = resp.json()
        assert body.get("code") != "session_revoked", body
        assert body.get("code") == "session_expired", body

    def test_login_returns_new_session_event_id(self, client, verified_user):
        """Every successful login must return a unique new_session_event_id
        so the frontend can suppress its own session_revoked echo."""
        r = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data.get("new_session_event_id"), str)
        assert len(data["new_session_event_id"]) >= 32  # uuid-ish

    def test_session_revoked_publish_includes_event_id(
        self, monkeypatch, client, verified_user
    ):
        """The Redis publish triggered by a kicking login must include the
        new login's event id so the kicker can ignore its own echo."""
        published = []
        monkeypatch.setattr(
            "api.v1.auth.service.publish_session_revoked",
            lambda user_id,
            new_session_event_id=None,
            reason="new_login",
            revoked_device_ids=None: published.append((user_id, new_session_event_id)),
        )

        # First login (no prior session — no publish)
        client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        # Second login (kicks first — must publish)
        r2 = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        assert len(published) == 1
        user_id, event_id = published[0]
        assert event_id is not None
        assert r2.json()["new_session_event_id"] == event_id


class TestReclaimSession:
    """The /auth/reclaim endpoint lets a kicked tab take the account back."""

    def test_reclaim_requires_bearer_token(self, client):
        """No Authorization header → 401."""
        client.cookies.clear()
        resp = client.post("/auth/reclaim")
        assert resp.status_code == 401

    def test_reclaim_revokes_other_sessions_and_issues_new_token(
        self, client, db, verified_user
    ):
        """Calling /auth/reclaim with a valid access token revokes all current
        refresh tokens for the user (kicking the other session) and issues a
        new pair. The response carries a fresh new_session_event_id."""
        from api.v1.auth.models import RefreshToken

        # Tab A logs in
        r1 = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        a_access = r1.json()["access_token"]

        # Tab B logs in — kicks Tab A's refresh token (cookie now Tab B's)
        client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        tab_b_cookie = client.cookies.get("kamilora_refresh_token")
        assert tab_b_cookie is not None

        # Tab A clicks Cancel: hits /auth/reclaim with its still-valid access token
        # (CSRF header is required by middleware; the test fixture disables CSRF)
        client.cookies.clear()
        resp = client.post(
            "/auth/reclaim",
            headers={"Authorization": f"Bearer {a_access}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body.get("new_session_event_id"), str)
        assert isinstance(body.get("access_token"), str)

        # Tab B's refresh token must now be revoked
        tab_b_row = (
            db.query(RefreshToken).filter(RefreshToken.token == tab_b_cookie).first()
        )
        db.refresh(tab_b_row)
        assert tab_b_row.revoked is True

    def test_reclaim_publishes_session_revoked(
        self, monkeypatch, client, verified_user
    ):
        published = []
        monkeypatch.setattr(
            "api.v1.auth.service.publish_session_revoked",
            lambda user_id,
            new_session_event_id=None,
            reason="new_login",
            revoked_device_ids=None: published.append(
                (user_id, new_session_event_id, reason)
            ),
        )
        r1 = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        a_access = r1.json()["access_token"]
        client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        published.clear()  # only count the reclaim's publish

        client.cookies.clear()
        client.post(
            "/auth/reclaim",
            headers={"Authorization": f"Bearer {a_access}"},
        )
        assert len(published) == 1, published
        assert published[0][1] is not None  # event id present
        # Reclaim publishes with reason="reclaim" so the kicked tab silently
        # signs out instead of offering another reclaim modal (no ping-pong).
        assert published[0][2] == "reclaim"


# ── Device-scoped sessions: one machine per user, multi-tab OK ─────────────


class TestDeviceScopedSessions:
    """Logging in from the SAME device (X-Device-Id) must not kick sibling
    tabs on that device; a DIFFERENT device must still be kicked, exactly as
    single-session enforcement did before device scoping was added."""

    def test_same_device_second_login_does_not_revoke_first(
        self, client, db, verified_user
    ):
        from api.v1.auth.models import RefreshToken

        r1 = _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-a"},
        )
        first_cookie = r1.cookies.get(_COOKIE)
        assert first_cookie is not None

        r2 = _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-a"},
        )
        assert r2.status_code == 200

        db.expire_all()
        first_row = (
            db.query(RefreshToken).filter(RefreshToken.token == first_cookie).first()
        )
        assert first_row.revoked is False

    def test_different_device_login_revokes_other_device(
        self, client, db, verified_user
    ):
        from api.v1.auth.models import RefreshToken

        r1 = _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-a"},
        )
        first_cookie = r1.cookies.get(_COOKIE)
        assert first_cookie is not None

        r2 = _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-b"},
        )
        assert r2.status_code == 200

        db.expire_all()
        first_row = (
            db.query(RefreshToken).filter(RefreshToken.token == first_cookie).first()
        )
        assert first_row.revoked is True

    def test_publish_carries_revoked_device_ids(
        self, monkeypatch, client, verified_user
    ):
        published = []
        monkeypatch.setattr(
            "api.v1.auth.service.publish_session_revoked",
            lambda user_id,
            new_session_event_id=None,
            reason="new_login",
            revoked_device_ids=None: published.append(revoked_device_ids),
        )
        _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-a"},
        )
        _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-b"},
        )
        assert published == [["device-a"]]

    def test_legacy_null_device_token_always_revoked_as_other(
        self, client, db, verified_user
    ):
        """A pre-rollout token (device_id NULL) is always treated as a
        different device, even when the new login also has no device id —
        matching the old blanket-revoke behavior until it self-heals."""
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        legacy_token = str(uuid.uuid4())
        db.add(
            RT(
                user_id=user.id,
                token=legacy_token,
                ip_address="testclient",
                device_id=None,
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.commit()

        r = _login(
            client,
            verified_user["email"],
            verified_user["password"],
            headers={"X-Device-Id": "device-a"},
        )
        assert r.status_code == 200

        db.expire_all()
        legacy_row = db.query(RT).filter(RT.token == legacy_token).first()
        assert legacy_row.revoked is True

    def test_reclaim_only_revokes_other_device(self, client, db, verified_user):
        """Reclaiming from device-a must not touch device-a's own other
        tokens, only a different device's. A real different-device login
        already revokes every other device's tabs in one shot (there is
        never a moment with two live devices reachable end-to-end), so this
        exercises the service function directly against a planted two-device
        state to pin down its scoping contract."""
        import uuid
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.auth.service import reclaim_session
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        device_a_token = str(uuid.uuid4())
        device_b_token = str(uuid.uuid4())
        db.add(
            RT(
                user_id=user.id,
                token=device_a_token,
                ip_address="testclient",
                device_id="device-a",
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.add(
            RT(
                user_id=user.id,
                token=device_b_token,
                ip_address="testclient",
                device_id="device-b",
                expires_at=datetime.now(UTC) + timedelta(days=7),
                revoked=False,
            )
        )
        db.commit()

        reclaim_session(db, user.id, "testclient", device_id="device-a")

        db.expire_all()
        device_a_row = db.query(RT).filter(RT.token == device_a_token).first()
        device_b_row = db.query(RT).filter(RT.token == device_b_token).first()
        assert device_a_row.revoked is False
        assert device_b_row.revoked is True


class TestRotationRaceGrace:
    """Sibling tabs on the SAME device sharing one refresh-token cookie can
    race a near-simultaneous refresh. The straggler must be re-issued the
    already-rotated pair instead of being told the session was revoked."""

    def _login_and_refresh_once(self, client, device_id="device-a"):
        r1 = _login(
            client,
            self.email,
            self.password,
            headers={"X-Device-Id": device_id},
        )
        old_cookie = r1.cookies.get(_COOKIE)
        r2 = _refresh(client, old_cookie, headers={"X-Device-Id": device_id})
        assert r2.status_code == 200
        new_cookie = r2.cookies.get(_COOKIE)
        return old_cookie, new_cookie

    def test_straggler_within_grace_window_is_reissued(self, client, db, verified_user):
        self.email = verified_user["email"]
        self.password = verified_user["password"]
        old_cookie, new_cookie = self._login_and_refresh_once(client)

        # A sibling tab presents the same now-rotated old cookie shortly after.
        straggler = _refresh(client, old_cookie, headers={"X-Device-Id": "device-a"})
        assert straggler.status_code == 200
        assert straggler.cookies.get(_COOKIE) == new_cookie

        # No extra token was minted — still exactly one active token.
        from api.v1.auth.models import RefreshToken as RT
        from api.v1.users.models import User

        db.expire_all()
        user = db.query(User).filter(User.email == self.email).first()
        active = db.query(RT).filter(RT.user_id == user.id, RT.revoked.is_(False)).all()
        assert len(active) == 1
        assert active[0].token == new_cookie

    def test_straggler_two_rotations_behind_is_reissued(
        self, client, db, verified_user
    ):
        """Several tabs refreshing in a burst rotate the token more than once;
        a tab still holding the original must get the pair the chain ends in,
        not a session_revoked kick."""
        self.email = verified_user["email"]
        self.password = verified_user["password"]
        t0, t1 = self._login_and_refresh_once(client)
        r2 = _refresh(client, t1, headers={"X-Device-Id": "device-a"})
        assert r2.status_code == 200
        t2 = r2.cookies.get(_COOKIE)

        straggler = _refresh(client, t0, headers={"X-Device-Id": "device-a"})
        assert straggler.status_code == 200, straggler.text
        assert straggler.cookies.get(_COOKIE) == t2

    def test_straggler_chain_broken_by_logout_is_rejected(
        self, client, db, verified_user
    ):
        """If the token the chain leads to was logged out, the grace path must
        not resurrect the session."""
        self.email = verified_user["email"]
        self.password = verified_user["password"]
        t0, t1 = self._login_and_refresh_once(client)
        _logout(client, t1)

        straggler = _refresh(client, t0, headers={"X-Device-Id": "device-a"})
        assert straggler.status_code == 401

    def test_straggler_outside_grace_window_is_rejected(
        self, client, db, verified_user
    ):
        from datetime import UTC, datetime, timedelta

        from api.v1.auth.models import RefreshToken as RT
        from api.v1.auth.service import ROTATION_GRACE_SECONDS

        self.email = verified_user["email"]
        self.password = verified_user["password"]
        old_cookie, _new_cookie = self._login_and_refresh_once(client)

        old_row = db.query(RT).filter(RT.token == old_cookie).first()
        old_row.revoked_at = datetime.now(UTC) - timedelta(
            seconds=ROTATION_GRACE_SECONDS + 5
        )
        db.commit()

        straggler = _refresh(client, old_cookie, headers={"X-Device-Id": "device-a"})
        assert straggler.status_code == 401
        assert straggler.json()["code"] == "session_revoked"

    def test_straggler_from_different_device_is_rejected(self, client, verified_user):
        """A stale/reused token presented by a genuinely different device
        must NOT get the race-grace leniency — this is the real token-reuse
        case the grace window must not weaken."""
        self.email = verified_user["email"]
        self.password = verified_user["password"]
        old_cookie, _new_cookie = self._login_and_refresh_once(client)

        straggler = _refresh(client, old_cookie, headers={"X-Device-Id": "device-b"})
        assert straggler.status_code == 401
        assert straggler.json()["code"] == "session_revoked"
