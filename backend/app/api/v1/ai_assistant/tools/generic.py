"""The generic mutation surface: ``get_model_schema`` → ``create_record`` /
``update_record``.

One tool trio for every module instead of a bespoke mutating tool per entity —
but everything underneath is a registered :mod:`entities` descriptor: the
module's own Pydantic schema, service-layer handler, deterministic previewer
and per-operation permission. The executor's ``dynamic_permission`` step
resolves the REAL permission from the routing strings before the payload is
even parsed, and every write still pauses into the confirm-before-write
pending-action flow.

Validation is two-layered on purpose: the outer models here validate the
routing fields, and a ``model_validator`` validates ``fields_data`` against
the descriptor's params model and REPLACES it with the normalized dump — so a
malformed payload (wrong types, missing fields, bad dates) surfaces through
the executor's existing ``"Invalid arguments — field: msg"`` path for the
model to self-correct, and the frozen pending arguments are exactly the
normalized values approval will run.
"""

import uuid
from typing import Any

from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy.orm import Session

from ..llm.schema_compat import flatten_schema
from ..tool_context import ToolContext
from .entities import (
    EntityDescriptor,
    EntityOp,
    read_only_message,
    resolve_write_entity,
    user_operations,
    user_writable_ops,
    write_entities_for,
)
from .registry import tool

_OPERATIONS = ("create", "update")
_READ_OPERATIONS = ("list", "get")


def _compact_errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
    )


def _validated_inner(
    op: EntityOp, fields_data: dict[str, Any], *, patch: bool
) -> dict[str, Any]:
    """Validate ``fields_data`` against the descriptor's model and return the
    normalized dump (PATCH ops keep only the fields the model actually set —
    explicit nulls included — so update semantics survive freezing)."""
    try:
        inner = op.params.model_validate(fields_data)
    except ValidationError as exc:
        raise ValueError(_compact_errors(exc)) from exc
    if patch:
        return inner.model_dump(mode="json", exclude_unset=True)
    return inner.model_dump(mode="json", exclude_none=True)


def _routing(arguments: dict[str, Any]) -> tuple[str, str, str]:
    """Slim string-parse of the routing fields only — used by the executor's
    dynamic-permission step BEFORE any payload validation."""
    module = str(arguments.get("module") or "").strip().lower()
    entity = str(arguments.get("entity") or "").strip().lower()
    operation = str(arguments.get("operation") or "create").strip().lower()
    return module, entity, operation


# ── get_model_schema ─────────────────────────────────────────────────────────


class GetModelSchemaParams(BaseModel):
    module: str = Field(
        min_length=1, max_length=64, description="App name, e.g. 'facility'."
    )
    entity: str | None = Field(
        default=None,
        max_length=64,
        description="Record type, e.g. 'reservation'. Omit to list the module's record types.",
    )
    operation: str = Field(
        default="create",
        description="Which operation's schema: create, update, or list (its filters).",
    )


def _schema_permission(arguments: dict[str, Any], *, ctx: ToolContext):
    module, entity, operation = _routing(arguments)
    if not entity:
        # Listing mode: metadata only, filtered per op inside the handler.
        return ("ai_assistant", ["read"])
    if operation in _READ_OPERATIONS:
        from . import auto

        return auto.resolve(ctx, arguments, operation).permission
    if operation not in _OPERATIONS:
        operation = "create"
    return resolve_write_entity(module, entity).op(operation).permission


def _defaults_of(model: type[BaseModel]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        if info.is_required():
            continue
        default = info.get_default(call_default_factory=True)
        if default is None:
            continue
        try:
            out[name] = default.value if hasattr(default, "value") else default
        except Exception:  # pragma: no cover — exotic defaults stay hidden
            continue
    return out


def _catalog_reader(ctx: ToolContext) -> bool:
    from . import auto

    return auto.has_catalog_only_module(ctx)


def _describe_reads(ctx: ToolContext, module: str) -> tuple[str, list[dict[str, Any]]]:
    """Read side of a module description, from the auto catalog. Returns the
    canonical module name (labels and aliases resolve) and its rows."""
    from . import auto
    from .entities import EntityRouteError

    try:
        resolved = auto.resolve_module(ctx, module)
    except EntityRouteError:
        return module, []
    return resolved.module, auto.describe_reads(ctx, resolved)


@tool(
    name="get_model_schema",
    description=(
        "The field schema for creating or updating a record. Call this BEFORE "
        "create_record or update_record. Returns each field's type, which are "
        "required, and required_if — fields that become REQUIRED when another "
        "field has the given value — plus fk_hints saying how to resolve a "
        "name the user gave into the id a field needs. Omit `entity` to "
        "describe a module: the record types you can read (with their "
        "filters and whether they are searchable) and write."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=lambda ctx: user_writable_ops(ctx) or _catalog_reader(ctx),
    dynamic_permission=_schema_permission,
)
def get_model_schema(db: Session, params: GetModelSchemaParams, *, ctx: ToolContext):
    module = params.module.strip().lower()
    if params.entity and params.operation.strip().lower() in _READ_OPERATIONS:
        from . import auto

        op = auto.resolve(ctx, params.model_dump(), params.operation.strip().lower())
        return {
            "module": op.module,
            "entity": op.entity,
            "operation": op.kind,
            "searchable": op.search_param is not None,
            "filters": [
                {
                    "name": p.name,
                    "type": p.type,
                    **({"values": list(p.enum)} if p.enum else {}),
                    **({"description": p.description} if p.description else {}),
                }
                for p in op.filters
            ],
            "note": f"Use {'list_records' if op.kind == 'list' else 'get_record'}.",
        }
    if not params.entity:
        canonical, reads = _describe_reads(ctx, module)
        module = canonical if not write_entities_for(module) else module
        rows = []
        for descriptor in write_entities_for(module):
            operations = user_operations(ctx, descriptor)
            if operations:
                rows.append(
                    {
                        "entity": descriptor.entity,
                        "label": descriptor.label,
                        "description": descriptor.description,
                        "operations": operations,
                    }
                )
        result: dict[str, Any] = {
            "module": module,
            "entities": rows,
            "note": (
                "Call get_model_schema(module, entity) for a record type's fields."
                if rows
                else read_only_message(module)
            ),
        }
        if reads:
            # Only added when the auto catalog has something this user can
            # read — a write-only description stays exactly what it was.
            result["read"] = reads
            result["read_note"] = (
                "Read these with search_records / list_records / get_record; "
                "if this module has its own tools, prefer those."
            )
        return result

    operation = params.operation.strip().lower()
    if operation not in _OPERATIONS:
        raise ValueError("operation must be 'create', 'update' or 'list'")
    descriptor = resolve_write_entity(module, params.entity)
    op = descriptor.op(operation)
    schema = flatten_schema(op.params.model_json_schema())
    return {
        "module": descriptor.module,
        "entity": descriptor.entity,
        "operation": operation,
        "fields": schema.get("properties", {}),
        "required": schema.get("required", []),
        "required_if": [
            {"field": rule.field, "when": rule.when, "hint": rule.hint}
            for rule in descriptor.required_if
        ],
        "fk_hints": descriptor.fk_hints,
        "defaults": _defaults_of(op.params),
        "note": (
            "Cross-check required AND required_if against what the user said; "
            "resolve names to ids via the hinted tools; ask the user for "
            "anything still missing BEFORE calling "
            f"{'create_record' if operation == 'create' else 'update_record'}."
        ),
    }


# ── create_record ────────────────────────────────────────────────────────────


class CreateRecordParams(BaseModel):
    module: str = Field(min_length=1, max_length=64)
    entity: str = Field(min_length=1, max_length=64)
    fields_data: dict[str, Any] = Field(
        description="Field values exactly as get_model_schema describes them."
    )

    @model_validator(mode="after")
    def _validate_inner(self):
        self.module = self.module.strip().lower()
        self.entity = self.entity.strip().lower()
        op = resolve_write_entity(self.module, self.entity).op("create")
        self.fields_data = _validated_inner(op, self.fields_data, patch=False)
        return self


def _create_permission(arguments: dict[str, Any]) -> tuple[str, list[str]]:
    module, entity, _ = _routing(arguments)
    return resolve_write_entity(module, entity).op("create").permission


def preview_create_record(
    db: Session, params: CreateRecordParams, *, ctx: ToolContext
) -> str:
    op = resolve_write_entity(params.module, params.entity).op("create")
    inner = op.params.model_validate(params.fields_data)
    return op.previewer(db, inner, ctx=ctx)


@tool(
    name="create_record",
    description=(
        "Propose creating a record (the user must approve before anything is "
        "written). ALWAYS call get_model_schema(module, entity) first and "
        "satisfy every required and required_if field; resolve names to ids "
        "via the hinted lookup tools. Never guess a field or an id."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=user_writable_ops,
    dynamic_permission=_create_permission,
    mutating=True,
    previewer=preview_create_record,
)
def create_record(db: Session, params: CreateRecordParams, *, ctx: ToolContext):
    op = resolve_write_entity(params.module, params.entity).op("create")
    inner = op.params.model_validate(params.fields_data)
    return op.handler(db, inner, ctx=ctx)


# ── update_record ────────────────────────────────────────────────────────────


class UpdateRecordParams(BaseModel):
    module: str = Field(min_length=1, max_length=64)
    entity: str = Field(min_length=1, max_length=64)
    record_id: str = Field(
        min_length=1,
        max_length=64,
        description=(
            "The record's UUID, or the human reference the user quoted "
            "(e.g. 'R/00007')."
        ),
    )
    fields_data: dict[str, Any] = Field(
        description="ONLY the fields being changed, per get_model_schema."
    )

    @model_validator(mode="after")
    def _validate_inner(self):
        self.module = self.module.strip().lower()
        self.entity = self.entity.strip().lower()
        op = resolve_write_entity(self.module, self.entity).op("update")
        self.fields_data = _validated_inner(op, self.fields_data, patch=True)
        if not self.fields_data:
            raise ValueError("fields_data is empty — send the fields to change")
        return self


def _update_permission(arguments: dict[str, Any]) -> tuple[str, list[str]]:
    module, entity, _ = _routing(arguments)
    return resolve_write_entity(module, entity).op("update").permission


def _resolve_record_id(
    db: Session, descriptor: EntityDescriptor, record_id: str, ctx: ToolContext
) -> uuid.UUID:
    text = record_id.strip()
    try:
        return uuid.UUID(text)
    except ValueError:
        pass
    if descriptor.resolve_reference is None:
        raise ValueError(
            f"'{text}' is not a UUID and {descriptor.module}.{descriptor.entity} "
            "has no reference lookup — find the record's id with a list/get tool"
        )
    return descriptor.resolve_reference(db, text, ctx)


def preview_update_record(
    db: Session, params: UpdateRecordParams, *, ctx: ToolContext
) -> str:
    descriptor = resolve_write_entity(params.module, params.entity)
    op = descriptor.op("update")
    record_id = _resolve_record_id(db, descriptor, params.record_id, ctx)
    inner = op.params.model_validate(params.fields_data)
    return op.previewer(db, record_id, inner, ctx=ctx)


@tool(
    name="update_record",
    description=(
        "Propose updating a record (user approval required). Send ONLY the "
        "fields being changed. ALWAYS call get_model_schema(module, entity, "
        "operation='update') first; the record is identified by UUID or by "
        "the human reference the user quoted."
    ),
    required_permission=("ai_assistant", ["read"]),
    is_core=True,
    always_exposed=True,
    visible=user_writable_ops,
    dynamic_permission=_update_permission,
    mutating=True,
    previewer=preview_update_record,
)
def update_record(db: Session, params: UpdateRecordParams, *, ctx: ToolContext):
    descriptor = resolve_write_entity(params.module, params.entity)
    op = descriptor.op("update")
    record_id = _resolve_record_id(db, descriptor, params.record_id, ctx)
    inner = op.params.model_validate(params.fields_data)
    return op.handler(db, record_id, inner, ctx=ctx)
