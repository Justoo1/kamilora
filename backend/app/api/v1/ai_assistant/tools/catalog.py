"""Tier 0 — the auto catalog: every mounted module's canonical REST surface,
read off the FastAPI routes, as the assistant's default contract.

Precedence, highest first:

- Tier 2: a module's own ``ai_tools.py`` tools, ``ai_entity`` descriptors and
  ``AI_APP_SEARCH``. Reviewed code; always wins where it exists.
- Tier 1: optional hints — a module-level ``AI_HINTS`` dict in the module's
  ``__init__.py``, or per route ``openapi_extra={"x-ai": {...}}``. Hints can
  only narrow what the policy allows (see ``policy.py``).
- Tier 0: this file. Only canonical shapes are classified; everything else is
  recorded as ignored WITH A REASON so the dry-run report shows exactly what a
  module needs Tier 2 tools for:

      GET   /<module>/<things>          → list   (query params = filters)
      GET   /<module>/<things>/{id}     → get
      POST  /<module>/<things>          → create (request body = fields)
      PATCH /<module>/<things>/{id}     → update (PUT accepted if no PATCH)

  ``/<module>/`` and ``/<module>/{id}`` are the module's root entity.

Nothing here reads SQLAlchemy models or touches the database: execution goes
through the route itself (in-process), so permission guards, company scoping,
validation, service logic and chatter run exactly as for a UI request.

Fail-closed rules: a route without a machine-readable permission guard
(authenticated-only, admin-only, a custom guard, an app chosen at call time) is
ignored, never exposed under a guessed permission. DELETE is never exposed.
"""

import importlib
import inspect
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, get_args, get_origin

from fastapi import FastAPI, params
from fastapi.datastructures import DefaultPlaceholder
from fastapi.dependencies.utils import get_flat_dependant
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from core.loggers import logger

from .policy import (
    Access,
    DataClass,
    effective_access,
    module_access,
    module_data_class,
)

KINDS = ("list", "get", "create", "update")
WRITE_KINDS = frozenset({"create", "update"})
SEARCH_PARAMS = ("q", "search")
PAGINATION_PARAMS = frozenset({"page", "size", "limit", "offset", "skip"})

# Literal path segments that name an action or a utility view rather than a
# record collection. Matched per token ("bulk-delete" → {"bulk", "delete"}).
_UTILITY_TOKENS = frozenset(
    {
        "bulk", "import", "export", "search", "dashboard", "report", "reports",
        "stats", "statistics", "summary", "options", "lookup", "lookups", "me",
        "settings", "catalog", "next", "scan", "stream", "events", "pdf", "csv",
        "xlsx", "preview", "validate", "upload",
        "download", "count", "inbox", "presence", "chart", "queue", "overview",
    }
)  # fmt: skip

ROUTE_HINT_KEYS = frozenset(
    {
        "exclude",
        "reference_field",
        "reference_prefix",
        "aliases",
        "data_class",
        "description",
    }
)
MODULE_HINT_KEYS = frozenset(
    {
        "label",
        "description",
        "aliases",
        "reference_prefix",
        "data_class",
        "read_only",
        "exclude",
        "entities",  # {entity: {<route hint keys>}}
    }
)


class CatalogHintError(ValueError):
    """A malformed Tier 1 hint. Raised at build time so CI (the snapshot
    test) fails on it rather than the hint silently doing nothing."""


# ── Data shapes ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Requirement:
    """All groups must pass; a group passes when ANY of its (app, verbs)
    alternatives passes — ``require_permission`` is a one-alternative group,
    ``require_any_permission`` a multi-alternative one."""

    groups: tuple[tuple[tuple[str, tuple[str, ...]], ...], ...]

    @property
    def apps(self) -> frozenset[str]:
        return frozenset(app for group in self.groups for app, _ in group)

    def describe(self) -> str:
        def alt(app: str, verbs: tuple[str, ...]) -> str:
            return f"{app}:{'+'.join(verbs) if verbs else '(any)'}"

        return " & ".join(
            " | ".join(alt(app, verbs) for app, verbs in group) for group in self.groups
        )


@dataclass(frozen=True)
class QueryParam:
    name: str  # the wire name (alias), what the executor sends
    type: str
    required: bool
    description: str = ""
    enum: tuple[str, ...] = ()


@dataclass(frozen=True)
class AutoOperation:
    module: str
    entity: str
    kind: str  # list | get | create | update
    method: str
    path: str
    id_param: str | None
    permission: Requirement
    summary: str
    filters: tuple[QueryParam, ...] = ()
    search_param: str | None = None
    paginated: bool = False
    # Which of page/size/limit/offset/skip the route accepts — how the
    # executor asks for at most N rows.
    paging: tuple[str, ...] = ()
    body_model: type[BaseModel] | None = None
    response_model: Any = None

    @property
    def body_fields(self) -> tuple[str, ...]:
        return tuple(self.body_model.model_fields) if self.body_model else ()

    @property
    def required_fields(self) -> tuple[str, ...]:
        if not self.body_model:
            return ()
        return tuple(
            name
            for name, info in self.body_model.model_fields.items()
            if info.is_required()
        )


@dataclass(frozen=True)
class IgnoredRoute:
    method: str
    path: str
    reason: str


@dataclass(frozen=True)
class WithheldOperation:
    """Classified as canonical, but not exposed — policy or a hint said no."""

    operation: AutoOperation
    reason: str


@dataclass
class AutoEntity:
    module: str
    entity: str
    label: str
    data_class: DataClass = DataClass.GENERAL
    description: str = ""
    reference_field: str | None = None
    reference_prefixes: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    operations: dict[str, AutoOperation] = field(default_factory=dict)


@dataclass
class ModuleCatalog:
    module: str
    label: str
    description: str = ""
    aliases: tuple[str, ...] = ()
    reference_prefixes: tuple[str, ...] = ()
    policy_access: Access = Access.READ_WRITE
    access: Access = Access.READ  # effective: policy ∧ hints ∧ data class ∧ rollout
    data_class: DataClass = DataClass.GENERAL
    entities: dict[str, AutoEntity] = field(default_factory=dict)
    withheld: list[WithheldOperation] = field(default_factory=list)
    ignored: list[IgnoredRoute] = field(default_factory=list)

    def operations(self) -> list[AutoOperation]:
        return [
            op
            for entity in self.entities.values()
            for kind in KINDS
            if (op := entity.operations.get(kind)) is not None
        ]

    @property
    def read_requirements(self) -> list[Requirement]:
        return [op.permission for op in self.operations() if op.kind in ("list", "get")]


@dataclass
class Catalog:
    modules: dict[str, ModuleCatalog]

    def visible_modules(self) -> list[ModuleCatalog]:
        return [m for m in self.modules.values() if m.access is not Access.DENY]


# ── Route classification ─────────────────────────────────────────────────────

_PARAM = re.compile(r"^\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def _entity_key(segment: str) -> str:
    return segment.replace("-", "_")


def _utility_tokens(segment: str) -> set[str]:
    return set(re.split(r"[-_]", segment)) & _UTILITY_TOKENS


def classify_path(
    module: str, method: str, rest: str
) -> tuple[str, str, str | None] | str:
    """``rest`` is the path after ``/<module>``. Returns
    ``(kind, entity, id_param)`` or a human-readable reason it is ignored."""
    if method == "DELETE":
        return "DELETE is never exposed"
    segs = [s for s in rest.split("/") if s]
    params_ = [_PARAM.match(s) for s in segs]
    shape = "".join("P" if p else "L" for p in params_)

    if shape == "":
        collection, entity, id_param = True, module, None
    elif shape == "P":
        collection, entity, id_param = False, module, params_[0].group(1)  # type: ignore[union-attr]
    elif shape == "L":
        collection, entity, id_param = True, _entity_key(segs[0]), None
    elif shape == "LP":
        collection, entity, id_param = False, _entity_key(segs[0]), params_[1].group(1)  # type: ignore[union-attr]
    elif shape.endswith("PL"):
        return f"action or sub-resource on a record (…/{{id}}/{segs[-1]})"
    elif shape == "LL":
        return f"non-canonical literal sub-path (/{segs[0]}/{segs[1]})"
    elif "PLP" in shape:
        return "nested resource"
    else:
        return "non-canonical path shape"

    if entity != module and _utility_tokens(segs[0]):
        return f"utility/action endpoint ('{segs[0]}')"

    kind = {
        ("GET", True): "list",
        ("POST", True): "create",
        ("GET", False): "get",
        ("PATCH", False): "update",
        ("PUT", False): "update",
    }.get((method, collection))
    if kind is None:
        if collection:
            return f"{method} on a collection (bulk operation)"
        return f"{method} on a record (action)"
    return kind, entity, id_param


_GUARD_MODULE = "api.v1.auth.dependencies"


def _requirement(route: APIRoute) -> Requirement | str:
    """The route's permission guard, read off its dependency tree — or why it
    cannot be used. Guards are recognised by module + qualname rather than
    imported: the tools package imports no other api.v1 module (one-way
    dependency, enforced by test_tool_discovery)."""
    groups: list[tuple[tuple[str, tuple[str, ...]], ...]] = []
    refusal: str | None = None

    def walk(dependant) -> None:
        nonlocal refusal
        for dep in dependant.dependencies:
            call = dep.call
            qualname = getattr(call, "__qualname__", "") or ""
            is_platform_guard = getattr(call, "__module__", "") == _GUARD_MODULE
            if is_platform_guard and qualname.startswith("require_permission.<locals>"):
                nl = inspect.getclosurevars(call).nonlocals
                verbs = tuple(nl.get("access_rights") or ())
                groups.append(((nl["app_name"], verbs),))
            elif is_platform_guard and qualname.startswith(
                "require_any_permission.<locals>"
            ):
                nl = inspect.getclosurevars(call).nonlocals
                groups.append(tuple((app, tuple(v)) for app, v in nl["specs"]))
            elif is_platform_guard and qualname == "require_admin":
                refusal = refusal or "admin-only route"
            elif is_platform_guard and qualname.startswith(
                "require_permission_for_path_app"
            ):
                refusal = refusal or "permission app chosen at call time from the path"
            elif re.search(r"permission|admin", qualname, re.I):
                refusal = (
                    refusal
                    or f"custom permission guard '{qualname}' is not machine-readable"
                )
            walk(dep)

    walk(route.dependant)
    if refusal:
        return refusal
    if not groups:
        return "no permission guard (authenticated-only)"
    return Requirement(tuple(groups))


def _tenant_refusal(route: APIRoute) -> str | None:
    """Fail closed on tenant scoping: the route must resolve the caller's
    company through ``get_current_company`` and must not accept a company id
    from the caller. A route that does neither may be correctly scoped some
    other way, but nothing here can prove it — so it needs Tier 2 tools or a
    fix in the route, never auto exposure."""
    from core.dependencies import get_current_company

    flat = get_flat_dependant(route.dependant, skip_repeats=True)
    caller_params = flat.query_params + flat.path_params
    if any((p.alias or p.name) == "company_id" for p in caller_params):
        return "takes company_id from the caller"
    seen = False

    def walk(dependant) -> None:
        nonlocal seen
        for dep in dependant.dependencies:
            if dep.call is get_current_company:
                seen = True
                return
            walk(dep)

    walk(route.dependant)
    return (
        None if seen else "no company scoping (does not depend on get_current_company)"
    )


def _type_name(annotation: Any) -> tuple[str, tuple[str, ...]]:
    args = [a for a in get_args(annotation) if a is not type(None)]
    if (
        get_origin(annotation) is not None
        and len(args) == 1
        and get_origin(annotation) is not list
    ):
        annotation = args[0]
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return "enum", tuple(str(m.value) for m in annotation)
    if get_origin(annotation) is list:
        inner, _ = (
            _type_name(get_args(annotation)[0]) if get_args(annotation) else ("any", ())
        )
        return f"list[{inner}]", ()
    name = getattr(annotation, "__name__", None) or str(annotation)
    return {
        "str": "string",
        "int": "integer",
        "bool": "boolean",
        "float": "number",
    }.get(name, name.lower()), ()


def _query_params(route: APIRoute) -> list[QueryParam]:
    flat = get_flat_dependant(route.dependant, skip_repeats=True)
    out = []
    for qp in flat.query_params:
        name = qp.alias or qp.name
        type_, enum = _type_name(qp.field_info.annotation)
        out.append(
            QueryParam(
                name=name,
                type=type_,
                required=qp.field_info.is_required(),
                description=" ".join((qp.field_info.description or "").split()),
                enum=enum,
            )
        )
    return out


def _is_json(route: APIRoute) -> bool:
    rc = route.response_class
    if isinstance(rc, DefaultPlaceholder):
        rc = rc.value
    return isinstance(rc, type) and issubclass(rc, JSONResponse)


def _response_shape(route: APIRoute) -> str:
    """page | list | object | none | other"""
    from fastapi_pagination.bases import AbstractPage

    rm = route.response_model
    if rm is None:
        return "none"
    if get_origin(rm) in (list, tuple):
        return "list"
    if isinstance(rm, type):
        if issubclass(rm, AbstractPage):
            return "page"
        if issubclass(rm, BaseModel):
            fields = rm.model_fields
            if "items" in fields and ("total" in fields or "count" in fields):
                return "page"
            return "object"
    return "other"


def _body_model(route: APIRoute) -> type[BaseModel] | str:
    flat = get_flat_dependant(route.dependant, skip_repeats=True)
    if not flat.body_params:
        return "no request body"
    if len(flat.body_params) != 1:
        return "multi-part request body"
    param = flat.body_params[0]
    if isinstance(param.field_info, params.Form | params.File):
        return "form/file upload body"
    annotation = param.field_info.annotation
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return "request body is not an object schema"


def _summary(route: APIRoute) -> str:
    text = route.summary or route.description or inspect.getdoc(route.endpoint) or ""
    first = " ".join(text.strip().split("\n\n")[0].split())
    return first[:200]


# ── Hints ────────────────────────────────────────────────────────────────────


def _as_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(v) for v in value)


def _data_class(value: Any, where: str) -> DataClass:
    if value is None:
        return DataClass.GENERAL
    try:
        return DataClass[str(value).upper()]
    except KeyError:
        raise CatalogHintError(
            f"{where}: data_class must be general|personal|gxp, got {value!r}"
        ) from None


def _check_keys(hints: Mapping, allowed: frozenset[str], where: str) -> None:
    unknown = set(hints) - allowed
    if unknown:
        raise CatalogHintError(
            f"{where}: unknown AI hint key(s) {sorted(unknown)}; allowed: {sorted(allowed)}"
        )


def module_hints(module: str) -> Mapping[str, Any]:
    try:
        pkg = importlib.import_module(f"api.v1.{module}")
    except ModuleNotFoundError:
        return {}
    hints = getattr(pkg, "AI_HINTS", None) or {}
    if not isinstance(hints, Mapping):
        raise CatalogHintError(f"api.v1.{module}.AI_HINTS must be a dict")
    _check_keys(hints, MODULE_HINT_KEYS, f"api.v1.{module}.AI_HINTS")
    for entity, ehints in (hints.get("entities") or {}).items():
        _check_keys(
            ehints, ROUTE_HINT_KEYS, f"api.v1.{module}.AI_HINTS.entities.{entity}"
        )
    return hints


def route_hints(route: APIRoute) -> Mapping[str, Any]:
    hints = (route.openapi_extra or {}).get("x-ai") or {}
    _check_keys(hints, ROUTE_HINT_KEYS, f"x-ai on {sorted(route.methods)} {route.path}")
    return hints


# ── Builder ──────────────────────────────────────────────────────────────────


# Words a generated label spells in capitals ("hr" → "HR", "pt_costing" →
# "PT Costing").
_ACRONYMS = frozenset({"ai", "crm", "hr", "pt", "qa", "sop"})


def display_label(module: str) -> str:
    return " ".join(
        w.upper() if w in _ACRONYMS else w.capitalize() for w in module.split("_")
    )


def build_catalog(app: FastAPI) -> Catalog:
    modules: dict[str, ModuleCatalog] = {}
    # (module, entity, kind) → method already chosen, so PATCH beats PUT and
    # the first canonical route wins over a later duplicate.
    chosen: dict[tuple[str, str, str], str] = {}

    def module_entry(module: str) -> ModuleCatalog:
        if module in modules:
            return modules[module]
        hints = module_hints(module)
        data_class = max(
            module_data_class(module), _data_class(hints.get("data_class"), module)
        )
        access = effective_access(
            module,
            hint_read_only=bool(hints.get("read_only")),
            data_class=data_class,
        )
        if hints.get("exclude"):
            access = Access.DENY
        entry = ModuleCatalog(
            module=module,
            label=str(hints.get("label") or display_label(module)),
            description=" ".join(str(hints.get("description") or "").split()),
            aliases=tuple(a.lower() for a in _as_tuple(hints.get("aliases"))),
            reference_prefixes=_as_tuple(hints.get("reference_prefix")),
            policy_access=module_access(module),
            access=access,
            data_class=data_class,
        )
        modules[module] = entry
        return entry

    routes = sorted(
        (r for r in app.routes if isinstance(r, APIRoute)),
        key=lambda r: (r.path, sorted(r.methods)),
    )
    for route in routes:
        match = re.match(r"^/([a-z0-9_]+)(/.*)?$", route.path)
        if not match:
            continue
        module, rest = match.group(1), match.group(2) or ""
        entry = module_entry(module)
        rhints = route_hints(route)

        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):

            def ignore(
                reason: str,
                _m: str = method,
                _p: str = route.path,
                _into: list[IgnoredRoute] = entry.ignored,
            ) -> None:
                _into.append(IgnoredRoute(_m, _p, reason))

            if not route.include_in_schema:
                ignore("hidden from the API schema")
                continue
            classified = classify_path(module, method, rest)
            if isinstance(classified, str):
                ignore(classified)
                continue
            kind, entity, id_param = classified

            if not _is_json(route):
                ignore("non-JSON response")
                continue
            shape = _response_shape(route)
            if kind == "list" and shape not in ("page", "list"):
                ignore(f"GET on a collection that does not return a list ({shape})")
                continue
            if kind in ("get", "create", "update") and shape != "object":
                ignore(f"{kind} route without an object response model ({shape})")
                continue
            body: type[BaseModel] | None = None
            if kind in WRITE_KINDS:
                body_or_reason = _body_model(route)
                if isinstance(body_or_reason, str):
                    ignore(body_or_reason)
                    continue
                body = body_or_reason
            requirement = _requirement(route)
            if isinstance(requirement, str):
                ignore(requirement)
                continue
            tenant = _tenant_refusal(route)
            if tenant:
                ignore(tenant)
                continue

            key = (module, entity, kind)
            previous = chosen.get(key)
            if previous is not None:
                ignore(f"duplicate {kind} for '{entity}' (using {previous})")
                continue

            filters = _query_params(route) if kind == "list" else []
            search = next((p.name for p in filters if p.name in SEARCH_PARAMS), None)
            paging = tuple(p.name for p in filters if p.name in PAGINATION_PARAMS)
            filters = [
                p
                for p in filters
                if p.name not in PAGINATION_PARAMS and p.name != search
            ]
            op = AutoOperation(
                module=module,
                entity=entity,
                kind=kind,
                method=method,
                path=route.path,
                id_param=id_param,
                permission=requirement,
                summary=_summary(route),
                filters=tuple(filters),
                search_param=search,
                paginated=shape == "page",
                paging=paging,
                body_model=body,
                response_model=route.response_model,
            )

            mhints = module_hints(module)
            ehints = dict((mhints.get("entities") or {}).get(entity) or {})
            ehints.update(rhints)
            ent = entry.entities.get(entity)
            if ent is None:
                ent = AutoEntity(
                    module=module,
                    entity=entity,
                    label=display_label(entity),
                    data_class=entry.data_class,
                )
            ent.data_class = max(
                ent.data_class, _data_class(ehints.get("data_class"), route.path)
            )
            ent.description = ent.description or " ".join(
                str(ehints.get("description") or "").split()
            )
            ent.reference_field = ent.reference_field or ehints.get("reference_field")
            ent.reference_prefixes = tuple(
                dict.fromkeys(
                    ent.reference_prefixes + _as_tuple(ehints.get("reference_prefix"))
                )
            )
            ent.aliases = tuple(
                dict.fromkeys(
                    ent.aliases
                    + tuple(a.lower() for a in _as_tuple(ehints.get("aliases")))
                )
            )

            reason = _withhold_reason(entry, ent, kind, ehints)
            chosen[key] = method
            if reason:
                entry.withheld.append(WithheldOperation(op, reason))
                continue
            ent.operations[kind] = op
            entry.entities[entity] = ent

    for entry in modules.values():
        for ent in entry.entities.values():
            update = ent.operations.get("update")
            if update is None:
                continue
            reason = None
            if "get" not in ent.operations:
                # The approval card shows old → new and freezes a fingerprint
                # of the current record; neither is possible without a get.
                reason = "update needs a get route to preview the diff"
            elif update.method == "PUT" and update.required_fields:
                # A PUT whose body has required fields replaces the record;
                # sending only the changed fields would fail or blank the rest.
                reason = "PUT with required body fields is a full replacement"
            if reason:
                del ent.operations["update"]
                entry.withheld.append(WithheldOperation(update, reason))
        entry.entities = {k: v for k, v in entry.entities.items() if v.operations}
    logger.info(
        "ai_assistant: auto catalog built — %d modules, %d exposed operations",
        len(modules),
        sum(len(m.operations()) for m in modules.values()),
    )
    return Catalog(modules=dict(sorted(modules.items())))


def _withhold_reason(
    entry: ModuleCatalog, ent: AutoEntity, kind: str, hints: Mapping[str, Any]
) -> str | None:
    if entry.access is Access.DENY:
        return (
            "module denied by policy"
            if entry.policy_access is Access.DENY
            else "module excluded by hint"
        )
    if hints.get("exclude"):
        return "excluded by hint"
    if kind in WRITE_KINDS:
        if entry.policy_access < Access.READ_WRITE:
            return "module is read-only by policy"
        if entry.data_class is DataClass.GXP or ent.data_class is DataClass.GXP:
            return "GxP data is read-only"
        if (
            ent.data_class is DataClass.PERSONAL
            or entry.data_class is DataClass.PERSONAL
        ):
            return "personal data is read-only on the auto tier"
        if entry.access < Access.READ_WRITE:
            return "auto writes not yet enabled for this module"
    return None


# ── Lifecycle ────────────────────────────────────────────────────────────────

_catalog: Catalog | None = None


def get_catalog() -> Catalog:
    """Built once per worker process, lazily — same lifecycle as
    ``discovery.ensure_discovered()``."""
    global _catalog
    if _catalog is None:
        from ..internal_app import get_internal_app

        _catalog = build_catalog(get_internal_app())
    return _catalog


def snapshot(catalog: Catalog) -> dict[str, Any]:
    """Deterministic, reviewable view of what the auto tier EXPOSES. Checked
    in as a test fixture so any PR that changes it shows up as a diff."""
    out: dict[str, Any] = {
        "denied_modules": sorted(
            m.module for m in catalog.modules.values() if m.access is Access.DENY
        ),
        "modules": {},
    }
    for module in catalog.visible_modules():
        ops = []
        for op in module.operations():
            line: dict[str, Any] = {
                "op": f"{op.kind} {op.entity}",
                "route": f"{op.method} {op.path}",
                "permission": op.permission.describe(),
            }
            if op.kind == "list":
                line["search"] = op.search_param
                line["filters"] = [p.name for p in op.filters]
            if op.body_model is not None:
                line["fields"] = list(op.body_fields)
                line["required"] = list(op.required_fields)
            ops.append(line)
        if not ops:
            continue
        out["modules"][module.module] = {
            "access": module.access.name.lower(),
            "data_class": module.data_class.name.lower(),
            "operations": ops,
        }
    return out
