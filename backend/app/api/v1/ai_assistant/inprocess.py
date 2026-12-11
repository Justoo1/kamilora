"""Execute an auto-catalog operation by calling the module's OWN route,
in-process, as the user the assistant is acting for.

No network hop and no second implementation of anything: the request goes
through ``internal_app`` (the same routers the web process mounts), so the
route's permission guard, ``get_current_company``, Pydantic validation,
service logic and Chatter tracking all run exactly as for a UI request. The
assistant's executor has already checked the same permission before getting
here; the route checking it again is deliberate defence in depth.

Identity: a fresh 60-second internal token per call, minted for ``ctx.user_id``
with the AIToolInvocation row's id as its ``jti``, and sent through
``core.internal_calls.internal_asgi`` — the only path on which such a token is
accepted (see that module for why it cannot be used from outside).

Starlette's ``TestClient`` is the transport because the executor is
synchronous and already runs inside the agent loop's event loop: it drives the
ASGI app on its own portal thread, so a sync tool handler can make the call
without nesting event loops. A new client per call means no cookie or header
state can leak between users or calls.
"""

import uuid
from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from api.v1.auth.service import create_internal_access_token
from core.internal_calls import internal_asgi

from .internal_app import get_internal_app
from .tool_context import ToolContext, current_invocation_id

ORIGIN_HEADER = "X-Origin"
ORIGIN_VALUE = "ai-assistant"
_BASE_URL = "http://ai-internal"
_USER_AGENT = "kamilora-ai-assistant/1"


class RouteCallError(Exception):
    """A non-2xx answer from the module's route — status kept so callers can
    tell a denial (403) or a missing record (404) from a bad filter (422)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def fill_path(template: str, id_param: str | None, record_id: str | None) -> str:
    if id_param is None:
        return template
    return template.replace("{" + id_param + "}", quote(str(record_id), safe=""))


def _error_message(body: Any) -> str:
    if isinstance(body, dict):
        for key in ("message", "detail"):
            value = body.get(key)
            if isinstance(value, str):
                return value
            if isinstance(value, list):
                return "; ".join(
                    f"{'.'.join(str(p) for p in item.get('loc', [])[1:])}: {item.get('msg')}"
                    if isinstance(item, dict)
                    else str(item)
                    for item in value
                )
        if "errors" in body:
            return str(body["errors"])
    return str(body)[:300]


def call_route(
    db: Session,
    ctx: ToolContext,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: Any = None,
) -> Any:
    from api.v1.users.models import User

    email = db.query(User.email).filter(User.id == ctx.user_id).scalar()
    if email is None:
        raise RouteCallError(401, "the user this assistant acts for no longer exists")
    jti = current_invocation_id.get() or uuid.uuid4()
    token = create_internal_access_token(user_id=ctx.user_id, email=email, jti=jti)

    client = TestClient(
        internal_asgi(get_internal_app()),  # type: ignore[arg-type]
        base_url=_BASE_URL,
        raise_server_exceptions=False,
    )
    response = client.request(
        method,
        path,
        params=params,
        json=json,
        headers={
            "Authorization": f"Bearer {token}",
            ORIGIN_HEADER: ORIGIN_VALUE,
            "User-Agent": _USER_AGENT,
            "X-Request-ID": str(jti),
        },
    )
    content_type = response.headers.get("content-type", "")
    body: Any = response.json() if "json" in content_type else response.text
    if response.status_code >= 400:
        raise RouteCallError(response.status_code, _error_message(body))
    return body
