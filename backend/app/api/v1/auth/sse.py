"""Server-Sent Events endpoint that delivers session-lifecycle notifications
to the connected browser. Currently emits only `session_revoked` so that a
kicked tab can display the "Session Disconnected" modal without polling.

Authentication: the existing HttpOnly `kamilora_refresh_token` cookie is sent
automatically because the cookie's Path (see controllers._COOKIE_PATH, which
is API_ROOT_PATH-aware) covers this endpoint's public URL.
EventSource cannot set custom headers in the browser, so cookie auth is the
only sensible option here.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, HTTPException, Request
from sse_starlette.sse import EventSourceResponse
from starlette.concurrency import run_in_threadpool

from core.config import config
from core.db import SessionLocal

from . import models

logger = logging.getLogger(__name__)

router = APIRouter()

_HEARTBEAT_SECONDS = 15.0

# Kept in sync with controllers._COOKIE_NAME. Duplicated here to avoid the
# circular import that would result from importing controllers (which itself
# imports this module to mount its router).
_COOKIE_NAME = "kamilora_refresh_token"


@router.get("/events/stream")
async def session_event_stream(request: Request):
    refresh_token = request.cookies.get(_COOKIE_NAME)
    if not refresh_token:
        raise HTTPException(status_code=401, detail="No refresh token")

    # Deliberately NOT a request-scoped DbSession dependency: FastAPI tears
    # dependencies down only after the response completes, and this response
    # is an SSE stream that lives for the tab's lifetime — the session (and
    # its idle-in-transaction connection) would be pinned the whole time, and
    # a handful of open tabs exhausts the pool and hangs the backend. Use a
    # short-lived session and release it BEFORE streaming starts — in a
    # thread, never on the event loop (see synapse/sse.py: a blocked pool
    # checkout here froze every request until the pool timed out).
    def user_of_token() -> str | None:
        db = SessionLocal()
        try:
            token_row = (
                db.query(models.RefreshToken)
                .filter(
                    models.RefreshToken.token == refresh_token,
                    models.RefreshToken.revoked.is_(False),
                    models.RefreshToken.expires_at > datetime.now(UTC),
                )
                .first()
            )
            return str(token_row.user_id) if token_row is not None else None
        finally:
            db.close()

    user_id = await run_in_threadpool(user_of_token)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Session revoked")
    channel = f"user:{user_id}:events"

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
                    yield {"event": "ping", "data": ""}
                    continue
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=next_ping - now,
                )
                if message is None or message.get("type") != "message":
                    continue
                data = message.get("data") or "{}"
                yield {"event": "session_revoked", "data": data}
                # The session is gone — there is nothing more to stream.
                return
        finally:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
                await redis_client.close()
            except Exception as exc:
                logger.warning("SSE cleanup failed for user %s: %s", user_id, exc)

    return EventSourceResponse(event_generator())
