"""Anthropic provider — Messages API.

Wire quirks handled here:
- The system prompt is a TOP-LEVEL ``system`` string, not a message.
- ``max_tokens`` is required on every request.
- Tool calls are ``tool_use`` content blocks with REAL ids and dict ``input``;
  results go back as ``tool_result`` blocks inside a USER message — and when a
  turn made parallel calls, ALL of its results must land in ONE user message
  (consecutive results are merged below; splitting them 400s).
- Streaming is SSE: ``content_block_start``/``content_block_delta``/
  ``content_block_stop`` per block, ``input_json_delta`` fragments accumulated
  per block index, final ``message_delta`` carrying stop_reason + output usage.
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
    StopReason,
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

_API_VERSION = "2023-06-01"
_BASE_URL = "https://api.anthropic.com"

_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
    "stop_sequence": "end_turn",
}


def _to_wire(
    messages: list[ChatMessage],
) -> tuple[str, list[dict[str, Any]]]:
    system_parts = [m.content for m in messages if m.role == "system"]
    wire: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "assistant":
            blocks: list[dict[str, Any]] = []
            if m.content:
                blocks.append({"type": "text", "text": m.content})
            blocks += [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                for c in m.tool_calls
            ]
            wire.append({"role": "assistant", "content": blocks or m.content})
        elif m.role == "tool":
            block: dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": m.tool_call_id,
                "content": m.content,
            }
            if m.is_error:
                block["is_error"] = True
            # Merge consecutive results into ONE user message — parallel calls'
            # results split across messages are a 400.
            if (
                wire
                and wire[-1]["role"] == "user"
                and isinstance(wire[-1]["content"], list)
            ):
                wire[-1]["content"].append(block)
            else:
                wire.append({"role": "user", "content": [block]})
        else:
            wire.append({"role": "user", "content": m.content})
    return "\n\n".join(system_parts), wire


def _to_wire_tools(tools: list[ToolDefinition] | None) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "input_schema": t.parameters}
        for t in (tools or [])
    ]


@register
class AnthropicProvider(LLMProvider):
    name: ClassVar[str] = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        super().__init__(transport=transport)
        self._api_key = api_key
        self._model = model

    @classmethod
    def from_config(
        cls, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> "AnthropicProvider":
        if not config.ANTHROPIC_API_KEY:
            raise ProviderNotConfigured("ANTHROPIC_API_KEY is not set")
        return cls(
            config.ANTHROPIC_API_KEY, config.ANTHROPIC_MODEL, transport=transport
        )

    @property
    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self._api_key, "anthropic-version": _API_VERSION}

    def _payload(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None,
        model: str | None,
        max_tokens: int | None,
        temperature: float | None,
        disable_parallel_tools: bool,
        stream: bool,
    ) -> dict[str, Any]:
        system, wire = _to_wire(messages)
        payload: dict[str, Any] = {
            "model": model or self._model,
            "max_tokens": max_tokens or config.AI_MAX_TOKENS,  # required
            "messages": wire,
        }
        if system:
            payload["system"] = system
        if temperature is not None:
            payload["temperature"] = temperature
        if tools:
            payload["tools"] = _to_wire_tools(tools)
            if disable_parallel_tools:
                payload["tool_choice"] = {
                    "type": "auto",
                    "disable_parallel_tool_use": True,
                }
        if stream:
            payload["stream"] = True
        return payload

    def _parse_result(
        self, data: dict[str, Any], model: str | None
    ) -> CompletionResult:
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text") or "")
            elif block.get("type") == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block["id"],
                        name=block["name"],
                        arguments=block.get("input") or {},
                    )
                )
        usage = data.get("usage") or {}
        return CompletionResult(
            text="".join(text_parts),
            tool_calls=tool_calls,
            usage=Usage(
                input_tokens=usage.get("input_tokens") or 0,
                output_tokens=usage.get("output_tokens") or 0,
            ),
            stop_reason=_STOP_REASONS.get(data.get("stop_reason") or "", "end_turn"),
            provider=self.name,
            model=data.get("model") or model or self._model,
        )

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        json_schema: dict[str, Any] | None = None,  # noqa: ARG002 — no native knob
        disable_parallel_tools: bool = False,
    ) -> CompletionResult:
        payload = self._payload(
            messages,
            tools=tools,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            disable_parallel_tools=disable_parallel_tools,
            stream=False,
        )
        try:
            response = await self._client.post(
                f"{_BASE_URL}/v1/messages", json=payload, headers=self._headers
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
        max_tokens: int | None = None,
        temperature: float | None = None,
        disable_parallel_tools: bool = False,
    ) -> AsyncIterator[StreamEvent]:
        payload = self._payload(
            messages,
            tools=tools,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            disable_parallel_tools=disable_parallel_tools,
            stream=True,
        )
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        # Accumulators keyed by content-block index: tool_use blocks stream
        # their arguments as partial-JSON fragments.
        pending: dict[int, dict[str, Any]] = {}
        usage = Usage()
        stop_reason = "end_turn"
        final_model = model or self._model
        try:
            async with self._client.stream(
                "POST", f"{_BASE_URL}/v1/messages", json=payload, headers=self._headers
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = json.loads(line[5:].strip())
                    kind = data.get("type")
                    if kind == "message_start":
                        msg = data.get("message") or {}
                        final_model = msg.get("model") or final_model
                        usage.input_tokens = (msg.get("usage") or {}).get(
                            "input_tokens"
                        ) or 0
                    elif kind == "content_block_start":
                        block = data.get("content_block") or {}
                        if block.get("type") == "tool_use":
                            index = data.get("index", 0)
                            pending[index] = {
                                "id": block["id"],
                                "name": block["name"],
                                "fragments": [],
                            }
                            yield ToolCallStart(id=block["id"], name=block["name"])
                    elif kind == "content_block_delta":
                        delta = data.get("delta") or {}
                        if delta.get("type") == "text_delta":
                            text = delta.get("text") or ""
                            text_parts.append(text)
                            yield TextDelta(text=text)
                        elif delta.get("type") == "input_json_delta":
                            index = data.get("index", 0)
                            if index in pending:
                                pending[index]["fragments"].append(
                                    delta.get("partial_json") or ""
                                )
                    elif kind == "content_block_stop":
                        index = data.get("index", 0)
                        entry = pending.pop(index, None)
                        if entry is not None:
                            raw = "".join(entry["fragments"])
                            call = ToolCall(
                                id=entry["id"],
                                name=entry["name"],
                                arguments=json.loads(raw) if raw.strip() else {},
                            )
                            tool_calls.append(call)
                            yield ToolCallEnd(tool_call=call)
                    elif kind == "message_delta":
                        delta = data.get("delta") or {}
                        if delta.get("stop_reason"):
                            stop_reason = _STOP_REASONS.get(
                                delta["stop_reason"], "end_turn"
                            )
                        usage.output_tokens = (data.get("usage") or {}).get(
                            "output_tokens"
                        ) or usage.output_tokens
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise classify_http_error(exc) from exc
        except ValueError as exc:
            raise LLMError(f"malformed SSE from Anthropic: {exc}") from exc

        yield StreamDone(
            result=CompletionResult(
                text="".join(text_parts),
                tool_calls=tool_calls,
                usage=usage,
                stop_reason="tool_use" if tool_calls else stop_reason,
                provider=self.name,
                model=final_model,
            )
        )

    async def probe(self) -> ProviderCapabilities:
        """GET /v1/models is free and authenticated — proves key + reachability."""
        try:
            response = await self._client.get(
                f"{_BASE_URL}/v1/models?limit=1", headers=self._headers
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            return ProviderCapabilities(
                reachable=False, supports_tools=False, detail=str(exc)
            )
        return ProviderCapabilities(
            reachable=True, supports_tools=True, detail=f"model={self._model}"
        )
