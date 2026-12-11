"""Provider interface (Strategy) + the shared error taxonomy.

The retryable/non-retryable split mirrors environmental's VendorError: it is
what the fallback chain keys on. ``ProviderNotConfigured`` is its own class so
the chain can skip an unconfigured provider without counting it as a failure
worth logging loudly.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel

from core.config import config

from .types import ChatMessage, CompletionResult, StreamEvent, ToolDefinition


class LLMError(Exception):
    def __init__(
        self, message: str, *, retryable: bool = False, status: int | None = None
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status = status


class ProviderNotConfigured(LLMError):
    """Missing key/URL — skipped by the fallback chain, never retried."""

    def __init__(self, message: str):
        super().__init__(message, retryable=False)


class AllProvidersFailed(LLMError):
    def __init__(self, errors: list[tuple[str, Exception]]):
        detail = "; ".join(f"{name}: {exc}" for name, exc in errors)
        super().__init__(f"All providers failed — {detail}", retryable=False)
        self.errors = errors


class ProviderCapabilities(BaseModel):
    reachable: bool
    supports_tools: bool
    detail: str = ""


def classify_http_error(exc: Exception) -> LLMError:
    """Map transport/HTTP failures onto the retryable split the chain keys on."""
    if isinstance(exc, httpx.TransportError):
        # str(ReadTimeout) and friends are EMPTY — a bare "transport error:"
        # once cost a morning of debugging, so always name the type.
        detail = str(exc) or type(exc).__name__
        return LLMError(f"transport error: {detail}", retryable=True)
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        retryable = code in (408, 429) or code >= 500
        try:
            body = exc.response.text[:300]
        except httpx.ResponseNotRead:
            # Streaming responses raise on .text before aread() — the status
            # code is the useful part; don't let the classifier itself crash.
            body = "(streaming response body unavailable)"
        return LLMError(f"HTTP {code}: {body}", retryable=retryable, status=code)
    return LLMError(str(exc), retryable=False)


class LLMProvider(ABC):
    name: ClassVar[str]

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        # transport injection is the test seam (httpx.MockTransport) — the same
        # pattern environmental's vendor client uses.
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(config.AI_REQUEST_TIMEOUT_SECONDS, connect=10.0),
        )

    @classmethod
    @abstractmethod
    def from_config(
        cls, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> "LLMProvider":
        """Build from core.config, raising ProviderNotConfigured when unset."""

    @abstractmethod
    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        json_schema: dict[str, Any] | None = None,
        disable_parallel_tools: bool = False,
    ) -> CompletionResult: ...

    @abstractmethod
    def stream(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        disable_parallel_tools: bool = False,
    ) -> AsyncIterator[StreamEvent]: ...

    async def probe(self) -> ProviderCapabilities:
        """Cheap capability check for /providers. Default: configured means
        assumed capable — concrete providers override where a real probe
        exists (Ollama's /api/show)."""
        return ProviderCapabilities(reachable=True, supports_tools=True)

    async def aclose(self) -> None:
        await self._client.aclose()
