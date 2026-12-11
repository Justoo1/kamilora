"""Who the agent is acting AS, and the permission re-check for every tool call.

``_check_app_access`` (api/v1/auth/dependencies.py:49) is the platform's one
RBAC implementation, but it takes a FastAPI ``Request`` (for admin-bypass audit
logging) so it cannot run inside a Celery worker. ``check_tool_permission``
below mirrors its semantics EXACTLY — admin bypass, then the union of the
user's per-app group permissions must cover every requested verb — against the
same Redis group cache, so a revocation propagates to the agent as fast as to
HTTP. If you change one, change both; a follow-up refactor to a shared
request-free core is welcome but must not happen casually in a feature branch.

The context is built ONCE per agent run. Tools never receive user_id or
company_id from the model — they take them from here.

``active_apps`` is the one piece of per-conversation state that rides along:
the apps whose tools are currently exposed under two-stage routing (see
tools/registry.py). The dataclass is frozen but the LIST is mutable on
purpose — the agent loop seeds it from the conversation row, ``open_app``
appends to it, and the loop persists it at turn end.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.orm import Session

from core.cache import get_user_groups_cache, set_user_groups_cache

if TYPE_CHECKING:
    from .tools.catalog import Requirement

# The AIToolInvocation id of the tool call currently executing. Set by the
# executor around a handler/previewer; the in-process client uses it as the
# internal token's jti, so a route call can always be traced to its audit row.
current_invocation_id: ContextVar[UUID | None] = ContextVar(
    "ai_current_invocation_id", default=None
)
# Approval path only: the fingerprint of the target record frozen on the
# AIPendingAction when the update was proposed. An auto-catalog update refuses
# to run if the record no longer matches it (or if it is missing).
current_expected_fingerprint: ContextVar[str | None] = ContextVar(
    "ai_current_expected_fingerprint", default=None
)


class ToolPermissionError(Exception):
    """Raised by the permission check; the executor turns it into an error
    tool-result for the model and a status=denied audit row — never a crash.
    ``app`` / ``missing`` say which grant was lacking (no app at all, or some
    verbs on it), so the reply to the user can name it in plain words."""

    def __init__(
        self, message: str, *, app: str | None = None, missing: tuple[str, ...] = ()
    ):
        super().__init__(message)
        self.app = app
        self.missing = missing


@dataclass(frozen=True)
class ToolContext:
    user_id: UUID
    company_id: UUID
    is_admin: bool
    conversation_id: UUID
    groups: list[dict]  # [{"app_name": ..., "permissions": "read,create"}]
    # Two-stage routing state — see module docstring. Default empty so every
    # existing ToolContext(...) call site is unchanged.
    active_apps: list[str] = field(default_factory=list)


def build_tool_context(db: Session, *, user_id, conversation_id) -> ToolContext:
    from api.v1.users.models import User

    # HTTP's require_permission only checks the user row exists (the token
    # already proved liveness at login); a worker acts LATER on the user's
    # behalf, so it additionally refuses deactivated/locked accounts.
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or not user.active or user.is_locked:
        raise ToolPermissionError("User account is no longer active")
    if user.company_id is None:
        raise ToolPermissionError("User is not assigned to a company")

    groups = get_user_groups_cache(user.id)
    if groups is None:
        groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
        set_user_groups_cache(user.id, groups)

    return ToolContext(
        user_id=user.id,
        company_id=user.company_id,
        is_admin=bool(user.is_admin),
        conversation_id=conversation_id,
        groups=groups,
    )


def check_tool_permission(
    ctx: ToolContext, app_name: str, access_rights: list[str]
) -> None:
    """Same decision _check_app_access makes, minus Request-bound logging."""
    if ctx.is_admin:
        return
    app_groups = [g for g in ctx.groups if g["app_name"] == app_name]
    if not app_groups:
        raise ToolPermissionError(
            f"Permission denied: you do not have access to the '{app_name}' app",
            app=app_name,
        )
    granted: set[str] = set()
    for group in app_groups:
        granted.update((group["permissions"] or "").split(","))
    missing = [r for r in access_rights if r not in granted]
    if missing:
        raise ToolPermissionError(
            f"Permission denied: you need '{', '.join(missing)}' on '{app_name}'",
            app=app_name,
            missing=tuple(missing),
        )


def check_requirement(ctx: ToolContext, requirement: "Requirement") -> None:
    """A catalog ``Requirement``: every group must pass, and a group passes
    when ANY of its (app, verbs) alternatives passes — the same rule as
    ``require_any_permission`` (no partial credit across alternatives). The
    error names the first alternative of the first failing group, as HTTP's
    403 does."""
    for group in requirement.groups:
        first_error: ToolPermissionError | None = None
        for app, verbs in group:
            try:
                check_tool_permission(ctx, app, list(verbs))
                break
            except ToolPermissionError as exc:
                first_error = first_error or exc
        else:
            raise first_error or ToolPermissionError("Permission denied")
