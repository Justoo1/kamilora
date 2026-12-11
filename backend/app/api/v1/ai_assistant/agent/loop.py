"""The agent loop: complete → execute tools → feed results back, bounded.

A mutating tool call pauses the turn into a pending action (the executor
returns ``pending``); ``resolve_pending_action`` resumes through this same
function with the real result already in history.

Two-stage routing (v2 §A2): the definitions sent with each completion are
rebuilt EVERY iteration from the conversation's active apps — so an
``open_app`` call in iteration N exposes that app's tools in iteration N+1 of
the same turn. Below the staging threshold the whole permitted set is sent
each time, which is exactly v1.

Streaming: each iteration streams through the provider; text deltas are
batched (~150 ms / 40 chars) through the ``on_event`` callback so the Redis
publish volume stays sane, and the aggregated ``StreamDone`` result is what
enters the transcript — a consumer that missed every delta still converges on
the persisted message.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from sqlalchemy.orm import Session

from core.config import config
from core.loggers import logger

from ..llm.factory import resolve_chain, stream_with_fallback
from ..llm.json_repair import extract_json_object
from ..llm.types import (
    ChatMessage,
    CompletionResult,
    StreamDone,
    TextDelta,
    ToolCall,
    ToolCallStart,
    Usage,
)
from ..tool_context import ToolContext
from ..tools import build_registry, execute_tool
from ..tools.registry import (
    activate_app,
    exposed_registry,
    is_staged,
    permitted_apps,
    warm_start_apps,
)
from .budget import fit_budget
from .language import is_off_language, rewrite_in_language
from .prompts import build_system_prompt

OnEvent = Callable[[str, dict], None]

_FLUSH_CHARS = 40
_FLUSH_SECONDS = 0.15

_DO_IT_NOW = (
    "Don't describe what you are going to do — do it now with a tool call. "
    "If no tool you have can do it, say so plainly in one sentence."
)
# "let me / I will / I'll / I am going to … <action>" with no tool call: the
# model announced a step instead of taking it.
_ANNOUNCEMENT = re.compile(
    r"\b(let me|i will|i'll|i am going to|i'm going to|i need to|i'll now)\b"
    r"[^.?!]{0,80}\b(load|use|call|check|search|look|fetch|open|find|retrieve|"
    r"query|get|list|pull)\b",
    re.IGNORECASE,
)


def writable_apps(ctx, permitted) -> set[str]:
    """Apps where this user can write through the assistant: a permitted
    mutating tool of the app's own, or a record type they may create or
    update through the generic tools."""
    from ..tools import auto_writes
    from ..tools.entities import _ENTITIES, user_operations

    apps = {spec.app for spec in permitted if spec.mutating}
    descriptors = [*_ENTITIES.values(), *auto_writes.auto_descriptors().values()]
    for descriptor in descriptors:
        if user_operations(ctx, descriptor):
            apps.add(descriptor.module)
    return apps


def announces_an_action(text: str) -> bool:
    """A short reply that only says what the model will do next."""
    return len(text) <= 600 and bool(_ANNOUNCEMENT.search(text))


def tool_status(name: str, arguments: dict) -> dict:
    """What a step is, for the progress line: the tool and the few routing
    arguments that name it in words (module, record type, search text) —
    never record payloads."""
    status: dict = {"tool": name}
    for key in ("module", "entity", "record_type", "report", "kind"):
        value = arguments.get(key) if isinstance(arguments, dict) else None
        if isinstance(value, str) and value:
            status[key] = value[:64]
    for key in ("q", "query"):
        value = arguments.get(key) if isinstance(arguments, dict) else None
        if isinstance(value, str) and value:
            status["q"] = value[:60]
            break
    return status


_STEP_LIMIT_TEXT = (
    "I hit my step limit before finishing. Here is what I have so far — "
    "ask me to continue for the rest."
)


@dataclass(frozen=True)
class PendingProposal:
    """A mutating tool call paused for approval — everything run_turn needs to
    persist the AIPendingAction. Arguments are the VALIDATED json-mode dump,
    frozen here; the preview came from the tool's deterministic previewer."""

    tool_name: str
    tool_call_id: str
    arguments: dict
    preview: str
    # Frozen fingerprint of the record an auto-catalog update targets.
    target_fingerprint: str | None = None


@dataclass
class TurnResult:
    final_text: str = ""
    new_messages: list[ChatMessage] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    provider: str = ""
    model: str = ""
    pending: PendingProposal | None = None
    # The conversation's active apps after this turn — the caller persists it.
    active_apps: list[str] = field(default_factory=list)


class _DeltaBatcher:
    def __init__(self, on_event: OnEvent):
        self._on_event = on_event
        self._buffer: list[str] = []
        self._chars = 0
        self._last_flush = time.monotonic()

    def add(self, text: str) -> None:
        self._buffer.append(text)
        self._chars += len(text)
        now = time.monotonic()
        if self._chars >= _FLUSH_CHARS or now - self._last_flush >= _FLUSH_SECONDS:
            self.flush()

    def flush(self) -> None:
        if not self._buffer:
            return
        self._on_event("token", {"delta": "".join(self._buffer)})
        self._buffer.clear()
        self._chars = 0
        self._last_flush = time.monotonic()


def _rescue_text_tool_call(
    result: CompletionResult, known: set[str]
) -> ToolCall | None:
    """Opportunistic ladder rung: a model without native tool calling that was
    still asked to use tools sometimes answers with a bare JSON object like
    {"tool": ..., "arguments": {...}}. If the whole answer is that shape and
    names a real tool, treat it as the call it meant. Plain prose never
    matches — extract_json_object returns None."""
    if result.tool_calls or not result.text:
        return None
    parsed = extract_json_object(result.text)
    if not parsed:
        return None
    name = parsed.get("tool") or parsed.get("name")
    if name not in known:
        return None
    arguments = parsed.get("arguments") or parsed.get("parameters") or {}
    if not isinstance(arguments, dict):
        return None
    return ToolCall(name=name, arguments=arguments)


async def run_agent(
    db: Session,
    ctx: ToolContext,
    *,
    history: list[ChatMessage],
    provider_override: str | None = None,
    on_event: OnEvent,
    active_apps: list[str] | None = None,
    page_path: str | None = None,
) -> TurnResult:
    """``history`` already ends with the new user message (or, on resume, with
    the paused call's result). ``page_path`` is the browser path the user
    asked from, if any (``page_context``). Returns the messages created THIS
    turn and the resulting ``active_apps``, for the caller to persist."""
    # The loop owns the active-app list for the duration of the run: a fresh
    # copy on a derived context, mutated in place by open_app / warm-start.
    ctx = replace(ctx, active_apps=list(active_apps or []))
    turn = TurnResult(active_apps=ctx.active_apps)

    from ..access import denied_areas, mentioned, read_only_mentions
    from ..page_context import page_prompt, resolve_page
    from ..services import memories_for_prompt

    permitted = build_registry(ctx)
    staged = is_staged(ctx, permitted)
    last_user = next((m for m in reversed(history) if m.role == "user"), None)
    page = resolve_page(ctx, page_path)
    if staged:
        if last_user is not None and last_user.content:
            seeded = warm_start_apps(ctx, permitted, last_user.content)
            if seeded:
                logger.info("ai_assistant: warm-started apps %s", seeded)
        # The page's own area is the likeliest subject of "this record".
        if page is not None and page.module in permitted_apps(permitted):
            activate_app(ctx, permitted, page.module)
    denied = denied_areas(ctx)
    read_only = read_only_mentions(
        ctx,
        last_user.content if last_user is not None else "",
        writable_apps(ctx, permitted),
    )
    mentioned_denied = (
        mentioned(denied, last_user.content)
        if denied and last_user is not None and last_user.content
        else []
    )

    # Whether the generic mutation trio is exposed is permission-stable for
    # the whole turn, so the prompt rules are decided once up front.
    generic_writes = any(
        spec.name == "create_record" for spec in exposed_registry(ctx, permitted)
    )
    # The prompt's coverage line is rendered from the areas the user actually
    # holds tools for — never a hardcoded module list that goes stale — plus
    # every module they can read only through the generic auto-catalog tools
    # (none for a user fully covered by modules' own tools: unchanged prompt).
    from ..tools.auto import catalog_only_modules, module_label
    from ..tools.discovery import APP_META

    app_labels = [APP_META[app].label for app in permitted_apps(permitted)]
    app_labels += [f"{module_label(m)} ({m.module})" for m in catalog_only_modules(ctx)]
    messages = [
        ChatMessage(
            role="system",
            content=build_system_prompt(
                db,
                ctx,
                app_labels=app_labels,
                staged=staged,
                generic_writes=generic_writes,
                denied_labels=[area.label for area in denied],
                mentioned_denied=[area.label for area in mentioned_denied],
                read_only_mentioned=[area.label for area in read_only],
                page_text=page_prompt(page),
                memories=memories_for_prompt(db, user_id=ctx.user_id),
            ),
        )
    ]
    messages += history
    chain = resolve_chain(provider_override)
    nudged = False

    for _iteration in range(config.AI_MAX_ITERATIONS):
        # Rebuilt each iteration: an open_app call in this iteration changes
        # what the next one sees. Below the threshold this is the constant
        # full permitted set (v1 behaviour).
        exposed = exposed_registry(ctx, permitted)
        definitions = [spec.definition() for spec in exposed]
        known_names = {spec.name for spec in exposed}
        # Parallel calls alongside a mutating one complicate the pause/resume
        # pairing, so when any mutating tool is EXPOSED, ask providers not to
        # parallelize. The synthetic-result backstop below covers providers
        # that ignore the hint.
        any_mutating = any(spec.mutating for spec in exposed)

        window = fit_budget(messages)
        batcher = _DeltaBatcher(on_event)
        result: CompletionResult | None = None
        async for event in stream_with_fallback(
            chain,
            window,
            tools=definitions or None,
            max_tokens=config.AI_MAX_TOKENS,
            temperature=config.AI_TEMPERATURE,
            disable_parallel_tools=any_mutating,
        ):
            if isinstance(event, TextDelta):
                batcher.add(event.text)
            elif isinstance(event, ToolCallStart):
                on_event("tool_started", {"tool": event.name})
            elif isinstance(event, StreamDone):
                result = event.result
        batcher.flush()
        if result is None:  # a provider bug, not a normal path
            raise RuntimeError("stream ended without a result")

        turn.usage += result.usage
        turn.provider, turn.model = result.provider, result.model

        rescued = _rescue_text_tool_call(result, known_names)
        if rescued is not None:
            logger.info(
                "ai_assistant: rescued text-protocol tool call %s", rescued.name
            )
            on_event("tool_started", {"tool": rescued.name})
            result = result.model_copy(update={"tool_calls": [rescued], "text": ""})

        text = result.text
        if result.tool_calls:
            # Narration before a tool call ("let me look that up…") is never
            # kept: the user sees each step as a progress line instead
            # (tool_status), and the browser drops the streamed narration.
            text = ""
        elif (
            text
            and not nudged
            and _iteration < config.AI_MAX_ITERATIONS - 1
            and announces_an_action(text)
        ):
            # The model said what it would do ("let me load the tools") and
            # stopped. Ask it, once, to do it — the announcement is dropped,
            # never shown as the answer.
            nudged = True
            on_event("narration_dropped", {})
            messages.append(ChatMessage(role="assistant", content=text))
            messages.append(ChatMessage(role="user", content=_DO_IT_NOW))
            continue
        if text and is_off_language(text):
            if result.tool_calls:
                text = ""
            else:
                rewritten = await rewrite_in_language(chain, text)
                if rewritten is not None and rewritten.text.strip():
                    turn.usage += rewritten.usage
                    if is_off_language(rewritten.text):
                        logger.warning(
                            "ai_assistant: reply still off-language after rewrite"
                        )
                    text = rewritten.text
                    logger.info("ai_assistant: rewrote an off-language reply")

        assistant = ChatMessage(
            role="assistant", content=text, tool_calls=result.tool_calls
        )
        messages.append(assistant)
        turn.new_messages.append(assistant)

        if not result.tool_calls:
            turn.final_text = text
            return turn

        for position, call in enumerate(result.tool_calls):
            on_event("tool_status", tool_status(call.name, call.arguments))
            outcome = execute_tool(db, ctx, name=call.name, arguments=call.arguments)
            on_event(
                "tool_result",
                {"tool": call.name, "status": outcome.status},
            )
            if outcome.status == "pending":
                # Pause the turn for approval. The paused call gets NO tool
                # message yet — resolve_pending_action persists its real (or
                # declined) result before any later completion runs. Any calls
                # the model made AFTER the paused one are not executed; they
                # get synthetic results so the transcript never carries an
                # unpaired tool_use.
                turn.pending = PendingProposal(
                    tool_name=call.name,
                    tool_call_id=call.id,
                    arguments=outcome.pending_arguments or {},
                    preview=outcome.content,
                    target_fingerprint=outcome.target_fingerprint,
                )
                for skipped in result.tool_calls[position + 1 :]:
                    turn.new_messages.append(
                        ChatMessage(
                            role="tool",
                            content=(
                                "Not executed — another action in this turn is "
                                "awaiting user approval. Call again afterwards "
                                "if still needed."
                            ),
                            tool_call_id=skipped.id,
                            tool_name=skipped.name,
                            is_error=True,
                        )
                    )
                return turn
            tool_message = ChatMessage(
                role="tool",
                content=outcome.content,
                tool_call_id=call.id,
                tool_name=call.name,
                is_error=outcome.is_error,
            )
            messages.append(tool_message)
            turn.new_messages.append(tool_message)

    # Step limit reached with tools still being called.
    closing = ChatMessage(role="assistant", content=_STEP_LIMIT_TEXT)
    turn.new_messages.append(closing)
    turn.final_text = _STEP_LIMIT_TEXT
    return turn
