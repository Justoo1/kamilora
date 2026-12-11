"""Server-Sent Events stream for the AI Assistant.

Relays the per-user Redis channel (``user:{user_id}:ai``) to the browser:
turn lifecycle events, batched token deltas, tool events, pending-action
cards. Published by the Celery worker via ``core.cache.publish_ai_event``.

Authentication: the access token is passed as a ``?token=`` query parameter
because the browser ``EventSource`` API cannot set an Authorization header,
and the HttpOnly refresh cookie is scoped to ``/auth``. Verified with the same
fingerprint check used everywhere else (synapse/sse.py precedent).

Unlike the Synapse stream this one needs no DB session at all — the channel is
purely per-user — which also sidesteps the idle-in-transaction pitfall
documented in auth/sse.py (a request-scoped DbSession on an SSE route pins a
pooled connection for the tab's lifetime).
"""

import asyncio
import json
import logging

import redis.asyncio as aioredis
from fastapi import APIRouter, Query, Request

from api.v1.auth.service import verify_token
from core.cache import AI_EVENTS_CHANNEL
from core.config import config

logger = logging.getLogger(__name__)

router = APIRouter()

_HEARTBEAT_SECONDS = 15.0

try:  # sse_starlette is already a dependency (used by auth/sse.py)
    from sse_starlette.sse import EventSourceResponse
except ImportError:  # pragma: no cover
    EventSourceResponse = None


@router.get("/events/stream")
async def ai_event_stream(
    request: Request,
    token: str = Query(
        ..., description="Access token (EventSource cannot set headers)"
    ),
):
    # verify_token raises HTTPException on an invalid/expired token.
    token_data = verify_token(token, request.headers.get("user-agent"))
    user_id = str(token_data.user_id)
    channel = AI_EVENTS_CHANNEL.format(user_id=user_id)

    async def event_generator():
        redis_client = aioredis.from_url(config.REDIS_URL, decode_responses=True)
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(channel)
        try:
            yield {"event": "hello", "data": json.dumps({"user_id": user_id})}
            loop = asyncio.get_running_loop()
            next_ping = loop.time() + _HEARTBEAT_SECONDS
            while True:
                if await request.is_disconnected():
                    return
                # Deadline-driven heartbeat with get_message's timeout passed
                # through — see the long comment in synapse/sse.py for why a
                # non-blocking get_message here once pinned a whole core.
                now = loop.time()
                if now >= next_ping:
                    next_ping = now + _HEARTBEAT_SECONDS
                    yield {"event": "ping", "data": ""}
                    continue
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=next_ping - now,
                )
                if message is None or message.get("type") != "message":
                    continue
                raw = message.get("data") or "{}"
                try:
                    parsed = json.loads(raw)
                    event_name = parsed.get("event", "message")
                except (ValueError, TypeError):
                    event_name = "message"
                yield {"event": event_name, "data": raw}
        finally:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
                await redis_client.close()
            except Exception as exc:
                logger.warning("AI SSE cleanup failed for %s: %s", user_id, exc)

    return EventSourceResponse(event_generator())
