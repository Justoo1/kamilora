"""Provider construction (Factory) and the cross-provider fallback chain.

Switching is three-layered, and this module is where the layers meet:
- env default: ``config.AI_PROVIDER``
- runtime override: a conversation's pinned provider — an override PINS a
  single provider, deliberately disabling silent cross-provider fallback when
  the user chose one on purpose
- automatic fallback: ``config.AI_PROVIDER_FALLBACKS``, tried in order

Only completions ride the chain. They are pure reads, so retrying one on the
next provider is always safe; a tool execution is never retried here — a tool
failure goes back to the model as an error result instead.
"""

from collections.abc import AsyncIterator

import httpx

from core.config import config
from core.loggers import logger

from . import providers  # noqa: F401 — importing the package runs @register
from .base import AllProvidersFailed, LLMError, LLMProvider, ProviderNotConfigured
from .providers.registry import PROVIDER_CLASSES
from .types import ChatMessage, StreamDone, StreamEvent, ToolDefinition


def get_provider(
    name: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> LLMProvider:
    key = (name or config.AI_PROVIDER).strip().lower()
    cls = PROVIDER_CLASSES.get(key)
    if cls is None:
        raise ProviderNotConfigured(f"unknown or not-yet-implemented provider {key!r}")
    return cls.from_config(transport=transport)


def resolve_chain(override: str | None = None) -> list[str]:
    if override:
        return [override]
    names = [config.AI_PROVIDER] + [
        s.strip() for s in config.AI_PROVIDER_FALLBACKS.split(",") if s.strip()
    ]
    return list(dict.fromkeys(n.lower() for n in names))


async def stream_with_fallback(
    chain: list[str],
    messages: list[ChatMessage],
    *,
    tools: list[ToolDefinition] | None = None,
    max_tokens: int | None = None,
    temperature: float | None = None,
    disable_parallel_tools: bool = False,
) -> AsyncIterator[StreamEvent]:
    """Stream one completion, falling through the chain on failure.

    A provider that fails BEFORE emitting anything is silently replaced by the
    next. One that fails mid-stream is not resumed on another provider — the
    partial text already reached the user, and a different model re-answering
    from scratch underneath it would be worse than an honest error — so a
    mid-stream failure re-raises after the first emitted event.
    """
    errors: list[tuple[str, Exception]] = []
    for name in chain:
        try:
            provider = get_provider(name)
        except ProviderNotConfigured as exc:
            errors.append((name, exc))
            continue
        emitted = False
        try:
            async for event in provider.stream(
                messages,
                tools=tools,
                max_tokens=max_tokens,
                temperature=temperature,
                disable_parallel_tools=disable_parallel_tools,
            ):
                emitted = True
                yield event
                if isinstance(event, StreamDone):
                    return
            return
        except LLMError as exc:
            if emitted:
                raise
            errors.append((name, exc))
            logger.warning(
                "ai_assistant: provider %s failed, trying next: %s", name, exc
            )
        finally:
            await provider.aclose()
    raise AllProvidersFailed(errors)
