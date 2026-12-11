"""Server-Sent Events stream for the Synapse messaging app.

Delivers new messages, read receipts and inbox notifications to the connected
browser in realtime. Unlike the auth session stream this connection is long-lived
(it never returns after the first event) and emits a heartbeat to keep proxies
from closing it.

Authentication: the access token is passed as a ``?token=`` query parameter
because the browser ``EventSource`` API cannot set an Authorization header, and
the HttpOnly refresh cookie is scoped to ``/auth`` so it is not sent here. The
token is verified with the same fingerprint check used everywhere else.
"""

import asyncio
import json
import logging
from uuid import uuid4

import redis.asyncio as aioredis
from fastapi import APIRouter, Query, Request
from starlette.concurrency import run_in_threadpool

from api.v1.auth.service import verify_token
from api.v1.users.models import User
from core.cache import (
    PRESENCE_EVENTS_CHANNEL,
    SYNAPSE_EVENTS_CHANNEL,
    mark_user_offline,
    mark_user_online,
    publish_presence_change,
    refresh_user_online,
)
from core.config import config
from core.db import SessionLocal

logger = logging.getLogger(__name__)

router = APIRouter()

_HEARTBEAT_SECONDS = 15.0

try:  # sse_starlette is already a dependency (used by auth/sse.py)
    from sse_starlette.sse import EventSourceResponse
except ImportError:  # pragma: no cover
    EventSourceResponse = None


@router.get("/events/stream")
async def synapse_event_stream(
    request: Request,
    token: str = Query(
        ..., description="Access token (EventSource cannot set headers)"
    ),
):
    # verify_token raises HTTPException on an invalid/expired token.
    token_data = verify_token(token, request.headers.get("user-agent"))
    user_id = str(token_data.user_id)
    channel = SYNAPSE_EVENTS_CHANNEL.format(user_id=user_id)

    # TokenData carries no company_id — look it up once per connection (not
    # per message) so the presence fan-out channel can be scoped per company.
    #
    # Deliberately NOT a request-scoped DbSession dependency (same pitfall as
    # auth/sse.py): FastAPI tears dependencies down only after the response
    # completes, and this stream lives for the tab's lifetime, so every open
    # tab pinned an idle-in-transaction pooled connection. ~15 tabs exhausted
    # the pool (size 5 + overflow 10) and every other request timed out.
    # Use a short-lived session and release it BEFORE streaming starts.
    #
    # And never on the event loop: this route is async, and a pooled checkout
    # blocks for up to 30 s when the pool is busy. Every other request returns
    # its connection in its session teardown, which needs the loop, so a tab
    # (re)connecting during a burst froze the whole backend until the pool
    # timed out (staging, 2026-12-03, "opening several tabs hangs it").
    def company_of_user() -> str:
        db = SessionLocal()
        try:
            return str(
                db.query(User.company_id).filter(User.id == token_data.user_id).scalar()
            )
        finally:
            db.close()

    company_id = await run_in_threadpool(company_of_user)
    presence_channel = PRESENCE_EVENTS_CHANNEL.format(company_id=company_id)
    connection_id = str(uuid4())

    async def event_generator():
        redis_client = aioredis.from_url(config.REDIS_URL, decode_responses=True)
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(channel, presence_channel)
        try:
            if mark_user_online(user_id, connection_id):
                publish_presence_change(company_id, user_id, True)
            yield {"event": "hello", "data": json.dumps({"user_id": user_id})}
            loop = asyncio.get_running_loop()
            next_ping = loop.time() + _HEARTBEAT_SECONDS
            while True:
                if await request.is_disconnected():
                    return
                # A ping means the window really elapsed, not one
                # ignored frame.
                #
                # redis-py's async `get_message` defaults to `timeout=0.0`,
                # meaning NON-BLOCKING: with nothing waiting it returns None
                # at once. Wrapped in a `wait_for` that could therefore never
                # time out, the `continue` fired straight back into the call
                # and this loop spun at full speed. One connected client
                # pinned a whole core on an otherwise idle container, starving
                # everything CPU-bound in the same process: PDF rendering went
                # from 0.24s to ~10s, slow enough that the browser gave up and
                # showed "failed to fetch".
                #
                # Passing the timeout through makes the call wait. None on its
                # own still cannot drive the heartbeat, though: `subscribe()`
                # leaves its confirmation frame in the stream, and
                # `get_message` swallows it and returns None *immediately*.
                # Hanging the ping off that put an empty `data:` line on the
                # wire the moment the stream opened, ahead of any real event.
                # So the deadline decides, and None only means "nothing for
                # you yet".
                now = loop.time()
                if now >= next_ping:
                    next_ping = now + _HEARTBEAT_SECONDS
                    # Heartbeat — keeps proxies from closing the connection.
                    refresh_user_online(user_id)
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
                if mark_user_offline(user_id, connection_id):
                    publish_presence_change(company_id, user_id, False)
                await pubsub.unsubscribe(channel, presence_channel)
                await pubsub.close()
                await redis_client.close()
            except Exception as exc:
                logger.warning("Synapse SSE cleanup failed for %s: %s", user_id, exc)

    return EventSourceResponse(event_generator())
