"""In-process calls: the marker that lets ONE kind of request carry an
internal (``aud=ai-internal``) access token.

The AI assistant executes auto-catalog operations by calling a module's own
route in-process (no network hop), so every guard, company resolution,
validation rule and service side effect runs exactly as for a UI request. It
authenticates those calls with a short-lived internal token. That token must
never be accepted on a request that arrived over the network, so acceptance
needs BOTH of these, and neither can be produced from the wire:

1. ``scope[INTERNAL_SCOPE_KEY] is _SENTINEL`` — set by ``internal_asgi()``,
   the ASGI wrapper the assistant's in-process client calls through. uvicorn
   builds a request's scope from the socket (strings and bytes only); it can
   never contain this process-local object, so no header, path or query
   string can forge it.
2. ``request.app.state.accept_internal_tokens is True`` — set only on the
   assistant's own internal app (``ai_assistant/internal_app.py``). The web
   app served by uvicorn never sets it, so even a scope somehow carrying the
   sentinel would be refused there.

The token itself is a separate defence: it is signed with a key derived from
``SECRET_KEY`` (never ``SECRET_KEY`` itself), carries ``aud=ai-internal``, and
lives 60 seconds — see ``api/v1/auth/service.py``.
"""

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from starlette.requests import HTTPConnection

INTERNAL_SCOPE_KEY = "kamilora.internal_call"
_SENTINEL = object()

Scope = MutableMapping[str, Any]
ASGIApp = Callable[[Scope, Callable, Callable], Awaitable[None]]


def internal_asgi(app: ASGIApp) -> ASGIApp:
    """Wrap ``app`` so every request through the wrapper carries the marker."""

    async def marked(scope: Scope, receive: Callable, send: Callable) -> None:
        if scope.get("type") in ("http", "websocket"):
            scope = dict(scope)
            scope[INTERNAL_SCOPE_KEY] = _SENTINEL
        await app(scope, receive, send)

    return marked


def is_internal_request(conn: HTTPConnection) -> bool:
    if conn.scope.get(INTERNAL_SCOPE_KEY) is not _SENTINEL:
        return False
    app = conn.scope.get("app")
    state = getattr(app, "state", None)
    return getattr(state, "accept_internal_tokens", False) is True
