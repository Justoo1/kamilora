"""What the user can NOT reach through the assistant, and how to say so.

The registry already hides every tool the user lacks (``build_registry``), so
the model never sees an area it would only be denied on. That alone leaves it
guessing when a user asks about one: it does not know the area exists, so it
answers vaguely or tries an unrelated tool. This module names those areas so
the prompt (``agent/prompts.py``) can tell the model which ones are off-limits
and the exact sentence to answer with, and so the resolvers (``tools/auto.py``,
``tools/core.py``) can tell "you have no access to Sales" apart from "there is
no such module".

Only modules the assistant could otherwise serve are listed: a module the AI
policy denies to everyone (``synapse``, ``users``…) is not a permission
question and never appears here. An administrator holds every grant, so the
list is always empty for one.
"""

import re
from dataclasses import dataclass

from .tool_context import ToolContext


@dataclass(frozen=True)
class Area:
    module: str
    label: str
    # Lower-case words a user might type for it: the module name with spaces,
    # its label and its aliases.
    words: tuple[str, ...]


def no_access_sentence(label: str) -> str:
    """The one wording the user sees, wherever the refusal comes from."""
    return (
        f"You don't have access to {label}. If you need it, ask an "
        "administrator to grant it to you."
    )


def all_areas() -> dict[str, Area]:
    """Every area the assistant serves for someone: modules with their own
    tools (``ai_tools.py``) plus every module the auto catalog exposes."""
    from .tools.catalog import get_catalog
    from .tools.discovery import APP_META, ensure_discovered

    ensure_discovered()
    areas: dict[str, Area] = {}
    for module in get_catalog().visible_modules():
        meta = APP_META.get(module.module)
        label = meta.label if meta else module.label
        aliases = (*module.aliases, *(meta.aliases if meta else ()))
        areas[module.module] = Area(
            module=module.module,
            label=label,
            words=_words(module.module, label, aliases),
        )
    for app, meta in APP_META.items():
        if app not in areas:
            areas[app] = Area(
                module=app,
                label=meta.label,
                words=_words(app, meta.label, meta.aliases),
            )
    return areas


def _words(module: str, label: str, aliases: tuple[str, ...]) -> tuple[str, ...]:
    words = {module.replace("_", " "), label.lower(), *(a.lower() for a in aliases)}
    return tuple(sorted(w for w in words if w.strip()))


def reachable_modules(ctx: ToolContext) -> set[str]:
    """Modules this user can reach through any assistant tool."""
    from .tools.auto import readable_modules, tier2_apps

    return tier2_apps(ctx) | {m.module for m in readable_modules(ctx)}


# Platform services, not apps a user is granted: never listed as "no access"
# (they still resolve, so a call naming one gets the ordinary answer).
NOT_APPS = frozenset({"app_guides", "attachments", "sequences"})


def denied_areas(ctx: ToolContext) -> list[Area]:
    """Areas the assistant serves, that THIS user holds no grant for. Sorted
    by label, so the prompt is stable from turn to turn."""
    if ctx.is_admin:
        return []
    reachable = reachable_modules(ctx)
    return sorted(
        (
            area
            for module, area in all_areas().items()
            if module not in reachable and module not in NOT_APPS
        ),
        key=lambda area: area.label.lower(),
    )


def known_area(raw: object) -> Area | None:
    """The area a routing string names (module, label or alias), whoever may
    read it — so a resolver can tell "no access" from "no such module"."""
    token = re.sub(r"[\s\-_]+", " ", str(raw or "").strip().lower())
    if not token:
        return None
    for area in all_areas().values():
        if token in area.words:
            return area
    return None


def refusal_for(ctx: ToolContext, raw: object) -> str | None:
    """A tool-result for a call that named an area the user cannot reach:
    tells the model to answer with the fixed sentence. None when ``raw``
    names no known area, or one the user can reach (a different error)."""
    area = known_area(raw)
    if (
        area is None
        or ctx.is_admin
        or area.module in NOT_APPS
        or area.module in reachable_modules(ctx)
    ):
        return None
    return (
        f"The user has no access to {area.label}. Reply with exactly: "
        f'"{no_access_sentence(area.label)}" Do not try any other tool for it.'
    )


_VERB_WORDS = {"read": "view", "create": "create", "update": "change"}


def denial_message(exc: Exception) -> str:
    """The tool-result for a permission denial: the technical reason, then the
    sentence to give the user — "no access to <label>" when the app is not
    granted at all, "you can't <verb> in <label>" when only a verb is."""
    app = getattr(exc, "app", None)
    if not app:
        return str(exc)
    area = known_area(app)
    if area is not None:
        label = area.label
    else:
        from .tools.catalog import display_label

        label = display_label(app)
    missing = getattr(exc, "missing", ())
    if missing:
        verbs = " or ".join(
            _VERB_WORDS.get(str(v)) or str(v).replace("_", " ") for v in missing
        )
        sentence = (
            f"You don't have permission to {verbs} records in {label}. If you "
            "need to, ask an administrator to grant it to you."
        )
    else:
        sentence = no_access_sentence(label)
    return (
        f'{exc}. Tell the user exactly: "{sentence}" Do not try another way around it.'
    )


def mentioned(areas: list[Area], text: str) -> list[Area]:
    """The areas whose name or alias appears in ``text`` as whole words."""
    haystack = " ".join(text.lower().replace("_", " ").replace("-", " ").split())
    return [
        area
        for area in areas
        if any(
            re.search(rf"(?<!\w){re.escape(word)}(?!\w)", haystack)
            for word in area.words
        )
    ]


# Asking to make or change something, not to look it up.
_WRITE_INTENT = re.compile(
    r"\b(create|add|make|raise|register|update|change|edit|rename|"
    r"delete|remove|approve|reject|sign|close|reopen|cancel|archive|submit)\b",
    re.IGNORECASE,
)


def read_only_mentions(
    ctx: ToolContext, text: str, writable_apps: set[str]
) -> list[Area]:
    """Areas the user can read but the assistant can't write to, named in a
    message that asks to create or change something. ``writable_apps`` are
    the apps where this user has some way to write through the assistant
    (a module's own mutating tool or a writable record type)."""
    if not text or not _WRITE_INTENT.search(text):
        return []
    reachable = reachable_modules(ctx)
    candidates = [
        area
        for module, area in all_areas().items()
        if module in reachable
        and module not in writable_apps
        and module not in NOT_APPS
    ]
    return mentioned(candidates, text)
