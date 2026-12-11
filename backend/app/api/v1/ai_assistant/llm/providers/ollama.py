"""Ollama provider — native ``/api/chat``, deliberately not the OpenAI shim.

Native buys three things the compat layer doesn't expose: ``format`` accepts a
full JSON schema (constrained decoding, the ladder's rung b), ``/api/show``
reports a ``capabilities`` list (the tools probe), and ``options.num_ctx`` —
which matters because Ollama's default context is small enough to silently
truncate an agent transcript mid-conversation.

Wire quirks handled here:
- ``arguments`` is already a dict both directions — but tool calls carry NO id.
  Parsing synthesizes ``call_<hex>`` ids (ToolCall's default factory); emitting
  drops ours again. Correlation at the wire is positional, so tool-result
  messages must be emitted in the same order as the preceding assistant's
  calls — the loop guarantees that ordering in the normalized history.
- Streaming is NDJSON lines, not SSE; tool calls arrive whole in one chunk.
- ``done_reason`` is ``stop`` for BOTH "finished text" and "wants tools" —
  tool_use is inferred from the presence of tool calls.
"""

import json
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import httpx

from core.config import config

from ..base import (
    LLMError,
    LLMProvider,
    ProviderCapabilities,
    ProviderNotConfigured,
    classify_http_error,
)
from ..types import (
    ChatMessage,
    CompletionResult,
    StreamDone,
    StreamEvent,
    TextDelta,
    ToolCall,
    ToolCallEnd,
    ToolCallStart,
    ToolDefinition,
    Usage,
)
from .registry import register


def _to_wire_messages(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    wire: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "assistant" and m.tool_calls:
            wire.append(
                {
                    "role": "assistant",
                    "content": m.content,
                    "tool_calls": [
                        {"function": {"name": c.name, "arguments": c.arguments}}
                        for c in m.tool_calls
                    ],
                }
            )
        else:
            wire.append({"role": m.role, "content": m.content})
    return wire


def _to_wire_tools(tools: list[ToolDefinition] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            },
        }
        for t in tools
    ]


def _parse_tool_calls(message: dict[str, Any]) -> list[ToolCall]:
    calls = []
    for entry in message.get("tool_calls") or []:
        function = entry.get("function") or {}
        arguments = function.get("arguments") or {}
        if isinstance(arguments, str):  # some models emit a JSON string anyway
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {"_raw": arguments}
        calls.append(ToolCall(name=function.get("name", ""), arguments=arguments))
    return calls


@register
class OllamaProvider(LLMProvider):
    name: ClassVar[str] = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        super().__init__(transport=transport)
        self._base_url = base_url.rstrip("/")
        self._model = model
        # Plain Ollama ignores auth; these are for a remote instance behind an
        # authenticating reverse proxy and/or Cloudflare Access (Ollama itself
        # has none). All request paths share this dict.
        self._headers: dict[str, str] = {}
        if config.OLLAMA_API_KEY:
            self._headers["Authorization"] = f"Bearer {config.OLLAMA_API_KEY}"
        if config.OLLAMA_CF_ACCESS_CLIENT_ID and config.OLLAMA_CF_ACCESS_CLIENT_SECRET:
            self._headers["CF-Access-Client-Id"] = config.OLLAMA_CF_ACCESS_CLIENT_ID
            self._headers["CF-Access-Client-Secret"] = (
                config.OLLAMA_CF_ACCESS_CLIENT_SECRET
            )

    @classmethod
    def from_config(
        cls, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> "OllamaProvider":
        if not config.OLLAMA_BASE_URL:
            raise ProviderNotConfigured("OLLAMA_BASE_URL is not set")
        return cls(config.OLLAMA_BASE_URL, config.OLLAMA_MODEL, transport=transport)

    def _payload(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None,
        model: str | None,
        temperature: float | None,
        json_schema: dict[str, Any] | None,
        stream: bool,
    ) -> dict[str, Any]:
        # keep_alive is a Go duration string ("10m") OR a bare number
        # (-1 = resident, 0 = unload now) — a numeric STRING is a 400.
        keep_alive: Any = config.OLLAMA_KEEP_ALIVE
        if keep_alive.lstrip("-").isdigit():
            keep_alive = int(keep_alive)
        payload: dict[str, Any] = {
            "model": model or self._model,
            "messages": _to_wire_messages(messages),
            "stream": stream,
            "keep_alive": keep_alive,
            "options": {"num_ctx": config.OLLAMA_NUM_CTX},
        }
        if temperature is not None:
            payload["options"]["temperature"] = temperature
        wire_tools = _to_wire_tools(tools)
        if wire_tools:
            payload["tools"] = wire_tools
        if json_schema is not None:
            payload["format"] = json_schema
        return payload

    def _parse_result(
        self, data: dict[str, Any], model: str | None
    ) -> CompletionResult:
        message = data.get("message") or {}
        tool_calls = _parse_tool_calls(message)
        done_reason = data.get("done_reason", "stop")
        if tool_calls:
            stop_reason = "tool_use"
        elif done_reason == "length":
            stop_reason = "max_tokens"
        else:
            stop_reason = "end_turn"
        return CompletionResult(
            text=message.get("content") or "",
            tool_calls=tool_calls,
            usage=Usage(
                input_tokens=data.get("prompt_eval_count") or 0,
                output_tokens=data.get("eval_count") or 0,
            ),
            stop_reason=stop_reason,
            provider=self.name,
            model=data.get("model") or model or self._model,
        )

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,  # noqa: ARG002 — Ollama has no cap param
        temperature: float | None = None,
        json_schema: dict[str, Any] | None = None,
        disable_parallel_tools: bool = False,  # noqa: ARG002 — no Ollama knob
    ) -> CompletionResult:
        payload = self._payload(
            messages,
            tools=tools,
            model=model,
            temperature=temperature,
            json_schema=json_schema,
            stream=False,
        )
        try:
            response = await self._client.post(
                f"{self._base_url}/api/chat", json=payload, headers=self._headers
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise classify_http_error(exc) from exc
        return self._parse_result(response.json(), model)

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,  # noqa: ARG002
        temperature: float | None = None,
        disable_parallel_tools: bool = False,  # noqa: ARG002 — no Ollama knob
    ) -> AsyncIterator[StreamEvent]:
        payload = self._payload(
            messages,
            tools=tools,
            model=model,
            temperature=temperature,
            json_schema=None,
            stream=True,
        )
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        final: dict[str, Any] = {}
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/api/chat",
                json=payload,
                headers=self._headers,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    message = chunk.get("message") or {}
                    delta = message.get("content") or ""
                    if delta:
                        text_parts.append(delta)
                        yield TextDelta(text=delta)
                    for call in _parse_tool_calls(message):
                        tool_calls.append(call)
                        yield ToolCallStart(id=call.id, name=call.name)
                        yield ToolCallEnd(tool_call=call)
                    if chunk.get("done"):
                        final = chunk
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise classify_http_error(exc) from exc
        except ValueError as exc:
            raise LLMError(f"malformed NDJSON from Ollama: {exc}") from exc

        done_reason = final.get("done_reason", "stop")
        if tool_calls:
            stop_reason = "tool_use"
        elif done_reason == "length":
            stop_reason = "max_tokens"
        else:
            stop_reason = "end_turn"
        yield StreamDone(
            result=CompletionResult(
                text="".join(text_parts),
                tool_calls=tool_calls,
                usage=Usage(
                    input_tokens=final.get("prompt_eval_count") or 0,
                    output_tokens=final.get("eval_count") or 0,
                ),
                stop_reason=stop_reason,
                provider=self.name,
                model=final.get("model") or model or self._model,
            )
        )

    async def probe(self) -> ProviderCapabilities:
        try:
            response = await self._client.post(
                f"{self._base_url}/api/show",
                json={"model": self._model},
                headers=self._headers,
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            return ProviderCapabilities(
                reachable=False, supports_tools=False, detail=str(exc)
            )
        capabilities = response.json().get("capabilities") or []
        return ProviderCapabilities(
            reachable=True,
            supports_tools="tools" in capabilities,
            detail=f"model={self._model}",
        )
