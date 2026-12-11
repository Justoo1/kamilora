"""JSON-schema flattening for tool definitions.

Pydantic's ``model_json_schema()`` emits ``$ref``/``$defs`` for nested models
and decorates everything with ``title``. Small local models get confused by
both, and Gemini (Phase 2) outright rejects refs — so every ToolDefinition's
parameters pass through ``flatten_schema`` once, at registration time.
"""

from typing import Any


def flatten_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline $defs, strip titles, and simplify `anyOf [X, null]` to X.

    The optional-field simplification matters for tool schemas specifically:
    `field: str | None = None` emits `anyOf: [{type: string}, {type: null}]`,
    and the field is already absent from `required` — collapsing to the
    non-null branch loses nothing and keeps the schema flat.
    """
    defs = schema.get("$defs", {})
    return _walk_flatten(schema, defs)


def _walk_flatten(schema: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    def resolve(node: Any) -> Any:
        if isinstance(node, list):
            return [resolve(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref_name = node["$ref"].split("/")[-1]
            target = defs.get(ref_name, {})
            merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
            return resolve(merged)
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in ("title", "$defs"):
                continue
            out[key] = resolve(value)
        if "anyOf" in out:
            branches = [b for b in out["anyOf"] if b != {"type": "null"}]
            if len(branches) == 1:
                rest = {k: v for k, v in out.items() if k != "anyOf"}
                out = {**branches[0], **rest}
        return out

    return resolve(schema)


# Gemini's functionDeclarations accept only an OpenAPI-flavored subset of JSON
# Schema. Everything here is already flattened (no $ref/$defs/title), so the
# scrub is subtractive: drop keywords it rejects, keep only the `format` values
# it documents for strings, and recurse.
_GEMINI_KEEP_STRING_FORMATS = {"enum", "date-time"}
_GEMINI_DROP_KEYS = {
    "additionalProperties",
    "default",
    "examples",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "const",
}


def gemini_scrub(schema: dict[str, Any]) -> dict[str, Any]:
    def scrub(node: Any) -> Any:
        if isinstance(node, list):
            return [scrub(item) for item in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        folded_format: Any = None
        for key, value in node.items():
            if key in _GEMINI_DROP_KEYS:
                continue
            if (
                key == "format"
                and node.get("type") == "string"
                and value not in _GEMINI_KEEP_STRING_FORMATS
            ):
                folded_format = value
                continue
            out[key] = scrub(value)
        if folded_format is not None:
            # e.g. "uuid"/"date" — fold the hint into the description so the
            # model still learns the expected shape. Applied AFTER the key loop
            # so a later-iterated "description" key can't overwrite it.
            description = out.get("description") or ""
            out["description"] = (
                f"{description} (format: {folded_format})".strip()
                if description
                else f"format: {folded_format}"
            )
        return out

    return scrub(schema)
