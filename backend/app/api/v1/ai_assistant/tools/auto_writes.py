"""Auto-catalog WRITES: entity descriptors synthesized from a module's own
create/update routes, behind the existing generic ``get_model_schema`` /
``create_record`` / ``update_record`` surface.

Nothing about the approval pipeline changes: every write is proposed through
the executor, pauses into an AIPendingAction with a deterministic preview, and
runs only on the approval path, after the permission is re-checked. What this
module adds is the descriptor parts a hand-written ``ai_entity`` would have
had, built generically:

- params: the route's own request-body model (validation is the route's own);
- create previewer: the validated fields, rendered by their titles;
- update previewer: the record as the user's own GET returns it, an old → new
  diff of ONLY the fields that would change, and a SHA-256 fingerprint of that
  record, frozen on the pending action;
- update handler: re-reads the record and refuses with "record changed since
  proposal, re-preview" if the fingerprint no longer matches (or is missing),
  then sends only the changed fields — a true PATCH;
- handlers call the route in-process as the user (``..inprocess``).

Precedence: a module's own ``ai_entity`` descriptor (Tier 2) always wins. An
auto descriptor is never synthesized for an entity a Tier 2 descriptor covers,
under any singular/plural spelling. Which modules get auto writes at all is
decided by ``policy.py`` (``AUTO_WRITES_ENABLED``, read-only modules, data
class) when the catalog is built.
"""

import hashlib
import json
import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..tool_context import ToolContext, current_expected_fingerprint
from .catalog import AutoEntity, AutoOperation, get_catalog
from .entities import EntityDescriptor, EntityOp
from .registry import Preview


class StaleRecordError(ValueError):
    """The record changed between proposal and approval."""


def fingerprint(record: Any) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _title(model: type[BaseModel], name: str) -> str:
    info = model.model_fields.get(name)
    if info is not None and info.title:
        return info.title
    return name.replace("_", " ").capitalize()


def _show(value: Any) -> str:
    if value is None or value == "":
        return "(empty)"
    if isinstance(value, dict):
        for key in ("display_name", "name", "number", "id"):
            if value.get(key) not in (None, ""):
                return str(value[key])
    if isinstance(value, list):
        return ", ".join(_show(v) for v in value) or "(none)"
    return str(value)


def _same(old: Any, new: Any) -> bool:
    if isinstance(old, dict) and "id" in old and not isinstance(new, dict):
        old = old["id"]
    return json.dumps(old, sort_keys=True, default=str) == json.dumps(
        new, sort_keys=True, default=str
    )


def _changes(params: BaseModel) -> dict[str, Any]:
    return params.model_dump(mode="json", exclude_unset=True)


def _read_current(
    db: Session, ctx: ToolContext, get_op: AutoOperation, record_id
) -> Any:
    from ..inprocess import call_route, fill_path
    from .auto import _call

    path = fill_path(get_op.path, get_op.id_param, str(record_id))
    return _call(lambda: call_route(db, ctx, "GET", path), get_op)


def _diff(current: Any, changes: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    current = current if isinstance(current, dict) else {}
    return {
        name: (current.get(name), new)
        for name, new in changes.items()
        if name not in current or not _same(current.get(name), new)
    }


def _label(module: str) -> str:
    from .auto import module_label

    return module_label(get_catalog().modules[module])


# ── descriptor parts ─────────────────────────────────────────────────────────


def _create_op(entity: AutoEntity, op: AutoOperation) -> EntityOp:
    assert op.body_model is not None
    model = op.body_model

    def previewer(db: Session, params: BaseModel, *, ctx: ToolContext) -> str:
        fields = _changes(params)
        lines = [f"Create a {entity.label.lower()} record in {_label(op.module)}:"]
        lines += [f"- {_title(model, k)}: {_show(v)}" for k, v in fields.items()]
        return "\n".join(lines)

    def handler(db: Session, params: BaseModel, *, ctx: ToolContext) -> dict:
        from ..inprocess import call_route
        from .auto import _call, compact_row

        body = _call(
            lambda: call_route(db, ctx, op.method, op.path, json=_changes(params)), op
        )
        return {
            "module": op.module,
            "entity": op.entity,
            "created": compact_row(body, entity.reference_field),
        }

    return EntityOp(
        params=model,
        permission=op.permission,  # type: ignore[arg-type]  # a catalog Requirement
        handler=handler,
        previewer=previewer,
    )


def _update_op(
    entity: AutoEntity, op: AutoOperation, get_op: AutoOperation
) -> EntityOp:
    assert op.body_model is not None
    model = op.body_model

    def previewer(db: Session, record_id, params: BaseModel, *, ctx: ToolContext):
        current = _read_current(db, ctx, get_op, record_id)
        diff = _diff(current, _changes(params))
        if not diff:
            raise ValueError(
                "nothing would change — the record already has these values"
            )
        name = (
            _show(current.get("name") or current.get("display_name"))
            if isinstance(current, dict)
            else ""
        )
        head = (
            f"Update {entity.label.lower()} {name or record_id} in {_label(op.module)}:"
        )
        lines = [head] + [
            f"- {_title(model, k)}: {_show(old)} → {_show(new)}"
            for k, (old, new) in diff.items()
        ]
        return Preview(text="\n".join(lines), target_fingerprint=fingerprint(current))

    def handler(db: Session, record_id, params: BaseModel, *, ctx: ToolContext) -> dict:
        from ..inprocess import call_route, fill_path
        from .auto import _call, compact_row

        expected = current_expected_fingerprint.get()
        if not expected:
            raise StaleRecordError(
                "this proposal carries no record fingerprint — re-preview it with "
                "update_record before asking the user to approve again"
            )
        current = _read_current(db, ctx, get_op, record_id)
        if fingerprint(current) != expected:
            raise StaleRecordError(
                "record changed since proposal, re-preview — call update_record "
                "again so the user approves the change against the current record"
            )
        changed = {
            k: new for k, (_old, new) in _diff(current, _changes(params)).items()
        }
        path = fill_path(op.path, op.id_param, str(record_id))
        body = _call(lambda: call_route(db, ctx, op.method, path, json=changed), op)
        return {
            "module": op.module,
            "entity": op.entity,
            "updated": compact_row(body, entity.reference_field),
            "changed_fields": sorted(changed),
        }

    return EntityOp(
        params=model,
        permission=op.permission,  # type: ignore[arg-type]  # a catalog Requirement
        handler=handler,
        previewer=previewer,  # type: ignore[arg-type]  # returns a Preview
    )


# ── descriptor registry ──────────────────────────────────────────────────────

_cache: tuple[int, dict[tuple[str, str], EntityDescriptor]] | None = None


def _tier2_covers(module: str, entity: str) -> bool:
    from .auto import _entity_variants
    from .entities import _ENTITIES

    return any((module, v) in _ENTITIES for v in _entity_variants(entity))


def auto_descriptors() -> dict[tuple[str, str], EntityDescriptor]:
    """Every writable auto entity, keyed (module, entity). Built from the
    catalog once per catalog object (it is built once per process)."""
    global _cache
    from .discovery import ensure_discovered

    ensure_discovered()
    catalog = get_catalog()
    if _cache is not None and _cache[0] == id(catalog):
        return _cache[1]
    out: dict[tuple[str, str], EntityDescriptor] = {}
    for module in catalog.visible_modules():
        for entity in module.entities.values():
            create = entity.operations.get("create")
            update = entity.operations.get("update")
            get = entity.operations.get("get")
            if create is None and update is None:
                continue
            if _tier2_covers(module.module, entity.entity):
                continue
            out[(module.module, entity.entity)] = EntityDescriptor(
                module=module.module,
                entity=entity.entity,
                label=entity.label,
                description=entity.description
                or f"{entity.label} — written through the module's own API.",
                create=_create_op(entity, create) if create else None,
                update=_update_op(entity, update, get) if update and get else None,
                resolve_reference=_reference_resolver(entity),
            )
    _cache = (id(catalog), out)
    return out


def _reference_resolver(entity: AutoEntity):
    def resolve(db: Session, text: str, ctx: ToolContext) -> uuid.UUID:
        from .auto import resolve_record_id

        return uuid.UUID(resolve_record_id(db, ctx, entity, text))

    return resolve


def _module_key(raw: str) -> str | None:
    from .auto import _module_tokens, normalize

    token = normalize(raw)
    for module in get_catalog().visible_modules():
        if token in _module_tokens(module):
            return module.module
    return None


def find(module: str, entity: str) -> EntityDescriptor | None:
    """The auto descriptor for a (module, entity) spelling, or None."""
    from .auto import _entity_variants, normalize

    descriptors = auto_descriptors()
    key = _module_key(module)
    if key is None:
        return None
    for variant in _entity_variants(normalize(entity)):
        if (key, variant) in descriptors:
            return descriptors[(key, variant)]
    return None


def for_module(module: str) -> list[EntityDescriptor]:
    key = _module_key(module)
    return [d for (m, _), d in sorted(auto_descriptors().items()) if m == key]
