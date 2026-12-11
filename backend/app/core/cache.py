import json

import redis

from core.config import config
from core.loggers import logger

_redis_client = None

PERM_CACHE_TTL = 300  # 5 minutes
PERM_CACHE_KEY = "auth:perms:{user_id}"


def get_redis() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(config.REDIS_URL, decode_responses=True)
    return _redis_client


def get_user_groups_cache(user_id) -> list[dict] | None:
    """Return cached groups list or None on miss/error."""
    try:
        raw = get_redis().get(PERM_CACHE_KEY.format(user_id=user_id))
        return json.loads(raw) if raw else None
    except Exception as exc:
        logger.warning("Redis cache read failed for user %s: %s", user_id, exc)
        return None  # fail open — fall back to DB


def set_user_groups_cache(user_id, groups: list[dict]) -> None:
    """Cache serialised groups list with TTL. Falls back silently on error."""
    try:
        get_redis().setex(
            PERM_CACHE_KEY.format(user_id=user_id),
            PERM_CACHE_TTL,
            json.dumps(groups),
        )
    except Exception as exc:
        logger.warning("Redis cache write failed for user %s: %s", user_id, exc)


def invalidate_user_groups_cache(user_id) -> None:
    """Delete cached groups for a user. Falls back silently on error."""
    try:
        get_redis().delete(PERM_CACHE_KEY.format(user_id=user_id))
    except Exception as exc:
        logger.warning("Redis cache invalidation failed for user %s: %s", user_id, exc)


# ── Session pub/sub ─────────────────────────────────────────────────────────
# Used by single-session enforcement: a new login publishes session_revoked
# to the user's channel; any open SSE connection forwards the message to the
# browser so the kicked tab shows the "Session Disconnected" modal.

from datetime import UTC, datetime  # noqa: E402

SESSION_EVENTS_CHANNEL = "user:{user_id}:events"


def publish_session_revoked(
    user_id,
    new_session_event_id: str | None = None,
    reason: str = "new_login",
    revoked_device_ids: list[str] | None = None,
) -> None:
    """Notify any open SSE connection for this user that their session was revoked.

    Best-effort: swallows Redis errors so a transient cache outage cannot block
    a successful login.

    If `new_session_event_id` is provided, it is included in the published
    payload so the new-login tab (which knows the same id from its response)
    can suppress its own echo.

    `reason` distinguishes a normal login kick ("new_login" — kicked tab gets
    the reclaim modal) from a kick caused by the OLD tab reclaiming back via
    /auth/reclaim ("reclaim" — kicked tab is silently signed out, no reclaim
    option, to prevent ping-pong).

    `revoked_device_ids` lists the device ids actually revoked. This channel
    is per-USER, not per-device, so every open tab of every device for this
    user receives the event — the frontend uses this list to ignore events
    that don't apply to its own device (sibling tabs on an untouched device).
    """
    try:
        payload = json.dumps(
            {
                "event": "session_revoked",
                "ts": datetime.now(UTC).isoformat(),
                "new_session_event_id": new_session_event_id,
                "reason": reason,
                "revoked_device_ids": revoked_device_ids or [],
            }
        )
        get_redis().publish(
            SESSION_EVENTS_CHANNEL.format(user_id=user_id),
            payload,
        )
    except Exception as exc:
        logger.warning("Redis publish session_revoked failed for %s: %s", user_id, exc)


# ── Synapse pub/sub ──────────────────────────────────────────────────────────
# A dedicated per-user channel for the Synapse messaging app: new channel
# messages, inbox notifications and read receipts are published here and
# forwarded to the browser over the /synapse/events/stream SSE connection.

SYNAPSE_EVENTS_CHANNEL = "user:{user_id}:synapse"


def publish_to_user(user_id, event_type: str, data: dict) -> None:
    """Publish a Synapse realtime event to a single user's channel.

    Best-effort: a transient Redis outage must never break the originating
    request (posting a message still succeeds; the recipient just falls back to
    polling on their next fetch).
    """
    try:
        payload = json.dumps(
            {
                "event": event_type,
                "ts": datetime.now(UTC).isoformat(),
                "data": data,
            }
        )
        get_redis().publish(
            SYNAPSE_EVENTS_CHANNEL.format(user_id=user_id),
            payload,
        )
    except Exception as exc:
        logger.warning("Redis publish synapse event failed for %s: %s", user_id, exc)


# ── AI Assistant pub/sub ─────────────────────────────────────────────────────
# A dedicated per-user channel for the AI Assistant: turn lifecycle events,
# batched token deltas, tool events and pending-action cards are published here
# (by the `ai`-queue Celery worker) and forwarded to the browser over the
# /ai_assistant/events/stream SSE connection. Separate from the Synapse channel
# so the inbox listener never has to filter high-frequency token deltas.

AI_EVENTS_CHANNEL = "user:{user_id}:ai"


def publish_ai_event(user_id, event_type: str, data: dict) -> None:
    """Publish an AI Assistant realtime event to a single user's channel.

    Best-effort like every publisher here: deltas are ephemeral by design and
    the persisted AIMessage is the durable record, so a transient Redis outage
    only costs liveness — the client refetches on its next poll/reconnect.
    """
    try:
        payload = json.dumps(
            {
                "event": event_type,
                "ts": datetime.now(UTC).isoformat(),
                "data": data,
            }
        )
        get_redis().publish(
            AI_EVENTS_CHANNEL.format(user_id=user_id),
            payload,
        )
    except Exception as exc:
        logger.warning("Redis publish ai event failed for %s: %s", user_id, exc)


# ── Synapse presence ─────────────────────────────────────────────────────────
# Tracks which users currently have an open Synapse SSE connection (a proxy for
# "online"). Backed by a Redis Set of connection ids per user (not a plain
# counter) so multi-tab/multi-device sessions are handled correctly: a set
# self-heals from an ungraceful disconnect (crashed tab, no `finally` run)
# because the whole key expires via TTL once the last surviving connection
# stops refreshing it, whereas a scalar counter could never expire "one unit"
# and would drift permanently after a crash.

PRESENCE_KEY = "synapse:presence:{user_id}"
PRESENCE_TTL = 40  # seconds — > 2x the 15s SSE heartbeat, absorbs one missed tick
PRESENCE_EVENTS_CHANNEL = "company:{company_id}:presence"


def mark_user_online(user_id, connection_id: str) -> bool:
    """Register one open SSE connection for a user.

    Returns True iff this was the user's first open connection (i.e. they were
    previously offline) — the caller should broadcast a presence change only
    in that case, not on every additional tab.
    """
    try:
        key = PRESENCE_KEY.format(user_id=user_id)
        r = get_redis()
        was_empty = r.scard(key) == 0
        r.sadd(key, connection_id)
        r.expire(key, PRESENCE_TTL)
        return was_empty
    except Exception as exc:
        logger.warning("Redis mark_user_online failed for %s: %s", user_id, exc)
        return False  # fail open: never broadcast a spurious "online" on error


def refresh_user_online(user_id) -> None:
    """Refresh the presence TTL on each SSE heartbeat so a live connection's
    online status never lapses. Falls back silently on error."""
    try:
        get_redis().expire(PRESENCE_KEY.format(user_id=user_id), PRESENCE_TTL)
    except Exception as exc:
        logger.warning("Redis refresh_user_online failed for %s: %s", user_id, exc)


def mark_user_offline(user_id, connection_id: str) -> bool:
    """Remove one closed connection.

    Returns True iff the user now has NO remaining open connections (i.e. this
    was their last tab) — the caller should broadcast "offline" only then.
    """
    try:
        key = PRESENCE_KEY.format(user_id=user_id)
        r = get_redis()
        r.srem(key, connection_id)
        if r.scard(key) == 0:
            r.delete(key)
            return True
        r.expire(key, PRESENCE_TTL)
        return False
    except Exception as exc:
        logger.warning("Redis mark_user_offline failed for %s: %s", user_id, exc)
        return False  # fail open: never wrongly announce "offline" on error


def is_user_online(user_id) -> bool:
    try:
        return get_redis().exists(PRESENCE_KEY.format(user_id=user_id)) > 0
    except Exception as exc:
        logger.warning("Redis is_user_online failed for %s: %s", user_id, exc)
        return False


def get_online_user_ids(user_ids: list) -> set[str]:
    """Batch presence check via a single pipelined round trip. Falls back to
    an empty set on error rather than raising, since presence is never
    load-bearing for the rest of the app to function."""
    if not user_ids:
        return set()
    try:
        r = get_redis()
        pipe = r.pipeline()
        for uid in user_ids:
            pipe.exists(PRESENCE_KEY.format(user_id=uid))
        results = pipe.execute()
        return {
            str(uid) for uid, present in zip(user_ids, results, strict=True) if present
        }
    except Exception as exc:
        logger.warning("Redis get_online_user_ids failed: %s", exc)
        return set()


def publish_presence_change(company_id, user_id, online: bool) -> None:
    """Fan out a presence CHANGE (not a snapshot) to every connected user in
    the company — unlike publish_to_user, which only reaches one specific
    user's own connections, this must reach OTHER users who might be looking
    at this user's avatar. Best-effort, matching every other publish_* here.
    """
    try:
        payload = json.dumps(
            {
                "event": "presence",
                "ts": datetime.now(UTC).isoformat(),
                "data": {"user_id": str(user_id), "online": online},
            }
        )
        get_redis().publish(
            PRESENCE_EVENTS_CHANNEL.format(company_id=company_id),
            payload,
        )
    except Exception as exc:
        logger.warning("Redis publish_presence_change failed for %s: %s", user_id, exc)
