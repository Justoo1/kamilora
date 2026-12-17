"""The page the user is on when they ask — and what to suggest they ask.

The floating assistant sends the browser path with each message
(``MessageCreate.page_path``). It is stored on the user's message as typed and
resolved here at turn time, against the user's permissions as they are NOW,
into a module, a record type and a record id. The prompt then tells the model
what "this record" means, so "summarise this" works without the user quoting
a reference number.

Resolution is deliberately forgiving and never fails a turn: a path that names
no area the assistant serves (``/settings``, ``/profile``) simply gives no
context. The path is only ever a hint to the model — every lookup it leads to
still goes through the ordinary tools and their permission checks.
"""

import re
from dataclasses import asdict, dataclass

from .access import known_area, no_access_sentence, reachable_modules
from .tool_context import ToolContext

# Frontend route segments that differ from the backend module name. Every
# other segment maps by turning "-" into "_" (``/study-radar`` → study_radar).
FRONTEND_ROUTE_MODULES = {
    "tests": "test_management",
    "supply": "supply_ordering",
    "documents": "document_management",
}
# A module whose pages sit under another app's route: (first, second) segment
# → module, the rest of the path read as that module's (``/school/portal/
# announcements/<id>`` is a Portal announcement, not a School page).
NESTED_ROUTE_MODULES = {
    ("school", "portal"): "portal",
}
# Path segments that are actions, not record types.
_ACTION_SEGMENTS = {"new", "edit", "create", "view"}
_UUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I
)
MAX_PATH_CHARS = 512
MAX_SUGGESTIONS = 4


@dataclass(frozen=True)
class PageContext:
    path: str
    module: str
    label: str
    accessible: bool
    # Not reachable through the assistant, yet the user holds a group on the
    # module (they can open the page): "I can't look it up", not "no access".
    granted: bool = False
    entity: str | None = None
    entity_label: str | None = None
    record_id: str | None = None
    # On a report page (".../reports/<name>"): the report's name, e.g.
    # "Trial Balance"; "Reports" on a module's reports index.
    report: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _segments(path: str) -> list[str]:
    path = path.split("?", 1)[0].split("#", 1)[0]
    return [s for s in path.split("/") if s]


def _entity(ctx: ToolContext, module: str, segments: list[str], has_record: bool):
    """The catalog record type the path points at: the segment just before
    the record id, else the first type-like segment, else the module's own
    top-level type. None when nothing matches — the page still has a module."""
    from .tools.auto import resolve_entity
    from .tools.catalog import get_catalog
    from .tools.entities import EntityRouteError

    catalog_module = get_catalog().modules.get(module)
    if catalog_module is None:
        return None
    candidates = [
        s for s in segments if not _UUID.match(s) and s not in _ACTION_SEGMENTS
    ]
    if has_record:
        candidates.reverse()  # the segment nearest the id names its type
    for segment in candidates:
        try:
            return resolve_entity(ctx, catalog_module, segment)
        except EntityRouteError:
            continue
    return catalog_module.entities.get(module)


def resolve_page(ctx: ToolContext, path: str | None) -> PageContext | None:
    if not path:
        return None
    segments = _segments(path[:MAX_PATH_CHARS])
    if not segments:
        return None
    shown = "/" + "/".join(segments)
    first = segments[0].lower()
    nested = (
        NESTED_ROUTE_MODULES.get((first, segments[1].lower()))
        if len(segments) > 1
        else None
    )
    if nested is not None:
        module = nested
        segments = segments[1:]
    else:
        module = FRONTEND_ROUTE_MODULES.get(first, first.replace("-", "_"))
    area = known_area(module)
    if area is None or area.module != module:
        return None
    accessible = ctx.is_admin or module in reachable_modules(ctx)
    record_id = next((s for s in reversed(segments[1:]) if _UUID.match(s)), None)
    report = _report(segments)
    entity = (
        _entity(ctx, module, segments[1:], record_id is not None)
        if accessible and report is None
        else None
    )
    return PageContext(
        path=shown,
        module=module,
        label=area.label,
        accessible=accessible,
        granted=any(g["app_name"] == module for g in ctx.groups),
        entity=entity.entity if entity else None,
        entity_label=entity.label if entity else None,
        record_id=record_id.lower() if record_id else None,
        report=report,
    )


def _report(segments: list[str]) -> str | None:
    lowered = [s.lower() for s in segments]
    if "reports" not in lowered:
        return None
    rest = segments[lowered.index("reports") + 1 :]
    if not rest or _UUID.match(rest[0]):
        return "Reports"
    return " ".join(w.capitalize() for w in rest[0].replace("_", "-").split("-"))


def page_prompt(page: PageContext | None) -> str:
    """The system-prompt paragraph describing the page; empty without one."""
    if page is None:
        return ""
    if not page.accessible and page.granted:
        return (
            f"\n\nThe user is on a {page.label} page, which you cannot look up "
            f"for them. If they ask about it, say you can't read {page.label} "
            "records for them and that the page itself has the details."
        )
    if not page.accessible:
        return (
            f"\n\nThe user is on a {page.label} page, but has no access to "
            f"{page.label} through you. If they ask about it (or about "
            f'"this page"), reply with exactly: "{no_access_sentence(page.label)}"'
        )
    if page.report:
        which = (
            "a reports page"
            if page.report == "Reports"
            else (f"the {page.report} report")
        )
        return (
            f"\n\nThe user is looking at {which} in {page.label} "
            f"(module='{page.module}'). To explain a report, run it for the "
            "period they mean AND the period before it, compare the two, and "
            "lead with the biggest movements and their figures. Every figure "
            "comes from a tool; say which periods you compared."
        )
    what = page.entity_label or "record"
    if page.record_id:
        entity = f", entity='{page.entity}'" if page.entity else ""
        return (
            f"\n\nThe user is looking at one {what} in {page.label} "
            f"(module='{page.module}'{entity}, record id {page.record_id}). "
            'When they say "this", "this record" or "here", they mean that '
            "record: fetch it with this area's tools (get_record where you have "
            "it) and its change history with get_record_history before "
            "answering. Asked to check or review it before signing, call "
            "get_record with check=true and report its findings first. Refer "
            "to it by its reference number or name, never the id."
        )
    listing = f"the {what} list" if page.entity_label else "a page"
    return (
        f"\n\nThe user is looking at {listing} in {page.label} "
        f'(module=\'{page.module}\'). Questions about "this list" or "here" '
        "are about that area."
    )


def suggestions(ctx: ToolContext, page: PageContext | None) -> list[str]:
    """Starter questions for the composer: about the record or list on
    screen when there is one the user can reach, otherwise one or two per
    area they hold (a module's own ``AI_APP_PROMPTS`` first)."""
    if page is not None and not page.accessible:
        return []
    if page is not None and page.report:
        return [
            "Explain this report: what changed from the previous period?",
            "What are the biggest movements this month?",
        ]
    if page is not None and page.record_id:
        what = (page.entity_label or "record").lower()
        return [
            f"Summarise this {what}",
            f"Check this {what} for gaps before it is signed",
            "Who changed this record recently, and what changed?",
            "What is still open or overdue here?",
        ]
    if page is not None and page.entity_label:
        what = page.entity_label.lower()
        return [
            f"Show the latest {what}",
            f"Which {what} were created this month?",
            f"What can you tell me about {page.label}?",
        ]
    from .tools.discovery import APP_META

    reachable = reachable_modules(ctx)
    out: list[str] = []
    for app, meta in APP_META.items():
        if (ctx.is_admin or app in reachable) and meta.prompts:
            out += list(meta.prompts[:2])
    if len(out) < MAX_SUGGESTIONS:
        from .access import all_areas

        for module, area in sorted(all_areas().items(), key=lambda kv: kv[1].label):
            if module in APP_META or not (ctx.is_admin or module in reachable):
                continue
            out.append(f"What can you look up in {area.label}?")
            if len(out) >= MAX_SUGGESTIONS:
                break
    return out[:MAX_SUGGESTIONS]
