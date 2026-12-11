"""ToolSpec registry + the executor contract every tool call passes through.

The executor is the security and audit chokepoint. For EVERY call, in order:
1. permission check (same semantics as HTTP's _check_app_access) — a denial is
   returned to the model as an error tool-result and audited as status=denied;
2. Pydantic validation of the model's arguments — errors go back to the model
   so it can correct itself (the loop allows one retry per call);
3. the handler runs with company_id/user_id injected from ToolContext — no
   tool schema ever exposes them;
4. the result is JSON-serialized with Decimals/dates/UUIDs coerced, truncated
   to a size a small-context model can digest;
5. an AIToolInvocation audit row is written — ok, denied, or error.

``mutating=True`` tools are never executed from the agent loop: the executor
renders their previewer and pauses the turn into a pending action, and runs
the handler only on the approval path with the frozen stored arguments.

Where tools come from: every ``api/v1/<module>/ai_tools.py`` (discovered
lazily by ``discovery.collect_ai_tools`` before the first registry build —
this module imports NO business module) plus the assistant's own core
meta-tools (``core.py``: ``list_apps`` / ``open_app``).

Two-stage exposure (v2 §A2): local models degrade past ~6–8 exposed tool
definitions, and platform-wide coverage means 60+. When a user's permitted
toolset fits ``STAGING_THRESHOLD`` it is exposed whole — exactly v1. Past
that, each completion sees only the CORE set (list_apps, open_app, the two
pinned always-on domain tools) plus every tool of the conversation's ACTIVE
apps; ``open_app`` (or the keyword warm-start) activates an app, the oldest
is evicted past ``MAX_ACTIVE_APPS`` or when the exposed count would exceed
``MAX_EXPOSED_TOOLS``. Permission filtering applies per tool at every stage.
"""

import inspect
import json
import re
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from core.context import AI_ASSISTANT_VIA, current_actor_id, current_actor_via
from core.loggers import logger

from ..access import denial_message
from ..llm.schema_compat import flatten_schema
from ..llm.types import ToolDefinition
from ..models import AIToolInvocation
from ..tool_context import (
    ToolContext,
    ToolPermissionError,
    check_requirement,
    check_tool_permission,
    current_expected_fingerprint,
    current_invocation_id,
)

MAX_RESULT_CHARS = 6000  # keep tool results digestible for a 16k-ctx model

# ── Two-stage routing knobs ──────────────────────────────────────────────────
# Hard ceiling on definitions per completion once staging engages — apps are
# evicted (oldest first) until the exposed set fits. 20, not 12: the core set
# grew from 2 (list_apps/open_app) to 5 (the generic mutation trio), 6
# (search_records), 8 (the auto-catalog list_records/get_record), 9
# (get_record_history) and then 10 (search_documents), and the ceiling grew
# by exactly those 8 so one full 8-tool app still fits beside core + pinned
# (10 + 2 + 8 = 20).
MAX_EXPOSED_TOOLS = 20
# A user whose EFFECTIVE exposure (permitted domain tools + the always-exposed
# core tools visible to them) fits this many definitions sees it all at once —
# no list_apps/open_app, no staging prompt. Decoupled from the ceiling: this
# stays the old v1 ceiling plus get_record_history and search_documents, so
# today's fullest write-capable user (accounting 6 + facility 4 + the generic
# trio + those two = 15) still gets the unstaged path.
STAGING_THRESHOLD = 15
# At most this many apps active per conversation; oldest evicted on overflow.
MAX_ACTIVE_APPS = 3
# An app's ai_tools.py may register at most this many tools, so one app can
# always be loaded alongside the core + pinned set (enforced by the CI
# conformance guard, not at runtime).
MAX_TOOLS_PER_APP = 8
# Always-on domain tools (today's most used) — exposed even when their app is
# not active, so the two commonest asks never need the open_app hop.
PINNED_TOOL_NAMES: tuple[str, ...] = ("search_accounting", "check_room_availability")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    params: type[BaseModel]
    required_permission: tuple[str, list[str]]
    handler: Callable[..., Any]  # (db, params, *, ctx) -> Any
    mutating: bool = False
    # Mutating tools only: (db, params, *, ctx) -> str — a human-readable
    # preview rendered from VALIDATED params by deterministic code, never model
    # prose, so what the user approves is exactly what will run. May raise
    # ValueError for a would-fail action (bad state, missing conditional
    # fields) — fed back to the model instead of creating a doomed approval.
    previewer: Callable[..., str] | None = None
    # The assistant's own meta-tools (list_apps/open_app, the generic mutation
    # trio). Never part of a user's "permitted toolset" count.
    is_core: bool = False
    # Core tools only: shown even on the UNSTAGED (v1) path — the generic
    # mutation trio must reach users whose toolset never triggers staging.
    # A predicate makes it per-user (the auto-catalog read tools ride along
    # unstaged only for users holding a module reachable no other way).
    always_exposed: bool | Callable[[ToolContext], bool] = False
    # Core tools only: per-user exposure predicate (e.g. the generic trio is
    # visible only to users who can write at least one registered entity).
    # None = visible to everyone who passes the permission check.
    visible: Callable[[ToolContext], bool] | None = None
    # Generic router tools only: resolves the REAL permission from the call's
    # routing arguments (module/entity/operation strings). Checked by the
    # executor AFTER the static required_permission gate and BEFORE payload
    # validation. May raise EntityRouteError for an unknown route. Returns an
    # (app, verbs) pair or a catalog Requirement (any-of alternatives); a
    # resolver that declares a ``ctx`` keyword receives the ToolContext (to
    # resolve only among modules this user can read).
    dynamic_permission: Callable[..., Any] | None = None

    @property
    def app(self) -> str:
        """The app a tool belongs to IS the app whose permission gates it —
        one source of truth for grouping, list_apps and the warm-start."""
        return self.required_permission[0]

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            parameters=flatten_schema(self.params.model_json_schema()),
        )


@dataclass(frozen=True)
class Preview:
    """A previewer may return this instead of a plain string when the action
    must be checked against the record's state at approval time: the
    fingerprint is frozen on the AIPendingAction and handed back to the
    handler (``current_expected_fingerprint``) when the user approves."""

    text: str
    target_fingerprint: str | None = None


_TOOLS: dict[str, ToolSpec] = {}


def tool(
    *,
    name: str,
    description: str,
    required_permission: tuple[str, list[str]],
    mutating: bool = False,
    previewer: Callable[..., str] | None = None,
    is_core: bool = False,
    always_exposed: bool | Callable[[ToolContext], bool] = False,
    visible: Callable[[ToolContext], bool] | None = None,
    dynamic_permission: Callable[..., Any] | None = None,
):
    """Register a handler. The handler's `params` annotation (a BaseModel
    subclass) is both the validator and the wire-schema source."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        params_model = func.__annotations__.get("params")
        if params_model is None or not issubclass(params_model, BaseModel):
            raise TypeError(f"tool {name!r} needs a BaseModel 'params' annotation")
        if mutating and previewer is None:
            raise TypeError(f"mutating tool {name!r} needs a previewer")
        if (always_exposed or visible is not None) and not is_core:
            raise TypeError(f"tool {name!r}: exposure flags are core-only")
        _TOOLS[name] = ToolSpec(
            name=name,
            description=description,
            params=params_model,
            required_permission=required_permission,
            handler=func,
            mutating=mutating,
            previewer=previewer,
            is_core=is_core,
            always_exposed=always_exposed,
            visible=visible,
            dynamic_permission=dynamic_permission,
        )
        return func

    return decorator


def _ensure_discovered() -> None:
    # Function-level import: discovery depends on this module's _TOOLS.
    from .discovery import ensure_discovered

    ensure_discovered()


def build_registry(ctx: ToolContext) -> list[ToolSpec]:
    """The DOMAIN tools THIS user may call — their full permitted toolset,
    core meta-tools excluded. Filtering here (not just at execution) keeps the
    exposed tool count small — which is also what keeps small local models
    reliable — and means the model never sees a tool it could only be denied
    on. Mutating tools are included when permitted; proposing one pauses the
    turn into a pending action rather than executing."""
    _ensure_discovered()
    visible = []
    for spec in _TOOLS.values():
        if spec.is_core:
            continue
        try:
            check_tool_permission(ctx, *spec.required_permission)
        except ToolPermissionError:
            continue
        visible.append(spec)
    return visible


def get_tool(name: str) -> ToolSpec | None:
    _ensure_discovered()
    return _TOOLS.get(name)


# ── Two-stage routing ────────────────────────────────────────────────────────


def core_specs() -> list[ToolSpec]:
    return [spec for spec in _TOOLS.values() if spec.is_core]


def _visible_core(ctx: ToolContext) -> list[ToolSpec]:
    return [spec for spec in core_specs() if spec.visible is None or spec.visible(ctx)]


def _always_exposed(spec: ToolSpec, ctx: ToolContext) -> bool:
    flag = spec.always_exposed
    return flag(ctx) if callable(flag) else bool(flag)


def is_staged(ctx: ToolContext, permitted: list[ToolSpec]) -> bool:
    """Backward-compat default: when the EFFECTIVE exposure (permitted domain
    tools plus whichever always-exposed core tools this user gets) fits the
    threshold, everything is shown whole — today's accounting+facility users
    see v1 behaviour, now with the generic mutation trio alongside."""
    always_on = sum(1 for spec in _visible_core(ctx) if _always_exposed(spec, ctx))
    return len(permitted) + always_on > STAGING_THRESHOLD


def permitted_apps(permitted: list[ToolSpec]) -> list[str]:
    """Apps (with discovered metadata) the user holds at least one tool for,
    in discovery order."""
    from .discovery import APP_META

    apps_with_tools = {spec.app for spec in permitted}
    return [app for app in APP_META if app in apps_with_tools]


def exposed_registry(ctx: ToolContext, permitted: list[ToolSpec]) -> list[ToolSpec]:
    """What THIS completion sees: below the threshold, the whole permitted set
    plus the always-exposed core tools visible to this user (the generic
    mutation trio — a write-capable v1 user must still have a write path);
    otherwise visible core + pinned + every permitted tool of the active apps.
    Order is stable (core, pinned, then active apps in activation order) so a
    small model's tool list doesn't shuffle between iterations."""
    if not is_staged(ctx, permitted):
        unstaged = list(permitted)
        unstaged += [
            spec
            for spec in _visible_core(ctx)
            if _always_exposed(spec, ctx)
            and spec.name not in {s.name for s in unstaged}
        ]
        return unstaged
    exposed: dict[str, ToolSpec] = {spec.name: spec for spec in _visible_core(ctx)}
    for spec in permitted:
        if spec.name in PINNED_TOOL_NAMES:
            exposed.setdefault(spec.name, spec)
    for app in ctx.active_apps:
        for spec in permitted:
            if spec.app == app:
                exposed.setdefault(spec.name, spec)
    return list(exposed.values())


def activate_app(ctx: ToolContext, permitted: list[ToolSpec], app: str) -> None:
    """Add ``app`` to the conversation's active set (most recent last; a
    re-activation moves it to the end), then evict the OLDEST apps until both
    the app cap and the exposed-definition ceiling hold. The newest app is
    never evicted — if it alone overflows the ceiling, it is exposed anyway
    (the conformance guard caps per-app tool counts so this cannot happen
    for discovered tools)."""
    active = ctx.active_apps  # the loop owns this list; mutate in place
    if app in active:
        active.remove(app)
    active.append(app)
    while len(active) > 1 and (
        len(active) > MAX_ACTIVE_APPS
        or len(exposed_registry(ctx, permitted)) > MAX_EXPOSED_TOOLS
    ):
        active.pop(0)


def warm_start_apps(
    ctx: ToolContext, permitted: list[ToolSpec], user_text: str
) -> list[str]:
    """Keyword warm-start: lower-case match the user's message against each
    permitted app's name, label and aliases and activate the hits, so "is
    room 104 free?" never needs the list_apps → open_app hop. Returns the
    apps it activated (for logging/tests)."""
    from .discovery import APP_META

    haystack = " ".join(user_text.lower().split())
    hits: list[str] = []
    for app in permitted_apps(permitted):
        meta = APP_META[app]
        needles: Iterable[str] = (
            app.replace("_", " "),
            meta.label.lower(),
            *meta.aliases,
        )
        if any(
            re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack)
            for needle in needles
        ):
            hits.append(app)
    for app in hits:
        activate_app(ctx, permitted, app)
    return hits


def _json_default(value: Any) -> str:
    if isinstance(value, Decimal | UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


def serialize_result(result: Any) -> str:
    text = json.dumps(result, default=_json_default, ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + '… (truncated — ask for a narrower range)"'
    return text


@dataclass(frozen=True)
class ToolOutcome:
    content: str  # what goes back to the model (JSON, error text, or preview)
    is_error: bool
    status: str  # ok | denied | error | pending — ok/denied/error mirror audit
    # status == "pending" only: the validated arguments to freeze on the
    # AIPendingAction (json-mode dump — what approval will actually run).
    pending_arguments: dict[str, Any] | None = None
    # status == "pending" only: the target record's fingerprint, when the
    # previewer froze one (auto-catalog updates).
    target_fingerprint: str | None = None


def execute_tool(
    db: Session,
    ctx: ToolContext,
    *,
    name: str,
    arguments: dict[str, Any],
    allow_mutating: bool = False,
    expected_fingerprint: str | None = None,
) -> ToolOutcome:
    """Run (or propose) one tool call.

    ``allow_mutating=False`` — the agent-loop path: a mutating tool is never
    executed here; after the same permission and argument checks as any call,
    its previewer renders the approval text and the outcome comes back as
    ``pending`` for the loop to pause on.

    ``allow_mutating=True`` — the approval path (resolve_pending_action task),
    running the FROZEN stored arguments after the user clicked Approve and the
    permission was re-checked at execution time. ``expected_fingerprint`` is
    the record fingerprint frozen with them, if any.
    """
    started = time.monotonic()
    # The audit row's id, fixed up front: the in-process client stamps it on
    # any route call this tool makes (internal token jti / X-Request-ID).
    invocation_id = uuid.uuid4()
    _ensure_discovered()  # the approval path may run in a fresh worker process
    spec = _TOOLS.get(name)
    if spec is None:
        return ToolOutcome(
            content=f"Unknown tool '{name}'. Use only the tools you were given.",
            is_error=True,
            status="error",
        )

    def audit(status: str, summary: str) -> None:
        try:
            db.add(
                AIToolInvocation(
                    id=invocation_id,
                    company_id=ctx.company_id,
                    conversation_id=ctx.conversation_id,
                    user_id=ctx.user_id,
                    tool_name=name,
                    arguments=arguments,
                    status=status,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    result_summary=summary[:500],
                )
            )
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("ai_assistant: audit write failed for tool %s", name)

    try:
        check_tool_permission(ctx, *spec.required_permission)
    except ToolPermissionError as exc:
        audit("denied", str(exc))
        return ToolOutcome(content=denial_message(exc), is_error=True, status="denied")

    if spec.dynamic_permission is not None:
        # Generic router tools: the static gate above only proved "may talk to
        # the assistant"; the REAL permission depends on which module/entity
        # the call routes to. Resolved from the routing strings alone — the
        # payload is not parsed until the permission holds — and re-resolved
        # on the approval path, so a grant revoked between propose and approve
        # still bites.
        from .entities import EntityRouteError

        try:
            if "ctx" in inspect.signature(spec.dynamic_permission).parameters:
                resolved = spec.dynamic_permission(arguments, ctx=ctx)
            else:
                resolved = spec.dynamic_permission(arguments)
        except EntityRouteError as exc:
            audit("error", str(exc))
            return ToolOutcome(content=str(exc), is_error=True, status="error")
        try:
            if isinstance(resolved, tuple):
                check_tool_permission(ctx, resolved[0], resolved[1])
            else:  # a catalog Requirement
                check_requirement(ctx, resolved)
        except ToolPermissionError as exc:
            audit("denied", str(exc))
            return ToolOutcome(
                content=denial_message(exc), is_error=True, status="denied"
            )

    try:
        params = spec.params.model_validate(arguments)
    except ValidationError as exc:
        issues = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        audit("error", f"invalid arguments: {issues}")
        return ToolOutcome(
            content=f"Invalid arguments — {issues}. Reply with a corrected tool call.",
            is_error=True,
            status="error",
        )

    if spec.mutating and not allow_mutating:
        # Propose, don't execute. The previewer may itself reject an action
        # that cannot succeed (wrong state, missing conditional field) so the
        # user is never asked to approve something doomed. No audit row here —
        # the AIPendingAction IS the record of the proposal; execution (or
        # denial) is what lands in AIToolInvocation.
        token = current_invocation_id.set(invocation_id)
        try:
            preview = spec.previewer(db, params, ctx=ctx)  # type: ignore[misc]
        except ValueError as exc:
            return ToolOutcome(
                content=f"This action would fail: {exc}. Adjust and try again.",
                is_error=True,
                status="error",
            )
        except Exception as exc:
            db.rollback()
            logger.exception("ai_assistant: previewer for %s failed", name)
            return ToolOutcome(
                content=f"Could not prepare this action: {exc}",
                is_error=True,
                status="error",
            )
        finally:
            current_invocation_id.reset(token)
        fingerprint = None
        if isinstance(preview, Preview):
            preview, fingerprint = preview.text, preview.target_fingerprint
        return ToolOutcome(
            content=preview,
            is_error=False,
            status="pending",
            pending_arguments=params.model_dump(mode="json", exclude_none=True),
            target_fingerprint=fingerprint,
        )

    token = current_invocation_id.set(invocation_id)
    fp_token = current_expected_fingerprint.set(expected_fingerprint)
    # An approved change runs here, in the worker, outside any request: name
    # the user it acts for and mark it as the assistant's, so Chatter tracking
    # authors its entries "<user>, via AI Assistant" rather than "System".
    # (In-process route calls get the same from ActorContextMiddleware.)
    actor_token = current_actor_id.set(ctx.user_id) if allow_mutating else None
    via_token = current_actor_via.set(AI_ASSISTANT_VIA) if allow_mutating else None
    try:
        result = spec.handler(db, params, ctx=ctx)
        content = serialize_result(result)
        audit("ok", content)
        return ToolOutcome(content=content, is_error=False, status="ok")
    except ValueError as exc:
        # A call the model can correct (an unknown filter, a record that
        # doesn't match): say so and invite one more try, rather than
        # inviting it to give up.
        db.rollback()
        audit("error", str(exc))
        return ToolOutcome(
            content=(
                f"That call didn't work: {exc}. Correct it and try again; if "
                "it can't be done, tell the user plainly in one sentence."
            ),
            is_error=True,
            status="error",
        )
    except Exception as exc:
        db.rollback()
        logger.exception("ai_assistant: tool %s failed", name)
        audit("error", str(exc))
        return ToolOutcome(
            content=f"The tool failed: {exc}. Tell the user what you could not do.",
            is_error=True,
            status="error",
        )
    finally:
        if via_token is not None:
            current_actor_via.reset(via_token)
        if actor_token is not None:
            current_actor_id.reset(actor_token)
        current_expected_fingerprint.reset(fp_token)
        current_invocation_id.reset(token)
