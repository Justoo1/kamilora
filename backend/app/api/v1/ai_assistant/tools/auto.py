"""Generic READS over the auto catalog (Tier 0): ``list_records`` and
``get_record``, plus the resolution helpers ``list_apps``, ``open_app``,
``search_records`` and ``get_model_schema`` share.

Every call executes the module's OWN route in-process (``..inprocess``) as the
acting user, so tenancy, validation and field-level redaction (e.g. HR's
``seepersonaldata``) are exactly the UI's. The executor has already checked
the operation's permission (``dynamic_permission``) before a handler runs.

Visibility: these tools — and the unstaged ``list_apps`` / ``search_records``
— appear only for a user holding at least one module reachable through NO
specific (Tier 2) tool of theirs. A user whose access is fully covered by
modules that ship ``ai_tools.py`` sees exactly what they saw before the auto
tier existed.

Module resolution only ever considers modules the user can read. A module
the assistant serves but this user holds no grant for gets the fixed "you
don't have access to <label>" answer (``..access``); a name that matches no
module at all gets the correctable "not available" answer naming what IS
available.
"""

import re
import uuid
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..tool_context import ToolContext, ToolPermissionError, check_requirement
from .catalog import AutoEntity, AutoOperation, ModuleCatalog, Requirement, get_catalog
from .entities import EntityRouteError
from .policy import MAX_AUTO_LIMIT
from .registry import tool

MAX_SEARCH_ENTITIES = 6
_GENERIC_HOW = "search_records / list_records / get_record"


# ── Permission + visibility helpers ──────────────────────────────────────────


def can(ctx: ToolContext, requirement: Requirement) -> bool:
    try:
        check_requirement(ctx, requirement)
    except ToolPermissionError:
        return False
    return True


def readable_ops(ctx: ToolContext, module: ModuleCatalog) -> list[AutoOperation]:
    return [
        op
        for op in module.operations()
        if op.kind in ("list", "get") and can(ctx, op.permission)
    ]


def readable_modules(ctx: ToolContext) -> list[ModuleCatalog]:
    return [m for m in get_catalog().visible_modules() if readable_ops(ctx, m)]


def tier2_apps(ctx: ToolContext) -> set[str]:
    from .registry import build_registry, permitted_apps

    return set(permitted_apps(build_registry(ctx)))


def catalog_only_modules(ctx: ToolContext) -> list[ModuleCatalog]:
    """Readable catalog modules the user has no specific tools for."""
    covered = tier2_apps(ctx)
    return [m for m in readable_modules(ctx) if m.module not in covered]


def has_catalog_only_module(ctx: ToolContext) -> bool:
    return bool(catalog_only_modules(ctx))


def module_label(module: ModuleCatalog) -> str:
    from .discovery import APP_META

    meta = APP_META.get(module.module)
    return meta.label if meta else module.label


def module_summary(ctx: ToolContext, module: ModuleCatalog) -> str:
    if module.description:
        return module.description
    entities = sorted({op.entity.replace("_", " ") for op in readable_ops(ctx, module)})
    shown = ", ".join(entities[:6]) + (", …" if len(entities) > 6 else "")
    return f"Look up records: {shown} (read-only through the generic tools)."


# ── Resolution ───────────────────────────────────────────────────────────────


def normalize(raw: Any) -> str:
    return re.sub(r"[\s\-]+", "_", str(raw or "").strip().lower())


def _module_tokens(module: ModuleCatalog) -> set[str]:
    from .discovery import APP_META

    tokens = {module.module, normalize(module.label), *map(normalize, module.aliases)}
    meta = APP_META.get(module.module)
    if meta:
        tokens |= {normalize(meta.label), *map(normalize, meta.aliases)}
    return tokens


def unavailable(
    raw: Any, modules: list[ModuleCatalog], what: str = "module"
) -> EntityRouteError:
    names = ", ".join(sorted(m.module for m in modules)) or "none"
    return EntityRouteError(
        f"No {what} you can read matches {raw!r}. Modules available to you: "
        f"{names}. If the user's request is about anything else, tell them "
        "plainly you do not have access to it — do not try another module's "
        "tools instead."
    )


def resolve_module(ctx: ToolContext, raw: Any) -> ModuleCatalog:
    from ..access import refusal_for

    token = normalize(raw)
    modules = readable_modules(ctx)
    for module in modules:
        if token in _module_tokens(module):
            return module
    refusal = refusal_for(ctx, raw)
    if refusal is not None:
        raise EntityRouteError(refusal)
    raise unavailable(raw, modules)


def _entity_variants(token: str) -> set[str]:
    out = {token}
    if token.endswith("ies"):
        out.add(token[:-3] + "y")
    if token.endswith("es"):
        out.add(token[:-2])
    if token.endswith("s"):
        out.add(token[:-1])
    if token.endswith("y"):
        out.add(token[:-1] + "ies")
    out |= {token + "s", token + "es"}
    return out


def resolve_entity(ctx: ToolContext, module: ModuleCatalog, raw: Any) -> AutoEntity:
    """Matches ANY entity of a module the user can read — an entity they lack
    the grant for resolves, and the executor's permission check then denies
    it (audited as denied, with the app and verb they would need)."""
    entities = module.entities
    readable = sorted({op.entity for op in readable_ops(ctx, module)})
    token = normalize(raw)
    if token in entities:
        return entities[token]
    variants = _entity_variants(token)
    for key, entity in entities.items():
        if variants & ({key} | set(map(normalize, entity.aliases))):
            return entity
    raise EntityRouteError(
        f"{module.module} has no record type {raw!r}. Record types you can read: "
        + (", ".join(readable) or "none")
        + f". Call get_model_schema(module='{module.module}') for their filters."
    )


def resolve_op(entity: AutoEntity, kind: str) -> AutoOperation:
    op = entity.operations.get(kind)
    if op is None:
        supported = ", ".join(k for k in ("list", "get") if k in entity.operations)
        raise EntityRouteError(
            f"{entity.module}.{entity.entity} has no generic '{kind}' operation "
            f"(supported: {supported or 'none'})."
        )
    return op


def resolve(ctx: ToolContext, arguments: dict[str, Any], kind: str) -> AutoOperation:
    module = resolve_module(ctx, arguments.get("module"))
    return resolve_op(resolve_entity(ctx, module, arguments.get("entity")), kind)


# ── Describe (folded into get_model_schema) ──────────────────────────────────


def describe_reads(ctx: ToolContext, module: ModuleCatalog) -> list[dict[str, Any]]:
    by_entity: dict[str, list[AutoOperation]] = {}
    for op in readable_ops(ctx, module):
        by_entity.setdefault(op.entity, []).append(op)
    rows = []
    for name, ops in sorted(by_entity.items()):
        entity = module.entities[name]
        row: dict[str, Any] = {
            "entity": name,
            "operations": [op.kind for op in ops],
        }
        listing = next((op for op in ops if op.kind == "list"), None)
        if listing is not None:
            row["searchable"] = listing.search_param is not None
            row["filters"] = [
                {
                    "name": p.name,
                    "type": p.type,
                    **({"values": list(p.enum)} if p.enum else {}),
                }
                for p in listing.filters
            ]
        if entity.reference_prefixes:
            row["reference_prefixes"] = list(entity.reference_prefixes)
        if entity.description:
            row["description"] = entity.description
        rows.append(row)
    return rows


# ── Execution helpers ────────────────────────────────────────────────────────

_KEY_FIELD = re.compile(
    r"(^id$|number$|_no$|^reference|^ref$|^code$|^name$|_name$|^title$|^label$)"
)
_STATE_FIELD = re.compile(r"(^state$|^status$|_state$|_status$|^active$|^is_active$)")
# Dates and date-times a row is about: start_at/end_at of an event, a due
# date, a check-in — without them a model can't say when, or order by it.
_DATE_FIELD = re.compile(
    r"(^date$|_date$|^date_|_on$|_due$|^(start|end|starts|ends)$|"
    r"^(start|end|due|scheduled|occurred|check_?in|check_?out)_at$|^created_at$)"
)
_MAX_ROW_FIELDS = 10


def _scalar(value: Any) -> Any:
    if isinstance(value, dict):
        for key in (
            "display_name",
            "name",
            "full_name",
            "title",
            "number",
            "code",
            "id",
        ):
            if value.get(key) not in (None, ""):
                return value[key]
        return None
    if isinstance(value, list):
        return f"{len(value)} item(s)"
    return value


def compact_row(row: Any, reference_field: str | None = None) -> Any:
    """Project a list row to the fields a model needs to answer and follow
    up: id, reference/name, state, key dates — nothing else."""
    if not isinstance(row, dict):
        return row
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key == "company_id" or value in (None, "", []):
            continue
        if (
            key == reference_field
            or _KEY_FIELD.search(key)
            or _STATE_FIELD.search(key)
            or _DATE_FIELD.search(key)
        ):
            out[key] = _scalar(value)
        if len(out) >= _MAX_ROW_FIELDS:
            break
    return out


def _strip_empty(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_empty(v)
            for k, v in value.items()
            if v not in (None, "", [], {}) and k != "company_id"
        }
    if isinstance(value, list):
        return [_strip_empty(v) for v in value]
    return value


def _query_value(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list | tuple):
        return [_query_value(v) for v in value]
    return value


def build_query(
    op: AutoOperation, filters: dict[str, Any], limit: int
) -> dict[str, Any]:
    allowed = {p.name: p for p in op.filters}
    unknown = sorted(set(filters) - set(allowed))
    if unknown:
        raise ValueError(
            f"unknown filter(s) {unknown} for {op.module}.{op.entity}; allowed: "
            + (", ".join(sorted(allowed)) or "none")
            + ". To order by date, pass newest=true instead of a sort filter."
        )
    missing = [p.name for p in op.filters if p.required and filters.get(p.name) is None]
    if missing:
        about = f" ({entity_note})" if (entity_note := _entity_description(op)) else ""
        raise ValueError(f"{op.module}.{op.entity} needs {', '.join(missing)}{about}")
    query: dict[str, Any] = {}
    for name, value in filters.items():
        if value is None:
            continue
        param = allowed[name]
        if param.enum and str(value) not in param.enum:
            raise ValueError(f"filter {name!r} must be one of {list(param.enum)}")
        query[name] = _query_value(value)
    if "size" in op.paging:
        query["size"] = limit
        if "page" in op.paging:
            query["page"] = 1
    elif "limit" in op.paging:
        query["limit"] = limit
    return query


def _entity_description(op: AutoOperation) -> str:
    module = get_catalog().modules.get(op.module)
    entity = module.entities.get(op.entity) if module else None
    return entity.description if entity else ""


def run_list(
    db: Session,
    ctx: ToolContext,
    op: AutoOperation,
    query: dict[str, Any],
    limit: int | None,
) -> tuple[list[Any], int | None]:
    """The route's rows, at most ``limit`` (None = everything it returned)."""
    from ..inprocess import call_route

    body = _call(lambda: call_route(db, ctx, "GET", op.path, params=query), op)
    if isinstance(body, dict) and "items" in body:
        rows = list(body.get("items") or [])
        total = body.get("total")
        if not isinstance(total, int):
            total = body.get("count") if isinstance(body.get("count"), int) else None
    elif isinstance(body, list):
        rows, total = body, len(body)
    else:
        raise ValueError(f"{op.module}.{op.entity} returned an unexpected shape")
    return (rows if limit is None else rows[:limit]), total


def _call(fn, op: AutoOperation) -> Any:
    from ..inprocess import RouteCallError

    try:
        return fn()
    except RouteCallError as exc:
        where = f"{op.module}.{op.entity}"
        if exc.status in (401, 403):
            raise ToolPermissionError(
                f"Permission denied by {where}: {exc.message}"
            ) from None
        if exc.status == 404:
            raise ValueError(f"no such {where} record ({exc.message})") from None
        if exc.status in (400, 409, 422):
            raise ValueError(f"{where} rejected the request: {exc.message}") from None
        raise RuntimeError(f"{where} failed (HTTP {exc.status})") from None


def listing_result(
    op: AutoOperation, rows: list[Any], total: int | None, entity: AutoEntity
) -> dict[str, Any]:
    compact = [compact_row(r, entity.reference_field) for r in rows]
    omitted = max(total - len(compact), 0) if total is not None else None
    result: dict[str, Any] = {
        "module": op.module,
        "entity": op.entity,
        **({"about": entity.description} if entity.description else {}),
        "total_matching": total,
        "returned": len(compact),
        "rows_omitted": omitted,
        "rows": compact,
    }
    if omitted:
        result["note"] = (
            f"{omitted} more row(s) not shown — say so, narrow with filters, or "
            "point the user to the module's page."
        )
    return result


# ── list_records ─────────────────────────────────────────────────────────────


class ListRecordsParams(BaseModel):
    module: str = Field(
        min_length=1, max_length=64, description="Module as list_apps names it."
    )
    entity: str = Field(
        min_length=1,
        max_length=64,
        description="Record type, e.g. 'deviations' — get_model_schema(module) lists them.",
    )
    filters: dict[str, Any] = Field(
        default_factory=dict,
        description="Filter values by name, exactly as get_model_schema(module) lists them.",
    )
    upcoming: bool = Field(
        default=False,
        description="True for 'upcoming / coming up / next' questions: only "
        "what starts from now on, soonest first. Fills in a date range the "
        "list needs (now to 30 days ahead) if you give none.",
    )
    newest: bool = Field(
        default=False,
        description="True for 'what's new / recent / latest' questions: the "
        "most recently created records first.",
    )
    limit: int = Field(default=10, ge=1, le=MAX_AUTO_LIMIT)


def _list_permission(arguments: dict[str, Any], *, ctx: ToolContext) -> Requirement:
    return resolve(ctx, arguments, "list").permission


@tool(
    name="list_records",
    description=(
        "List one record type of a module with optional filters, e.g. "
        "list_records(module='deviation_tracker', entity='deviations', "
        "filters={'state': 'open'}). Returns compact rows (id, reference, "
        "state, dates) plus total_matching / rows_omitted. For 'upcoming / "
        "coming up' pass upcoming=true (no date filters needed); for 'what's "
        "new' pass newest=true. Unsure of filters? get_model_schema(module)."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=has_catalog_only_module,
    dynamic_permission=_list_permission,
)
def list_records(db: Session, params: ListRecordsParams, *, ctx: ToolContext):
    module = resolve_module(ctx, params.module)
    entity = resolve_entity(ctx, module, params.entity)
    op = resolve_op(entity, "list")
    filters = dict(params.filters)
    if params.newest and "sort" not in filters:
        newest = newest_sort(op)
        if newest is not None:
            filters["sort"] = newest
    if params.upcoming:
        filters = {**upcoming_range(op), **filters}
        # Read the whole first page the route allows, keep what starts from
        # now on, soonest first, then cut to the limit.
        query = build_query(op, filters, MAX_AUTO_LIMIT)
        rows, _total = run_list(db, ctx, op, query, None)
        rows = starting_from_now(rows)
        result = listing_result(op, rows[: params.limit], len(rows), entity)
        result["note"] = (
            result.get("note", "") + " Only what starts from now on, soonest first."
        ).strip()
        return _local(db, ctx, result)
    query = build_query(op, filters, params.limit)
    rows, total = run_list(db, ctx, op, query, params.limit)
    result = listing_result(op, rows, total, entity)
    if params.newest and "sort" not in params.filters and newest_sort(op) is None:
        result["note"] = (
            result.get("note", "") + " This list can't be ordered by date; say so."
        ).strip()
    return _local(db, ctx, result)


_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$"
)


def _local(db: Session, ctx: ToolContext, result: Any) -> Any:
    from core.validators import company_zone

    return localize_times(result, company_zone(db, ctx.company_id))


def localize_times(value: Any, zone) -> Any:
    """Every ISO date-time in a result, in the company's time zone and as
    people read it ("2026-12-02 08:00") — never a bare UTC "…Z" the model
    would repeat. Dates without a time are left alone."""
    from datetime import UTC, datetime

    if isinstance(value, dict):
        return {k: localize_times(v, zone) for k, v in value.items()}
    if isinstance(value, list):
        return [localize_times(v, zone) for v in value]
    if isinstance(value, str) and _DATETIME.match(value):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(zone).strftime("%Y-%m-%d %H:%M")
    return value


_RANGE_START = ("start", "date_from", "start_date", "from_date")
_RANGE_END = ("end", "date_to", "end_date", "to_date")
_ROW_START = ("start_at", "start", "start_date", "checkin_date", "scheduled_at", "date")
UPCOMING_DAYS = 30


def upcoming_range(op: AutoOperation) -> dict[str, str]:
    """Now .. 30 days ahead, in the route's own range filters (a date or a
    date-time, as each filter is typed). Empty when it has none."""
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    later = now + timedelta(days=UPCOMING_DAYS)
    names = {p.name: p for p in op.filters}
    out: dict[str, str] = {}
    for keys, when in ((_RANGE_START, now), (_RANGE_END, later)):
        name = next((k for k in keys if k in names), None)
        if name is not None:
            out[name] = (
                when.date().isoformat()
                if names[name].type == "date"
                else when.isoformat()
            )
    return out


def _start_of(row: Any):
    """(when it starts, whether that is a whole day) — or None."""
    from datetime import UTC, date, datetime

    if not isinstance(row, dict):
        return None
    whole_day = bool(row.get("all_day"))
    for key in _ROW_START:
        value = row.get(key)
        if not isinstance(value, str) or len(value) < 10:
            continue
        try:
            if len(value) == 10:
                start = datetime.combine(
                    date.fromisoformat(value), datetime.min.time(), UTC
                )
                return start, True
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)), whole_day
        except ValueError:
            continue
    return None


def starting_from_now(rows: list[Any]) -> list[Any]:
    """Rows still to come, soonest first: a timed item from this moment on,
    a whole-day or date-only one from today. Rows without a start date are
    dropped — "upcoming" can't be said of them."""
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    kept = []
    for row in rows:
        found = _start_of(row)
        if found is None:
            continue
        start, whole_day = found
        if start >= (today if whole_day else now):
            kept.append((start, row))
    return [row for _start, row in sorted(kept, key=lambda pair: pair[0])]


def newest_sort(op: AutoOperation) -> str | None:
    """The list route's own way of saying "newest first": an enum value like
    ``created_at_desc``, or the ``-created_at`` convention of routes that
    sort with core/sorting.apply_sort (an unknown key falls back to their
    default order). None when the route has no sort at all."""
    sort = next((p for p in op.filters if p.name == "sort"), None)
    if sort is None:
        return None
    if sort.enum:
        for value in sort.enum:
            v = value.lower()
            if "created" in v and ("desc" in v or v.startswith("-")):
                return value
        return None
    return "-created_at"


# ── get_record ───────────────────────────────────────────────────────────────


class GetRecordParams(BaseModel):
    module: str = Field(
        min_length=1, max_length=64, description="Module as list_apps names it."
    )
    entity: str = Field(
        min_length=1, max_length=64, description="Record type, e.g. 'deviations'."
    )
    record: str = Field(
        min_length=1,
        max_length=128,
        description="The record's id, or the reference number / name the user quoted.",
    )
    check: bool = Field(
        default=False,
        description="True to also run the pre-sign checks (empty required or "
        "narrative fields, end before start, future 'happened' dates, past due "
        "while open) — use it when asked to check or review a record.",
    )


def _get_permission(arguments: dict[str, Any], *, ctx: ToolContext) -> Requirement:
    return resolve(ctx, arguments, "get").permission


def _tier2_reference(db: Session, ctx: ToolContext, entity: AutoEntity, text: str):
    """A module's own ai_entity descriptor reference lookup wins (Tier 2)."""
    from .entities import _ENTITIES

    for (module, name), descriptor in _ENTITIES.items():
        if (
            module == entity.module
            and name in _entity_variants(entity.entity)
            and descriptor.resolve_reference is not None
        ):
            return descriptor.resolve_reference(db, text, ctx)
    return None


def resolve_record_id(
    db: Session, ctx: ToolContext, entity: AutoEntity, text: str
) -> str:
    text = text.strip()
    try:
        return str(uuid.UUID(text))
    except ValueError:
        pass
    resolved = _tier2_reference(db, ctx, entity, text)
    if resolved is not None:
        return str(resolved)
    listing = entity.operations.get("list")
    if (
        listing is None
        or listing.search_param is None
        or not can(ctx, listing.permission)
    ):
        raise ValueError(
            f"{text!r} is not an id, and {entity.module}.{entity.entity} has no text "
            "search to resolve it — find the id with list_records first"
        )
    query = build_query(listing, {}, 10)
    query[listing.search_param] = text
    rows, _ = run_list(db, ctx, listing, query, 10)
    needle = text.lower()
    exact = [
        r
        for r in rows
        if isinstance(r, dict)
        and r.get("id") is not None
        and any(isinstance(v, str) and v.strip().lower() == needle for v in r.values())
    ]
    if len(exact) == 1:
        return str(exact[0]["id"])
    candidates = exact or rows
    if not candidates:
        raise ValueError(f"no {entity.module}.{entity.entity} record matches {text!r}")
    raise ValueError(
        f"{text!r} matches several {entity.entity}: "
        f"{[compact_row(r, entity.reference_field) for r in candidates[:5]]} — "
        "ask the user which one, then call get_record with its id"
    )


# ── linked records ───────────────────────────────────────────────────────────

MAX_LINK_LOOKUPS = 5
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I
)
_LABEL_KEYS = ("display_name", "name", "full_name", "title", "label", "code")


def display_label(body: Any, entity: AutoEntity) -> str | None:
    """The human name of a record: its reference field, a name-like field,
    or a ``*_number``; None when it has none."""
    if not isinstance(body, dict):
        return None
    keys = [entity.reference_field] if entity.reference_field else []
    keys += [k for k in body if k.endswith("_number")] + list(_LABEL_KEYS)
    for key in keys:
        value = body.get(key) if key else None
        if isinstance(value, str | int) and str(value).strip():
            return str(value)
    return None


def _link_target(ctx: ToolContext, module: str, stem: str) -> AutoEntity | None:
    """The readable entity a ``<stem>_id`` field points at: same module first,
    then any other module the user can read. None if nothing matches."""
    variants = _entity_variants(normalize(stem))
    catalog = get_catalog()
    ordered = [catalog.modules[module]] if module in catalog.modules else []
    ordered += [m for m in readable_modules(ctx) if m.module != module]
    for candidate in ordered:
        for key, entity in candidate.entities.items():
            get = entity.operations.get("get")
            if key in variants and get is not None and can(ctx, get.permission):
                return entity
    return None


def label_links(db: Session, ctx: ToolContext, module: str, record: Any) -> Any:
    """Add ``<stem>: <name>`` beside each ``<stem>_id`` the user could open
    themselves — through the same permission check and in-process route as
    any read, at most MAX_LINK_LOOKUPS per record. Ids that cannot be resolved
    (no readable target, an admin-only one like users, or a failed read) are
    left as they are."""
    from ..inprocess import call_route, fill_path

    if not isinstance(record, dict):
        return record
    budget = MAX_LINK_LOOKUPS
    for key, value in list(record.items()):
        if budget <= 0:
            break
        if not key.endswith("_id") or key == "company_id":
            continue
        if not (isinstance(value, str) and _UUID_RE.match(value)):
            continue
        stem = key[: -len("_id")]
        if stem in record or f"{stem}_name" in record:
            continue  # the route already carries the name
        entity = _link_target(ctx, module, stem)
        if entity is None:
            continue
        get = entity.operations["get"]
        budget -= 1
        try:
            body = call_route(db, ctx, "GET", fill_path(get.path, get.id_param, value))
        except Exception:
            continue
        label = display_label(body, entity)
        if label:
            record[stem] = label
    return record


@tool(
    name="get_record",
    description=(
        "Fetch one record of a module by id or by the reference number / name "
        "the user quoted, e.g. get_record(module='deviation_tracker', "
        "entity='deviations', record='DEV-2026-0027'). Pass check=true to "
        "also get pre-sign check findings."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=has_catalog_only_module,
    dynamic_permission=_get_permission,
)
def get_record(db: Session, params: GetRecordParams, *, ctx: ToolContext):
    from ..inprocess import call_route, fill_path

    module = resolve_module(ctx, params.module)
    entity = resolve_entity(ctx, module, params.entity)
    op = resolve_op(entity, "get")
    record_id = resolve_record_id(db, ctx, entity, params.record)
    path = fill_path(op.path, op.id_param, record_id)
    body = _call(lambda: call_route(db, ctx, "GET", path), op)
    result: dict[str, Any] = {"module": op.module, "entity": op.entity}
    if params.check and isinstance(body, dict):
        # On the record as returned — before empty fields are stripped, so a
        # blank field is seen as blank rather than as absent.
        from core.validators import company_today

        from .record_checks import check_record

        findings = check_record(body, entity, company_today(db, ctx.company_id))
        result["checks"] = {
            "findings": [f.as_dict() for f in findings],
            "note": (
                "Deterministic checks. Report these first, by field label; any "
                "observation of your own is a suggestion — say so. Never say "
                "the record is ready to sign: the signer decides."
            ),
        }
    result["record"] = label_links(db, ctx, op.module, _strip_empty(body))
    result["note"] = (
        "Linked records appear by name beside their *_id where available. "
        "Show the user names and reference numbers, not raw ids."
    )
    return _local(db, ctx, result)


# ── search (the auto fallback behind core.search_records) ────────────────────


def search_ops(
    ctx: ToolContext, module: ModuleCatalog, entity_raw: Any | None
) -> list[AutoOperation]:
    """The searchable list operations the call routes to — raises a
    correctable error naming what IS possible when there are none."""
    if entity_raw:
        op = resolve_op(resolve_entity(ctx, module, entity_raw), "list")
        if op.search_param is None:
            names = ", ".join(p.name for p in op.filters) or "none"
            raise EntityRouteError(
                f"{module.module}.{op.entity} has no text search. Use list_records("
                f"module='{module.module}', entity='{op.entity}', filters=...) — "
                f"filters: {names}."
            )
        return [op]
    lists = [op for op in readable_ops(ctx, module) if op.kind == "list"]
    searchable = [op for op in lists if op.search_param is not None]
    if not searchable:
        hints = "; ".join(
            f"{op.entity}: {', '.join(p.name for p in op.filters) or 'no filters'}"
            for op in lists[:4]
        )
        raise EntityRouteError(
            f"{module_label(module)} has no text search. Use list_records(module="
            f"'{module.module}', entity=..., filters=...) — {hints}."
        )
    return searchable[:MAX_SEARCH_ENTITIES]


def run_search(
    db: Session, ctx: ToolContext, ops: list[AutoOperation], q: str, limit: int
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for op in ops:
        query = build_query(op, {}, limit)
        query[op.search_param] = q  # type: ignore[index]
        rows, _total = run_list(db, ctx, op, query, limit)
        entity = get_catalog().modules[op.module].entities[op.entity]
        for row in rows:
            compact = compact_row(row, entity.reference_field)
            if isinstance(compact, dict):
                matches.append({"entity": op.entity, **compact})
    return matches[: max(limit, 1) * len(ops)][:MAX_AUTO_LIMIT]
