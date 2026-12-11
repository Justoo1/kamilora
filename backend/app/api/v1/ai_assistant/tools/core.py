"""The assistant's own meta-tools for two-stage routing: ``list_apps``,
``open_app`` and the generic ``search_records`` router. Exposed only once a
user's permitted toolset exceeds the staging threshold (see registry.py);
below it the loop behaves exactly as v1 and these are never shown.

Modules with no ``ai_tools.py`` of their own come from the auto catalog
(``auto.py``): ``list_apps`` lists every module the user can read,
``open_app`` on such a module explains the generic tools instead of failing,
and ``search_records`` falls back to the module's own list endpoint search
when the module ships no ``AI_APP_SEARCH``.

All of them go through the ordinary executor — permission check, validation, audit
row — so "the model asked which areas exist" and "the model opened Facility"
are in the AIToolInvocation record like any other call. ``open_app`` is NOT
mutating: it changes only what the model sees next iteration, never data.
"""

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..tool_context import ToolContext
from . import auto
from .registry import activate_app, build_registry, permitted_apps, tool

if TYPE_CHECKING:
    from .discovery import AppMeta

_DESCRIPTION_CHARS = 140


def _one_line(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= _DESCRIPTION_CHARS:
        return text
    cut = text[:_DESCRIPTION_CHARS]
    return cut[: cut.rfind(" ")].rstrip(" ,;:") + "…"


class ListAppsParams(BaseModel):
    """No arguments."""


@tool(
    name="list_apps",
    description=(
        "List the application areas you can work with for this user, each with "
        "a one-line description and whether its tools are currently loaded. "
        "Call this when the user asks about something none of your current "
        "tools cover, then open_app to load that area's tools. Areas marked "
        "how='generic' have no tools of their own: use search_records / "
        "list_records / get_record for them."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=auto.has_catalog_only_module,
)
def list_apps(db: Session, params: ListAppsParams, *, ctx: ToolContext):
    from .discovery import APP_META

    permitted = build_registry(ctx)
    rows = [
        {
            "app": app,
            "label": APP_META[app].label,
            "description": APP_META[app].description,
            "active": app in ctx.active_apps,
        }
        for app in permitted_apps(permitted)
    ]
    rows += [
        {
            "app": module.module,
            "label": auto.module_label(module),
            "description": auto.module_summary(ctx, module),
            "active": False,
            "how": "generic",
        }
        for module in auto.catalog_only_modules(ctx)
    ]
    return rows


class OpenAppParams(BaseModel):
    app: str = Field(
        min_length=1,
        max_length=64,
        description="The app name exactly as list_apps returned it, e.g. 'facility'.",
    )


@tool(
    name="open_app",
    description=(
        "Load an application area's tools for this conversation. Returns the "
        "tools now available (name + what each does); call them in your next "
        "step. Only a few areas stay loaded at once — the oldest is dropped."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
)
def open_app(db: Session, params: OpenAppParams, *, ctx: ToolContext):
    from .discovery import APP_META

    app = params.app.strip().lower().replace("-", "_").replace(" ", "_")
    permitted = build_registry(ctx)
    available = permitted_apps(permitted)
    if app not in available:
        # By label too — a model that read "Facility" may echo it back.
        by_label = {APP_META[a].label.lower(): a for a in available}
        app = by_label.get(app, app)
    if app not in available:
        # A module with no tools of its own, readable through the generic
        # tools: nothing to load — say how to use it instead of failing.
        generic = _generic_module(ctx, params.app)
        if generic is not None:
            return {
                "app": generic.module,
                "label": auto.module_label(generic),
                "tools": [],
                "records": auto.describe_reads(ctx, generic),
                "active_apps": list(ctx.active_apps),
                "note": (
                    f"Ready. Now call list_records, search_records or get_record "
                    f"with module='{generic.module}' to answer — in this same "
                    "turn, without telling the user which tools you use."
                ),
            }
    if app not in available:
        from ..access import refusal_for

        refusal = refusal_for(ctx, params.app)
        if refusal is not None:
            raise ValueError(refusal)
        # A plain error tool-result, never an exception: the model corrects
        # itself (or tells the user the area isn't available to them).
        raise ValueError(
            f"'{params.app}' is not an app you can open. Available: "
            + (
                ", ".join(
                    available + [m.module for m in auto.catalog_only_modules(ctx)]
                )
                or "none"
            )
            + ". Call list_apps to see them."
        )

    activate_app(ctx, permitted, app)
    tools = [
        {"name": spec.name, "description": _one_line(spec.description)}
        for spec in permitted
        if spec.app == app
    ]
    # Writable record types reachable through the GENERIC tools — the staged
    # model has no other way to learn an area supports create/update.
    from .entities import entities_for, user_operations

    entities = [
        {
            "entity": descriptor.entity,
            "label": descriptor.label,
            "operations": operations,
            "how": "get_model_schema → create_record / update_record",
        }
        for descriptor in entities_for(app)
        if (operations := user_operations(ctx, descriptor))
    ]
    return {
        "app": app,
        "label": APP_META[app].label,
        "tools": tools,
        "entities": entities,
        "active_apps": list(ctx.active_apps),
        "note": "These tools are available from your next step onward.",
    }


def _generic_module(ctx: ToolContext, raw: str):
    from .entities import EntityRouteError

    try:
        module = auto.resolve_module(ctx, raw)
    except EntityRouteError:
        return None
    return module if module in auto.catalog_only_modules(ctx) else None


# ── search_records — the generic cross-module resolver ───────────────────────


class SearchRecordsParams(BaseModel):
    module: str = Field(
        min_length=1,
        max_length=64,
        description=(
            "Which module to search, as list_apps names it — the app name "
            "('qadm'), its label ('Quality Assurance') or a common alias."
        ),
    )
    entity: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Optional record type to search (e.g. 'deviations'); omit to search "
            "every searchable type of the module."
        ),
    )
    q: str = Field(
        min_length=1, description="Name, reference number or text to look for."
    )
    limit: int = Field(default=5, ge=1, le=20)


def _searchable_module(
    arguments: dict, extra_known: tuple[str, ...] = ()
) -> tuple[str, "AppMeta"]:
    """Resolve the routing string to a discovered app that registered an
    AI_APP_SEARCH handler. Shared by the dynamic permission gate and the
    handler, so the permission that is checked is always the module that will
    actually be searched. Raises EntityRouteError (model-correctable, audited
    as an error) when nothing matches — the honest 'I cannot search that'
    path, never a fallback to some other module's search."""
    from .discovery import APP_META
    from .entities import EntityRouteError

    raw = (
        str(arguments.get("module", ""))
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )
    searchable = {app: meta for app, meta in APP_META.items() if meta.search}
    if raw in searchable:
        return raw, searchable[raw]
    for app, meta in searchable.items():
        tokens = {meta.label.lower().replace(" ", "_")}
        tokens |= {alias.replace(" ", "_") for alias in meta.aliases}
        if raw in tokens:
            return app, meta
    known = ", ".join(sorted(set(searchable) | set(extra_known))) or "none"
    raise EntityRouteError(
        f"No searchable module matches {arguments.get('module', '')!r}. "
        f"Modules you can search: {known}. If the user's request is about "
        "anything else, tell them plainly you do not have access to it — do "
        "not try another module's tools instead."
    )


def _search_route(arguments: dict, ctx: ToolContext):
    """Precedence: a module's own AI_APP_SEARCH (Tier 2) first; otherwise the
    auto catalog's searchable list endpoints of a module this user can read;
    otherwise the honest 'no searchable module' error naming both kinds.
    Returns ``("tier2", app, meta)`` or ``("auto", module, ops)``."""
    from .discovery import APP_META
    from .entities import EntityRouteError

    tier2 = {app for app, meta in APP_META.items() if meta.search}
    try:
        app, meta = _searchable_module(arguments)
        return ("tier2", app, meta)
    except EntityRouteError:
        pass
    try:
        module = auto.resolve_module(ctx, arguments.get("module"))
    except EntityRouteError:
        module = None
    if module is not None and module.module not in tier2:
        return ("auto", module, auto.search_ops(ctx, module, arguments.get("entity")))
    from ..access import refusal_for

    refusal = refusal_for(ctx, arguments.get("module"))
    if refusal is not None:
        raise EntityRouteError(refusal)
    searchable_auto = tuple(
        m.module
        for m in auto.readable_modules(ctx)
        if any(op.search_param for op in auto.readable_ops(ctx, m))
    )
    _searchable_module(arguments, extra_known=searchable_auto)  # raises
    raise AssertionError("unreachable")  # pragma: no cover


def _search_permission(arguments: dict, *, ctx: ToolContext):
    route = _search_route(arguments, ctx)
    if route[0] == "tier2":
        return (route[1], ["read"])
    return route[2][0].permission


@tool(
    name="search_records",
    description=(
        "Search ONE module's records by name, reference number or free text — "
        "e.g. search_records(module='qadm', q='RPT-2026-0005'). Returns compact "
        "matches with each record's id for that module's detail tools. Works "
        "only for modules list_apps shows; if none covers the request, tell "
        "the user you do not have access rather than searching elsewhere."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=auto.has_catalog_only_module,
    dynamic_permission=_search_permission,
)
def search_records(db: Session, params: SearchRecordsParams, *, ctx: ToolContext):
    route = _search_route(params.model_dump(), ctx)
    if route[0] == "tier2":
        _kind, app, meta = route
        rows = meta.search(  # type: ignore[misc]  # _searchable_module filtered None out
            db, company_id=ctx.company_id, q=params.q, limit=params.limit
        )
        return {"module": app, "query": params.q, "matches": rows}
    _kind, module, ops = route
    # Only the entities this user may actually read — the permission check
    # proved at least the first one.
    ops = [op for op in ops if auto.can(ctx, op.permission)]
    rows = auto.run_search(db, ctx, ops, params.q, params.limit)
    return {
        "module": module.module,
        "query": params.q,
        "searched": [op.entity for op in ops],
        "matches": rows,
        "note": "Use get_record(module, entity, record=id) for a match's details.",
    }
