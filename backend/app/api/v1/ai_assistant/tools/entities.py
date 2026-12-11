"""Entity descriptors — the registered backends behind the GENERIC mutation
surface (``get_model_schema`` / ``create_record`` / ``update_record``).

The generic tools give the model ONE way to write records across modules, but
nothing here is generic underneath: a module opts an entity in from its own
``ai_tools.py`` by registering a descriptor whose parts are exactly what a
bespoke mutating tool would have had — a Pydantic params model (the single
source of both validation and the schema ``get_model_schema`` serves), a
SERVICE-layer handler (state machines, sequences and business validation live
in services; descriptors never touch the ORM), a deterministic PREVIEWER for
the approval card, and a per-operation permission re-checked at execution
time. Mutations keep flowing through the untouched confirm-before-write
pending-action pipeline.

Two things are deliberately DATA, not wire schema: ``required_if`` (fields
that become required when another field holds a given value — e.g. a
reservation's ``is_study_related=True`` makes study_number/study_type/
partner_id required) and ``fk_hints`` (how the model should resolve a name
the user gave into the id a field wants). Both are returned by
``get_model_schema`` for the model to read; wire schemas stay flat.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from ..tool_context import (
    ToolContext,
    ToolPermissionError,
    check_requirement,
    check_tool_permission,
)


class EntityRouteError(ValueError):
    """Unknown module/entity/operation — a model-correctable routing mistake.

    Raised with a message that names what DOES exist and points the model at
    ``get_model_schema``; the executor turns it into an ordinary error
    tool-result, never a crash."""


@dataclass(frozen=True)
class RequiredIf:
    """``field`` becomes required when every key of ``when`` equals the given
    value on the (create: submitted / update: merged) record."""

    field: str
    when: dict[str, Any]
    hint: str = ""  # what to ask the user / how to resolve it


@dataclass(frozen=True)
class EntityOp:
    """One operation on an entity. ``params`` is BOTH the validator for
    ``fields_data`` and the schema ``get_model_schema`` serves.

    Handler/previewer signatures:
    - create: ``handler(db, params, *, ctx) -> dict`` /
              ``previewer(db, params, *, ctx) -> str``
    - update: ``handler(db, record_id: UUID, params, *, ctx) -> dict`` /
              ``previewer(db, record_id: UUID, params, *, ctx) -> str``
    Previewers may raise ``ValueError`` for a would-fail action (wrong state,
    violated conditional requirement) — the user is never asked to approve
    something doomed.
    """

    params: type[BaseModel]
    permission: tuple[str, list[str]]
    handler: Callable[..., Any]
    previewer: Callable[..., str]


@dataclass(frozen=True)
class EntityDescriptor:
    module: str  # must equal every op's permission[0] (enforced on register)
    entity: str
    label: str
    description: str  # one line — get_model_schema listing + open_app hint
    create: EntityOp | None = None
    update: EntityOp | None = None
    required_if: tuple[RequiredIf, ...] = ()
    # field (dotted for nested, e.g. "lines[].room_id") → how to resolve it,
    # e.g. "search_accounting(q=<sponsor name>) → the partner result's id".
    fk_hints: dict[str, str] = field(default_factory=dict)
    # Optional: turn a human reference ("R/00007") into the record's
    # UUID for update_record. (db, text, ctx) -> UUID; raise ValueError with
    # guidance when nothing matches.
    resolve_reference: Callable[..., UUID] | None = None
    # A minimal VALID create fields_data — fuels the required_if consistency
    # test (force each rule's condition, blank its field, previewer must
    # reject). Mandatory whenever required_if is declared.
    example: dict[str, Any] | None = None

    def op(self, operation: str) -> EntityOp:
        selected = self.create if operation == "create" else self.update
        if selected is None:
            supported = [
                name
                for name, op in (("create", self.create), ("update", self.update))
                if op is not None
            ]
            raise EntityRouteError(
                f"{self.module}.{self.entity} does not support '{operation}' — "
                f"supported: {', '.join(supported) or 'none'}"
            )
        return selected


_ENTITIES: dict[tuple[str, str], EntityDescriptor] = {}


def ai_entity(
    *,
    module: str,
    entity: str,
    label: str,
    description: str,
    create: EntityOp | None = None,
    update: EntityOp | None = None,
    required_if: tuple[RequiredIf, ...] = (),
    fk_hints: dict[str, str] | None = None,
    resolve_reference: Callable[..., UUID] | None = None,
    example: dict[str, Any] | None = None,
) -> EntityDescriptor:
    """Register an entity descriptor. Called at module level from a module's
    ``ai_tools.py`` — the existing lazy discovery walker imports that file, so
    entities need no walker of their own."""
    if create is None and update is None:
        raise TypeError(f"entity {module}.{entity} declares no operations")
    for name, op in (("create", create), ("update", update)):
        if op is not None and op.permission[0] != module:
            raise TypeError(
                f"entity {module}.{entity} {name} permission names app "
                f"{op.permission[0]!r} — an entity's permissions must belong "
                "to its own module"
            )
    if required_if and example is None:
        raise TypeError(
            f"entity {module}.{entity} declares required_if rules but no "
            "`example` — the consistency test needs a minimal valid payload"
        )
    descriptor = EntityDescriptor(
        module=module,
        entity=entity,
        label=label,
        description=" ".join(description.split()),
        create=create,
        update=update,
        required_if=tuple(required_if),
        fk_hints=dict(fk_hints or {}),
        resolve_reference=resolve_reference,
        example=example,
    )
    _ENTITIES[(module, entity)] = descriptor
    return descriptor


def get_entity(module: str, entity: str) -> EntityDescriptor:
    descriptor = _ENTITIES.get((module.strip().lower(), entity.strip().lower()))
    if descriptor is None:
        known = ", ".join(f"{m}.{e}" for m, e in sorted(_ENTITIES)) or "none yet"
        raise EntityRouteError(
            f"no record type '{entity}' in module '{module}'. Known record "
            f"types: {known}. Call get_model_schema(module) to list a "
            "module's record types."
        )
    return descriptor


def entities_for(module: str) -> list[EntityDescriptor]:
    return [d for (m, _), d in sorted(_ENTITIES.items()) if m == module]


def _holds(ctx: ToolContext, permission: Any) -> bool:
    """``permission`` is an (app, verbs) pair, or a catalog Requirement for an
    auto-catalog descriptor."""
    try:
        if isinstance(permission, tuple):
            check_tool_permission(ctx, *permission)
        else:
            check_requirement(ctx, permission)
    except ToolPermissionError:
        return False
    return True


def user_operations(ctx: ToolContext, descriptor: EntityDescriptor) -> list[str]:
    """The operations THIS user may perform on the entity."""
    ops = []
    if descriptor.create is not None and _holds(ctx, descriptor.create.permission):
        ops.append("create")
    if descriptor.update is not None and _holds(ctx, descriptor.update.permission):
        ops.append("update")
    return ops


def user_writable_ops(ctx: ToolContext) -> bool:
    """True when the user may perform at least one operation on at least one
    registered entity — module-owned or auto-catalog — gates whether the
    generic tools are shown at all."""
    if any(user_operations(ctx, d) for d in _ENTITIES.values()):
        return True
    from .auto_writes import auto_descriptors

    return any(user_operations(ctx, d) for d in auto_descriptors().values())


def read_only_message(module: str) -> str:
    """What to tell the user when they ask the assistant to create or change
    records in an area it can only read — one sentence, then stop."""
    from ..access import known_area

    area = known_area(module)
    label = area.label if area else module.replace("_", " ").title()
    return (
        f"The assistant can look up {label} records but cannot create or "
        f'change them. Tell the user exactly: "I can look up {label} records, '
        f"but I can't create or change them — please do that in {label}.\" "
        "Do not try any other tool for it."
    )


def resolve_write_entity(module: str, entity: str) -> EntityDescriptor:
    """A module's own descriptor (Tier 2) first, then an auto-catalog one.
    A module with nothing the assistant may write gets the plain read-only
    answer, not a list of record types to try."""
    try:
        return get_entity(module, entity)
    except EntityRouteError as exc:
        from . import auto_writes

        found = auto_writes.find(module, entity)
        if found is None:
            if not write_entities_for(module):
                raise EntityRouteError(read_only_message(module)) from None
            raise exc from None
        return found


def write_entities_for(module: str) -> list[EntityDescriptor]:
    from . import auto_writes

    return entities_for(module) + auto_writes.for_module(module)
