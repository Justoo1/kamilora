"""SSE endpoint: streams session_revoked events to authenticated clients."""

import threading
import time

from core.cache import publish_session_revoked

_COOKIE = "kamilora_refresh_token"


def _login_and_get_cookie(client, verified_user):
    r = client.post(
        "/auth/token",
        data={
            "username": verified_user["email"],
            "password": verified_user["password"],
        },
    )
    assert r.status_code == 200
    return r.cookies.get(_COOKIE)


def test_sse_endpoint_requires_refresh_cookie(client):
    """No cookie → 401, no stream opened."""
    client.cookies.clear()
    resp = client.get("/auth/events/stream")
    assert resp.status_code == 401


def test_sse_endpoint_rejects_revoked_cookie(client, verified_user):
    """A revoked cookie must be refused — no stream, no leak."""
    cookie = _login_and_get_cookie(client, verified_user)
    # Second login revokes the first cookie
    client.post(
        "/auth/token",
        data={
            "username": verified_user["email"],
            "password": verified_user["password"],
        },
    )
    client.cookies.clear()
    resp = client.get("/auth/events/stream", cookies={_COOKIE: cookie})
    assert resp.status_code == 401


def test_sse_endpoint_forwards_session_revoked(client, verified_user, db):
    """When publish_session_revoked is called for this user, the open SSE
    stream must emit a session_revoked event."""
    from api.v1.auth.models import RefreshToken

    cookie = _login_and_get_cookie(client, verified_user)
    token_row = db.query(RefreshToken).filter(RefreshToken.token == cookie).first()
    user_id = token_row.user_id

    received: list[str] = []

    def reader():
        with client.stream(
            "GET", "/auth/events/stream", cookies={_COOKIE: cookie}
        ) as resp:
            assert resp.status_code == 200
            for chunk in resp.iter_lines():
                received.append(chunk)
                if "session_revoked" in chunk:
                    return

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    # Give the subscriber time to register
    time.sleep(0.5)
    publish_session_revoked(user_id)
    t.join(timeout=10.0)

    assert any("session_revoked" in line for line in received), (
        f"session_revoked not seen in stream: {received}"
    )


def test_sse_endpoint_forwards_revoked_device_ids(client, verified_user, db):
    """The session_revoked payload must carry revoked_device_ids so sibling
    tabs on an untouched device can tell an event doesn't apply to them."""
    import json

    from api.v1.auth.models import RefreshToken

    cookie = _login_and_get_cookie(client, verified_user)
    token_row = db.query(RefreshToken).filter(RefreshToken.token == cookie).first()
    user_id = token_row.user_id

    received: list[str] = []

    def reader():
        with client.stream(
            "GET", "/auth/events/stream", cookies={_COOKIE: cookie}
        ) as resp:
            assert resp.status_code == 200
            seen_event = False
            for chunk in resp.iter_lines():
                received.append(chunk)
                # The event line arrives before its data line — keep reading
                # one more line past it to capture the payload itself.
                if seen_event and chunk.startswith("data:"):
                    return
                if "event: session_revoked" in chunk:
                    seen_event = True

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    time.sleep(0.5)
    publish_session_revoked(user_id, revoked_device_ids=["device-a"])
    t.join(timeout=10.0)

    data_lines = [line for line in received if line.startswith("data:")]
    payloads = [json.loads(line[len("data:") :]) for line in data_lines]
    assert any(p.get("revoked_device_ids") == ["device-a"] for p in payloads), payloads


def test_event_streams_never_touch_the_database_on_the_event_loop(
    client, verified_user, db, monkeypatch
):
    """The stream routes are async. A pooled checkout on the event loop blocks
    the whole server while the pool is busy, and the other requests need the
    loop to give their connections back: opening several tabs froze staging
    until the pool timed out (2026-12-03). Their lookups must run in a thread."""
    import asyncio

    from fastapi import HTTPException

    import api.v1.auth.sse as auth_sse
    import api.v1.synapse.sse as synapse_sse
    from api.v1.auth.service import create_access_token

    calls: list[tuple[str, bool]] = []

    def watch(name, real, stop):
        def session():
            try:
                asyncio.get_running_loop()
                on_loop = True
            except RuntimeError:
                on_loop = False
            calls.append((name, on_loop))
            if stop:  # answer 401 so the test doesn't open an endless stream
                raise HTTPException(status_code=401, detail="stop")
            return real()

        return session

    monkeypatch.setattr(
        auth_sse, "SessionLocal", watch("auth", auth_sse.SessionLocal, False)
    )
    monkeypatch.setattr(
        synapse_sse, "SessionLocal", watch("synapse", synapse_sse.SessionLocal, True)
    )

    client.cookies.clear()
    assert (
        client.get(
            "/auth/events/stream", cookies={_COOKIE: "not-a-session"}
        ).status_code
        == 401
    )
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == verified_user["email"]).one()
    token = create_access_token(email=user.email, user_id=user.id, groups=[])
    assert client.get(f"/synapse/events/stream?token={token}").status_code == 401

    assert calls == [("auth", False), ("synapse", False)]
