"""``get_record_history`` — one record's Chatter thread, for summaries.

A record's history (who created it, every tracked field change with old →
new values, comments, state changes) lives in its Chatter thread. Chatter is
denied to the auto catalog as a whole (``policy.py``: the inbox and followers
are private communications), so this tool opens exactly one door: the thread
of ONE record, read through Chatter's own ``GET /chatter/{res_model}/{id}/
messages`` route in-process as the user. That route applies the record's own
RBAC and any per-record ``visible_to`` rule, so the assistant sees what the
user's Chatter panel shows on that record's page, and nothing else.

The record is found by module: Chatter's registry (``CHATTER_MODELS``) lists
which thread types belong to which app, and the record id picks the one whose
table holds it. A reference number is resolved through the auto catalog when
the call names the record type.
"""

import re
import uuid
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..record_threads import thread_types
from ..tool_context import ToolContext, ToolPermissionError
from . import auto
from .catalog import Requirement
from .entities import EntityRouteError
from .registry import tool

MAX_HISTORY = 50
_TEXT_CHARS = 400
_TAG = re.compile(r"<[^>]+>")


def _module(raw: Any) -> str:
    from ..access import known_area

    area = known_area(raw)
    if area is None:
        raise EntityRouteError(
            f"No module matches {raw!r}. Use the module name list_apps shows."
        )
    return area.module


def _history_permission(arguments: dict[str, Any], *, ctx: ToolContext):
    """Any verb that opens one of the module's threads — the route then
    applies the exact per-record rule. An unknown module, or one without
    threads, is a correctable routing error rather than a denial."""
    module = _module(arguments.get("module"))
    threads = thread_types(module)
    if not threads:
        raise EntityRouteError(
            f"{module} keeps no change history the assistant can read."
        )
    alternatives = sorted(
        {
            (app, (verb,))
            for meta in threads
            for app in (meta.app_name, *meta.also_apps)
            for verb in meta.read_actions
        }
    )
    return Requirement(groups=(tuple(alternatives),))


class RecordHistoryParams(BaseModel):
    module: str = Field(
        min_length=1, max_length=64, description="Module as list_apps names it."
    )
    record: str = Field(
        min_length=1,
        max_length=128,
        description="The record's id, or its reference number when entity is given.",
    )
    entity: str | None = Field(
        default=None,
        max_length=64,
        description="Record type (e.g. 'deviations') — needed only to look up "
        "a reference number instead of an id.",
    )
    limit: int = Field(default=30, ge=1, le=MAX_HISTORY)


def _record_id(db: Session, ctx: ToolContext, params: RecordHistoryParams) -> str:
    try:
        return str(uuid.UUID(params.record.strip()))
    except ValueError:
        pass
    if not params.entity:
        raise ValueError(
            f"{params.record!r} is not an id — pass entity as well to look up a "
            "reference number, or find the id first"
        )
    module = auto.resolve_module(ctx, params.module)
    entity = auto.resolve_entity(ctx, module, params.entity)
    return auto.resolve_record_id(db, ctx, entity, params.record)


def _thread_of(db: Session, ctx: ToolContext, module: str, record_id: str):
    for meta in thread_types(module):
        model = meta.model
        query = db.query(model.id).filter(model.id == record_id)
        if hasattr(model, "company_id"):
            query = query.filter(model.company_id == ctx.company_id)
        if query.first() is not None:
            return meta
    return None


def _text(body: str | None) -> str | None:
    if not body:
        return None
    text = " ".join(_TAG.sub(" ", body).split())
    return text[:_TEXT_CHARS] + ("…" if len(text) > _TEXT_CHARS else "")


def compact_message(message: dict[str, Any]) -> dict[str, Any]:
    author = message.get("author") or {}
    row: dict[str, Any] = {
        "when": message.get("created_at"),
        "who": author.get("full_name") or author.get("email") or "System",
        "kind": message.get("message_type"),
    }
    if text := _text(message.get("body")):
        row["text"] = text
    changes = [
        {
            "field": value.get("field_label") or value.get("field_name"),
            "from": value.get("old_value"),
            "to": value.get("new_value"),
        }
        for value in message.get("tracking_values") or []
    ]
    if changes:
        row["changes"] = changes
    if message.get("thread_label"):
        row["thread"] = message["thread_label"]
    if message.get("via"):
        row["via"] = message["via"]
    return row


def can_read_any_thread(ctx: ToolContext) -> bool:
    """Shown only to a user who can open at least one record's thread."""
    from ..tool_context import check_tool_permission

    for meta in thread_types():
        for app in (meta.app_name, *meta.also_apps):
            for verb in meta.read_actions:
                try:
                    check_tool_permission(ctx, app, [verb])
                    return True
                except ToolPermissionError:
                    continue
    return False


@tool(
    name="get_record_history",
    description=(
        "One record's change history and comments, oldest first: who created "
        "it, every tracked field change (old → new), state changes and notes. "
        "Use it to summarise a record or answer 'who changed this'. Example: "
        "get_record_history(module='qadm', record='<id>')."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=can_read_any_thread,
    dynamic_permission=_history_permission,
)
def get_record_history(db: Session, params: RecordHistoryParams, *, ctx: ToolContext):
    from ..inprocess import RouteCallError, call_route

    module = _module(params.module)
    record_id = _record_id(db, ctx, params)
    meta = _thread_of(db, ctx, module, record_id)
    if meta is None:
        raise ValueError(f"no {module} record with a history has the id {record_id}")
    try:
        body = call_route(
            db,
            ctx,
            "GET",
            f"/chatter/{meta.res_model}/{record_id}/messages",
            params={"limit": params.limit},
        )
    except RouteCallError as exc:
        if exc.status in (401, 403):
            raise ToolPermissionError(
                f"Permission denied: {exc.message}", app=meta.app_name
            ) from None
        if exc.status == 404:
            raise ValueError(f"no such {meta.label} record") from None
        raise RuntimeError(
            f"the history could not be read (HTTP {exc.status})"
        ) from None
    messages = [compact_message(m) for m in body if isinstance(m, dict)]
    result: dict[str, Any] = {
        "module": module,
        "record_type": meta.label,
        "entries": messages,
    }
    if len(messages) >= params.limit:
        result["note"] = (
            f"Only the latest {params.limit} entries are shown — say so; the "
            "record's page has the full history."
        )
    return result
