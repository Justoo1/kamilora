"""Which Chatter thread types belong to which module — for
``tools/history.py``.

Kept outside ``tools/`` on purpose: the tool package imports no other
``api.v1`` module (``test_assistant_package_imports_no_business_module``), and
Chatter's registry is the one thing ``get_record_history`` needs from outside.
Chatter is platform infrastructure, like the company and profile models
``agent/prompts.py`` reads; nothing in ``chatter`` imports the assistant.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from api.v1.chatter.registry import ChatterModelMeta


def thread_types(module: str | None = None) -> list["ChatterModelMeta"]:
    """Every registered thread type, or those whose record belongs to
    ``module`` (its own app, or one it also opens to). Imported lazily, so
    importing the tool package drags no business module in."""
    from api.v1.chatter.registry import CHATTER_MODELS

    from .tools.catalog import get_catalog

    get_catalog()  # builds the internal app: every model module is imported
    return [
        meta
        for meta in CHATTER_MODELS.values()
        if module is None or meta.app_name == module or module in meta.also_apps
    ]


def can_open(db, ctx, res_model: str, res_id) -> bool:
    """May this user open the record? The same rule its Chatter thread uses:
    any of the type's read verbs on its app (or an app it also opens to),
    then its per-record ``visible_to`` when it has one (SOP visibility,
    Document Library folder access). Unknown types are refused."""
    from api.v1.chatter.registry import CHATTER_MODELS

    from .tool_context import ToolPermissionError, check_tool_permission

    thread_types()  # make sure the registry is filled
    meta = CHATTER_MODELS.get(res_model)
    if meta is None:
        return False
    allowed = False
    for app in (meta.app_name, *meta.also_apps):
        for verb in meta.read_actions:
            try:
                check_tool_permission(ctx, app, [verb])
                allowed = True
                break
            except ToolPermissionError:
                continue
        if allowed:
            break
    if not allowed:
        return False
    if meta.visible_to is None:
        return True
    return bool(meta.visible_to(db, res_id, ctx.user_id))
