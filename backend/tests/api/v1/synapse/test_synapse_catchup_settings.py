"""Phase 6 (ADR 0001 D12, D14): admin settings page + AI catch-up."""

import pytest


def _channel(client, user, name="catchup"):
    return client.post(
        "/synapse/channels", json={"name": name}, headers=user["headers"]
    ).json()["id"]


@pytest.fixture
def admin(db, user_b):
    from api.v1.users.models import User

    u = db.get(User, user_b["id"])
    u.is_admin = True
    db.commit()
    return user_b


@pytest.fixture
def ai_user(db, user_a, seeded_company):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "ai_assistant",
            SecurityGroup.name == "AI Assistant User",
        )
        .first()
    )
    db.add(
        UserGroup(user_id=user_a["id"], group_id=group.id, company_id=seeded_company.id)
    )
    db.commit()
    return user_a


@pytest.fixture
def ai_on(monkeypatch, db, seeded_company):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
    seeded_company.synapse_ai_catchup_enabled = True
    db.commit()
    yield
    seeded_company.synapse_ai_catchup_enabled = False
    db.commit()


@pytest.fixture
def queued(monkeypatch):
    from api.v1.synapse import tasks

    calls = []
    monkeypatch.setattr(tasks.run_catchup, "delay", lambda **kw: calls.append(kw))
    return calls


def test_admin_settings_are_admin_only_and_partial(client, user_a, admin):
    assert (
        client.get("/synapse/settings/admin", headers=user_a["headers"]).status_code
        == 403
    )
    before = client.get("/synapse/settings/admin", headers=admin["headers"]).json()
    assert before["ai_catchup_enabled"] is False  # off by default

    saved = client.patch(
        "/synapse/settings/admin",
        json={"message_retention_days": 90},
        headers=admin["headers"],
    ).json()
    assert saved["message_retention_days"] == 90
    assert saved["reply_reminder_minutes"] == before["reply_reminder_minutes"]

    bad = client.patch(
        "/synapse/settings/admin",
        json={"message_retention_days": 0},
        headers=admin["headers"],
    )
    assert bad.status_code == 422
    client.patch(
        "/synapse/settings/admin",
        json={"message_retention_days": None},
        headers=admin["headers"],
    )


def test_catchup_refused_while_switched_off(client, ai_user, user_b, queued):
    cid = _channel(client, ai_user)
    resp = client.post(
        f"/synapse/channels/{cid}/catch-up", json={}, headers=ai_user["headers"]
    )
    assert resp.status_code == 403
    features = client.get("/synapse/features", headers=ai_user["headers"]).json()
    assert features == {"ai_catchup": False}
    assert queued == []


def test_catchup_needs_ai_permission(client, user_a, user_b, ai_on, queued):
    cid = _channel(client, user_b)
    client.post(f"/synapse/channels/{cid}/join", headers=user_a["headers"])
    resp = client.post(
        f"/synapse/channels/{cid}/catch-up", json={}, headers=user_a["headers"]
    )
    assert resp.status_code == 403
    assert "AI Assistant access" in resp.text


def test_catchup_queues_unread_only_with_cooldown(
    client, ai_user, user_b, ai_on, queued
):
    cid = _channel(client, user_b)
    client.post(f"/synapse/channels/{cid}/join", headers=ai_user["headers"])
    assert (
        client.post(
            f"/synapse/channels/{cid}/catch-up", json={}, headers=ai_user["headers"]
        ).status_code
        == 409
    )  # an empty chat has nothing to summarise

    for text in ("Batch QDEV-2026-0042 failed", "Can someone check the freezer?"):
        client.post(
            f"/synapse/channels/{cid}/messages",
            json={"body": text},
            headers=user_b["headers"],
        )
    assert client.get("/synapse/features", headers=ai_user["headers"]).json() == {
        "ai_catchup": True
    }
    resp = client.post(
        f"/synapse/channels/{cid}/catch-up", json={}, headers=ai_user["headers"]
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["message_count"] == 2
    transcript = queued[0]["transcript"]
    assert transcript.index("QDEV-2026-0042") < transcript.index(
        "freezer"
    )  # oldest first
    assert "Bob Tester" in transcript

    again = client.post(
        f"/synapse/channels/{cid}/catch-up", json={}, headers=ai_user["headers"]
    )
    assert again.status_code == 429


def test_run_catchup_streams_and_reports_errors(monkeypatch):
    from api.v1.ai_assistant.llm import factory
    from api.v1.ai_assistant.llm.types import CompletionResult, StreamDone, TextDelta
    from api.v1.synapse import tasks

    published = []
    monkeypatch.setattr("core.cache.publish_to_user", lambda *a: published.append(a))

    async def fake_stream(chain, messages, **kw):
        assert messages[0].role == "system"
        yield TextDelta(text="Summary\n" + "x" * 130)
        yield TextDelta(text="\nAction items\n- None")
        yield StreamDone(result=CompletionResult(text="FULL"))

    monkeypatch.setattr(factory, "stream_with_fallback", fake_stream)
    out = tasks.run_catchup(
        request_id="r1", channel_id="c1", user_id="u1", transcript="t"
    )
    assert out["status"] == "ok"
    events = [p[2] for p in published]
    assert any("delta" in e for e in events)
    assert events[-1]["done"] is True and events[-1]["text"] == "FULL"

    async def broken(chain, messages, **kw):
        raise RuntimeError("provider down")
        yield  # pragma: no cover

    published.clear()
    monkeypatch.setattr(factory, "stream_with_fallback", broken)
    out = tasks.run_catchup(
        request_id="r2", channel_id="c1", user_id="u1", transcript="t"
    )
    assert out["status"] == "error"
    assert "error" in published[-1][2]


def test_assistant_still_cannot_read_synapse():
    from api.v1.ai_assistant.tools.policy import MODULE_ACCESS, Access

    assert MODULE_ACCESS["synapse"] is Access.DENY


def test_catchup_uses_cursor_from_when_chat_was_opened(
    client, ai_user, user_b, ai_on, queued
):
    cid = _channel(client, user_b, "opened")
    client.post(f"/synapse/channels/{cid}/join", headers=ai_user["headers"])
    client.post(f"/synapse/channels/{cid}/read", json={}, headers=ai_user["headers"])
    client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "while you were out"},
        headers=user_b["headers"],
    )
    opened = client.get(f"/synapse/channels/{cid}", headers=ai_user["headers"]).json()
    assert opened["last_read_at"] is not None
    # Opening the chat marks it read…
    client.post(f"/synapse/channels/{cid}/read", json={}, headers=ai_user["headers"])
    url = f"/synapse/channels/{cid}/catch-up"
    # …but the cursor kept from opening still finds what was unread.
    resp = client.post(
        url, json={"since": opened["last_read_at"]}, headers=ai_user["headers"]
    )
    assert resp.status_code == 202, resp.text
    assert resp.json() | {"request_id": None} == {
        "request_id": None,
        "message_count": 1,
        "mode": "unread",
    }


def test_nothing_unread_recaps_recent_conversation(
    client, ai_user, user_b, ai_on, queued
):
    cid = _channel(client, user_b, "recap")
    client.post(f"/synapse/channels/{cid}/join", headers=ai_user["headers"])
    client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "Can you send the protocol?"},
        headers=user_b["headers"],
    )
    client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "I'll send it by Friday"},
        headers=ai_user["headers"],
    )
    client.post(f"/synapse/channels/{cid}/read", json={}, headers=ai_user["headers"])

    resp = client.post(
        f"/synapse/channels/{cid}/catch-up", json={}, headers=ai_user["headers"]
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["mode"] == "recent"
    assert resp.json()["message_count"] == 2
    job = queued[-1]
    assert job["mode"] == "recent"
    assert "You (Alice Tester): I'll send it by Friday" in job["transcript"]
    assert "Bob Tester: Can you send the protocol?" in job["transcript"]


@pytest.mark.parametrize(
    ("flag", "apps"),
    [
        (False, None),  # deployment switch off
        (True, ["dashboard", "settings", "synapse"]),  # AI not in the region's apps
    ],
)
def test_ai_hidden_and_locked_where_region_has_no_ai(
    client, monkeypatch, db, seeded_company, admin, ai_user, user_b, queued, flag, apps
):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", flag)
    monkeypatch.setattr(config, "ENABLED_APPS", apps)

    settings = client.get("/synapse/settings/admin", headers=admin["headers"]).json()
    assert settings["ai_available"] is False
    assert settings["ai_provider"] is None

    refused = client.patch(
        "/synapse/settings/admin",
        json={"ai_catchup_enabled": True},
        headers=admin["headers"],
    )
    assert refused.status_code == 422
    assert "region" in refused.json()["details"]["fields"]["ai_catchup_enabled"]

    # Even if the company switch was left on from before, nothing turns on.
    seeded_company.synapse_ai_catchup_enabled = True
    db.commit()
    try:
        assert client.get("/synapse/features", headers=ai_user["headers"]).json() == {
            "ai_catchup": False
        }
        cid = _channel(client, user_b, f"region-{flag}")
        client.post(f"/synapse/channels/{cid}/join", headers=ai_user["headers"])
        resp = client.post(
            f"/synapse/channels/{cid}/catch-up", json={}, headers=ai_user["headers"]
        )
        assert resp.status_code == 403
        assert queued == []
        # Switching it OFF is always allowed.
        off = client.patch(
            "/synapse/settings/admin",
            json={"ai_catchup_enabled": False},
            headers=admin["headers"],
        )
        assert off.status_code == 200
    finally:
        seeded_company.synapse_ai_catchup_enabled = False
        db.commit()


def test_ai_available_when_region_lists_it(client, monkeypatch, admin):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
    monkeypatch.setattr(config, "ENABLED_APPS", ["settings", "synapse", "ai-assistant"])
    settings = client.get("/synapse/settings/admin", headers=admin["headers"]).json()
    assert settings["ai_available"] is True
