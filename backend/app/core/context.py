"""Request-scoped "who is acting" context.

The Chatter field-tracking listener (``api/v1/chatter/tracking.py``) needs to know
*which user* triggered a tracked-field change so it can author the auto-generated
``tracking`` message. It cannot take a ``user_id`` argument — it fires deep inside a
SQLAlchemy flush, far from any endpoint signature — so the acting user is carried in a
``ContextVar`` set per request.

Why this lives in async middleware and not a dependency: a sync FastAPI endpoint runs
in an anyio worker *thread*, and a ``ContextVar`` set inside a sync ``Depends`` does not
propagate back to the flush running in that same call. A var set in **async middleware**
(before ``call_next``) *is* copied into the threadpool task by anyio, so it is visible to
the endpoint and to any flush it triggers. See ``ActorContextMiddleware``.
"""

from contextvars import ContextVar
from uuid import UUID

# None when there is no authenticated actor (anonymous request, startup seeding,
# a background task, or a token we could not decode). Tracking falls back to a
# system-authored (author_id=None) message in that case.
current_actor_id: ContextVar[UUID | None] = ContextVar("current_actor_id", default=None)

# What the actor acted THROUGH, when not the ordinary UI: "ai_assistant" while
# the assistant runs a change the user approved (an in-process route call, or
# a Tier 2 tool on the approval path). Chatter stamps it on every message the
# change writes (``chatter_messages.via``), so a record's history shows which
# entries came through the assistant — still under the user's own name.
AI_ASSISTANT_VIA = "ai_assistant"
current_actor_via: ContextVar[str | None] = ContextVar(
    "current_actor_via", default=None
)
