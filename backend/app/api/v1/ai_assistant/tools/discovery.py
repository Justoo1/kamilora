"""Per-module tool discovery — tools live WITH the module that owns the domain.

Mirrors ``core/permissions.collect_app_permissions`` (which walks
``api/v1/*/permissions.py``): a module opts in by shipping
``api/v1/<module>/ai_tools.py`` that registers tools with the assistant's
``@tool`` decorator and exports three module-level strings/lists:

- ``AI_APP_LABEL``        — e.g. "Accounting" (shown to the model by list_apps)
- ``AI_APP_DESCRIPTION``  — one line: what the assistant can do there
- ``AI_APP_ALIASES``      — optional; extra lower-case words the keyword
                            warm-start matches against the user's message
- ``AI_APP_PROMPTS``      — optional; starter questions the chat offers a
                            user who holds this app (``page_context.suggestions``)

Nothing central is edited when a module adds tools. The dependency runs one
way: ``ai_tools.py`` → the registry module; the registry imports NO business
module, so there is no cycle. Discovery is LAZY — triggered by the first
registry build / tool execution, never at ``ai_assistant`` import time — so
importing the assistant package (for its models, say) never drags every
business module's service layer in.

Region gating is honoured exactly as ``core/module_loader.py`` does for
routers: a module whose ``ENABLED_REGIONS`` excludes the current region gets
no tools either (its tables may not even exist here).
"""

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.config import config
from core.loggers import logger

from . import registry as _registry


@dataclass(frozen=True)
class AppMeta:
    app: str
    label: str
    description: str
    aliases: tuple[str, ...] = ()
    # Names of the tools this module's ai_tools.py registered — what the CI
    # conformance guard iterates (test-registered tools are not "discovered").
    tool_names: frozenset[str] = field(default_factory=frozenset)
    # (module, entity) keys this module's ai_tools.py registered via
    # ai_entity() — powers the entity conformance guard and open_app's hint.
    entity_keys: frozenset[tuple[str, str]] = field(default_factory=frozenset)
    # Optional AI_APP_SEARCH export: ``(db, *, company_id, q, limit) -> list``
    # — what the generic ``search_records`` core tool dispatches to. A module
    # without one simply isn't searchable through the generic surface.
    search: Callable[..., Any] | None = None
    # Optional AI_APP_PROMPTS export — starter questions for the composer.
    prompts: tuple[str, ...] = ()


# app_name → metadata, filled by collect_ai_tools(). Read by list_apps, the
# keyword warm-start and the conformance guard.
APP_META: dict[str, AppMeta] = {}

_discovered = False


def collect_ai_tools(package_name: str = "api.v1") -> dict[str, AppMeta]:
    """Import every ``<package_name>.<module>.ai_tools`` that exists and record
    its app metadata. Idempotent per package. Returns the apps found under
    THIS package (the global APP_META accumulates across calls, which is what
    lets a test register a throwaway package alongside the real ones)."""
    package = importlib.import_module(package_name)
    package_path = Path(package.__file__).parent  # type: ignore[arg-type]
    found: dict[str, AppMeta] = {}

    for module_info in pkgutil.iter_modules([str(package_path)]):
        module_name = module_info.name
        if not (package_path / module_name / "ai_tools.py").exists():
            continue

        try:
            module_pkg = importlib.import_module(f"{package_name}.{module_name}")
            enabled_regions = getattr(module_pkg, "ENABLED_REGIONS", None)
            if enabled_regions is not None and config.REGION not in enabled_regions:
                logger.info(
                    "ai_assistant: skipped %s tools — ENABLED_REGIONS=%s, region=%r",
                    module_name,
                    enabled_regions,
                    config.REGION,
                )
                continue

            from . import entities as _entities

            before = set(_registry._TOOLS)
            entities_before = set(_entities._ENTITIES)
            module = importlib.import_module(f"{package_name}.{module_name}.ai_tools")
            registered = frozenset(set(_registry._TOOLS) - before)
            entity_keys = frozenset(set(_entities._ENTITIES) - entities_before)
        except ModuleNotFoundError:
            # Same stance as module_loader: a module whose ai_tools.py cannot
            # import must not take the whole assistant down with it.
            logger.exception(
                "ai_assistant: could not import %s.ai_tools — skipped", module_name
            )
            continue

        label = getattr(module, "AI_APP_LABEL", None)
        description = getattr(module, "AI_APP_DESCRIPTION", None)
        if not label or not description:
            logger.error(
                "ai_assistant: %s.ai_tools must export AI_APP_LABEL and "
                "AI_APP_DESCRIPTION — its tools stay registered but the app is "
                "invisible to list_apps",
                module_name,
            )
            continue
        aliases = tuple(
            str(a).strip().lower()
            for a in getattr(module, "AI_APP_ALIASES", ())
            if str(a).strip()
        )
        prompts = tuple(
            " ".join(str(p).split())
            for p in getattr(module, "AI_APP_PROMPTS", ())
            if str(p).strip()
        )
        search = getattr(module, "AI_APP_SEARCH", None)
        if search is not None and not callable(search):
            logger.error(
                "ai_assistant: %s.ai_tools AI_APP_SEARCH is not callable — ignored",
                module_name,
            )
            search = None
        meta = AppMeta(
            app=module_name,
            label=str(label).strip(),
            description=" ".join(str(description).split()),
            aliases=aliases,
            tool_names=registered,
            entity_keys=entity_keys,
            search=search,
            prompts=prompts,
        )
        # A re-import (second collect of the same package) registers nothing
        # new; keep the names recorded the first time.
        previous = APP_META.get(module_name)
        if previous is not None and not registered:
            meta = AppMeta(
                app=meta.app,
                label=meta.label,
                description=meta.description,
                aliases=meta.aliases,
                tool_names=previous.tool_names,
                entity_keys=entity_keys or previous.entity_keys,
                search=search,
                prompts=prompts,
            )
        APP_META[module_name] = meta
        found[module_name] = meta
        logger.info(
            "ai_assistant: discovered %d tool(s) for app %r",
            len(meta.tool_names),
            module_name,
        )

    return found


def ensure_discovered() -> None:
    """Run the api.v1 walk once, lazily. Called by the registry before the
    first build/execution — never at import time (see module docstring)."""
    global _discovered
    if _discovered:
        return
    _discovered = True  # set first: a tool module importing the registry
    # mid-walk must not re-enter the walk.
    collect_ai_tools("api.v1")


def discovered_tool_names() -> set[str]:
    """Every tool registered by a discovered ai_tools.py (across apps)."""
    ensure_discovered()
    names: set[str] = set()
    for meta in APP_META.values():
        names |= meta.tool_names
    return names
