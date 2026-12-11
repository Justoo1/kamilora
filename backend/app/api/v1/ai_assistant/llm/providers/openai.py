"""OpenAI provider — Chat Completions.

Wire quirks handled here:
- ``function.arguments`` is a JSON STRING both directions — dumped on the way
  out, parsed on the way in (with a tolerant fallback, since this is the one
  place a model-generated string crosses a JSON boundary).
- Tool results are one ``role:"tool"`` message PER call (the opposite of
  Anthropic's merge-into-one) — which is exactly our normalized shape already.
- Streaming deltas carry tool-call fragments keyed by ``index``; id/name arrive
  on the first fragment, arguments dribble in as string pieces.
- ``stream_options.include_usage`` puts usage in a final chunk with no choices.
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
    new_call_id,
)
from .registry import register

_FINISH_REASONS: dict[str, StopReason] = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "length": "max_tokens",
    "content_filter": "refusal",
}


def _parse_arguments(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {"_raw": parsed}
    except ValueError:
        return {"_raw": raw}


def _to_wire(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    wire: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "assistant" and m.tool_calls:
            wire.append(
                {
                    "role": "assistant",
                    "content": m.content or None,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {
                                "name": c.name,
                                "arguments": json.dumps(c.arguments),
                            },
                        }
                        for c in m.tool_calls
                    ],
                }
            )
        elif m.role == "tool":
            wire.append(
                {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content}
            )
        else:
            wire.append({"role": m.role, "content": m.content})
    return wire


@register
class OpenAIProvider(LLMProvider):
    name: ClassVar[str] = "openai"

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        super().__init__(transport=transport)
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model

    @classmethod
    def from_config(
        cls, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> "OpenAIProvider":
        if not config.OPENAI_API_KEY:
            raise ProviderNotConfigured("OPENAI_API_KEY is not set")
        return cls(
            config.OPENAI_API_KEY,
            config.OPENAI_BASE_URL,
            config.OPENAI_MODEL,
            transport=transport,
        )

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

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
        payload: dict[str, Any] = {
            "model": model or self._model,
            "messages": _to_wire(messages),
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if temperature is not None:
            payload["temperature"] = temperature
        if tools:
            payload["tools"] = [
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
            if disable_parallel_tools:
                payload["parallel_tool_calls"] = False
        if stream:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        return payload

    def _parse_result(
        self, data: dict[str, Any], model: str | None
    ) -> CompletionResult:
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls = [
            ToolCall(
                id=entry.get("id") or new_call_id(),
                name=(entry.get("function") or {}).get("name") or "",
                arguments=_parse_arguments(
                    (entry.get("function") or {}).get("arguments") or "{}"
                ),
            )
            for entry in message.get("tool_calls") or []
        ]
        usage = data.get("usage") or {}
        return CompletionResult(
            text=message.get("content") or "",
            tool_calls=tool_calls,
            usage=Usage(
                input_tokens=usage.get("prompt_tokens") or 0,
                output_tokens=usage.get("completion_tokens") or 0,
            ),
            stop_reason=_FINISH_REASONS.get(
                choice.get("finish_reason") or "", "end_turn"
            ),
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
        json_schema: dict[str, Any] | None = None,  # noqa: ARG002 — unused for now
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
                f"{self._base_url}/v1/chat/completions",
                json=payload,
                headers=self._headers,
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
        # Tool-call fragments accumulate per `index`.
        pending: dict[int, dict[str, Any]] = {}
        usage = Usage()
        stop_reason = "end_turn"
        final_model = model or self._model

        def _finish_pending() -> list[ToolCall]:
            calls = []
            for index in sorted(pending):
                entry = pending[index]
                calls.append(
                    ToolCall(
                        id=entry["id"],
                        name=entry["name"],
                        arguments=_parse_arguments("".join(entry["fragments"])),
                    )
                )
            return calls

        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/v1/chat/completions",
                json=payload,
                headers=self._headers,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    chunk = json.loads(raw)
                    final_model = chunk.get("model") or final_model
                    if chunk.get("usage"):
                        usage = Usage(
                            input_tokens=chunk["usage"].get("prompt_tokens") or 0,
                            output_tokens=chunk["usage"].get("completion_tokens") or 0,
                        )
                    choice = (
                        (chunk.get("choices") or [{}])[0]
                        if chunk.get("choices")
                        else {}
                    )
                    if choice.get("finish_reason"):
                        stop_reason = _FINISH_REASONS.get(
                            choice["finish_reason"], "end_turn"
                        )
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        text_parts.append(delta["content"])
                        yield TextDelta(text=delta["content"])
                    for fragment in delta.get("tool_calls") or []:
                        index = fragment.get("index", 0)
                        function = fragment.get("function") or {}
                        if index not in pending:
                            call_id = fragment.get("id") or new_call_id()
                            pending[index] = {
                                "id": call_id,
                                "name": function.get("name") or "",
                                "fragments": [],
                            }
                            yield ToolCallStart(id=call_id, name=pending[index]["name"])
                        if function.get("name") and not pending[index]["name"]:
                            pending[index]["name"] = function["name"]
                        if function.get("arguments"):
                            pending[index]["fragments"].append(function["arguments"])
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise classify_http_error(exc) from exc
        except ValueError as exc:
            raise LLMError(f"malformed SSE from OpenAI: {exc}") from exc

        tool_calls = _finish_pending()
        for call in tool_calls:
            yield ToolCallEnd(tool_call=call)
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
        """GET /v1/models is free and authenticated."""
        try:
            response = await self._client.get(
                f"{self._base_url}/v1/models", headers=self._headers
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            return ProviderCapabilities(
                reachable=False, supports_tools=False, detail=str(exc)
            )
        return ProviderCapabilities(
            reachable=True, supports_tools=True, detail=f"model={self._model}"
        )
