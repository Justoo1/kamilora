"""Tests for the Redis pub/sub helper used by single-session enforcement."""

import json
from uuid import uuid4

import pytest

from core.cache import (
    SESSION_EVENTS_CHANNEL,
    get_redis,
    publish_session_revoked,
)


@pytest.fixture
def user_id():
    return uuid4()


def test_publish_session_revoked_writes_to_channel(user_id):
    """The publisher should send a JSON-encoded session_revoked message
    on the channel named after the user_id."""
    pubsub = get_redis().pubsub()
    channel = SESSION_EVENTS_CHANNEL.format(user_id=user_id)
    pubsub.subscribe(channel)

    # Drain the subscribe confirmation
    _ = pubsub.get_message(timeout=1.0)

    publish_session_revoked(user_id)

    msg = pubsub.get_message(timeout=2.0, ignore_subscribe_messages=True)
    assert msg is not None, "No message received from Redis"
    assert msg["type"] == "message"
    payload = json.loads(msg["data"])
    assert payload["event"] == "session_revoked"
    assert "ts" in payload
    # new field — should be None when not supplied
    assert payload.get("new_session_event_id") is None
    # reason defaults to "new_login" when not supplied
    assert payload.get("reason") == "new_login"

    pubsub.unsubscribe(channel)
    pubsub.close()


def test_publish_reclaim_reason(user_id):
    """Verify reason='reclaim' is forwarded in the published payload."""
    pubsub = get_redis().pubsub()
    channel = SESSION_EVENTS_CHANNEL.format(user_id=user_id)
    pubsub.subscribe(channel)
    _ = pubsub.get_message(timeout=1.0)

    publish_session_revoked(user_id, new_session_event_id="abc", reason="reclaim")

    msg = pubsub.get_message(timeout=2.0, ignore_subscribe_messages=True)
    assert msg is not None
    payload = json.loads(msg["data"])
    assert payload["reason"] == "reclaim"
    assert payload["new_session_event_id"] == "abc"

    pubsub.unsubscribe(channel)
    pubsub.close()


def test_publish_swallows_redis_errors(monkeypatch, user_id):
    """If Redis is unavailable the publish helper must NOT raise — auth flows
    cannot be blocked by a transient cache failure."""

    class _BadRedis:
        def publish(self, *args, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setattr("core.cache.get_redis", lambda: _BadRedis())

    # Should not raise
    publish_session_revoked(user_id)
