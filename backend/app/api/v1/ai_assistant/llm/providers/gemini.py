"""Gemini provider — ``generateContent`` / ``streamGenerateContent?alt=sse``.

Wire quirks handled here:
- Roles are ``user``/``model`` only; the system prompt is a top-level
  ``systemInstruction``.
- Tool calls are ``functionCall`` parts with NO id (ours are synthesized on
  parse, dropped on emit); results are ``functionResponse`` parts correlated
  by NAME, their ``response`` MUST be an object, and a turn's parallel results
  must ride in ONE user content in call order (consecutive results merged).
- Tool parameter schemas go through ``gemini_scrub`` — Gemini accepts only an
  OpenAPI-flavored subset (no additionalProperties, few string formats).
- Streaming is SSE where every event is a full response chunk; functionCalls
  arrive whole.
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
from ..schema_compat import gemini_scrub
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

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

_FINISH_REASONS: dict[str, StopReason] = {
    "STOP": "end_turn",
    "MAX_TOKENS": "max_tokens",
    "SAFETY": "refusal",
    "PROHIBITED_CONTENT": "refusal",
    "RECITATION": "refusal",
}


def _response_object(content: str) -> dict[str, Any]:
    """functionResponse.response must be an OBJECT. Our tool results are JSON
    text (usually an object already); anything else is wrapped."""
    try:
        parsed = json.loads(content)
    except ValueError:
        parsed = content
    return parsed if isinstance(parsed, dict) else {"result": parsed}


def _to_wire(messages: list[ChatMessage]) -> tuple[dict | None, list[dict[str, Any]]]:
    system_parts = [m.content for m in messages if m.role == "system"]
    system = {"parts": [{"text": "\n\n".join(system_parts)}]} if system_parts else None
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "assistant":
            parts: list[dict[str, Any]] = []
            if m.content:
                parts.append({"text": m.content})
            parts += [
                {"functionCall": {"name": c.name, "args": c.arguments}}
                for c in m.tool_calls  # ids dropped — correlation is by name/order
            ]
            contents.append({"role": "model", "parts": parts or [{"text": ""}]})
        elif m.role == "tool":
            part = {
                "functionResponse": {
                    "name": m.tool_name or "",
                    "response": _response_object(m.content),
                }
            }
            # Parallel results merge into ONE user content, in call order.
            if (
                contents
                and contents[-1]["role"] == "user"
                and any("functionResponse" in p for p in contents[-1]["parts"])
            ):
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
        else:
            contents.append({"role": "user", "parts": [{"text": m.content}]})
    return system, contents


def _parse_candidate(
    data: dict[str, Any],
) -> tuple[str, list[ToolCall], StopReason]:
    candidate = (data.get("candidates") or [{}])[0]
    text_parts: list[str] = []
    tool_calls: list[ToolCall] = []
    for part in (candidate.get("content") or {}).get("parts") or []:
        if "text" in part:
            text_parts.append(part["text"])
        elif "functionCall" in part:
            call = part["functionCall"]
            tool_calls.append(
                ToolCall(name=call.get("name") or "", arguments=call.get("args") or {})
            )
    finish = _FINISH_REASONS.get(candidate.get("finishReason") or "", "end_turn")
    return "".join(text_parts), tool_calls, finish


def _parse_usage(data: dict[str, Any]) -> Usage:
    meta = data.get("usageMetadata") or {}
    return Usage(
        input_tokens=meta.get("promptTokenCount") or 0,
        output_tokens=meta.get("candidatesTokenCount") or 0,
    )


@register
class GeminiProvider(LLMProvider):
    name: ClassVar[str] = "gemini"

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
    ) -> "GeminiProvider":
        if not config.GEMINI_API_KEY:
            raise ProviderNotConfigured("GEMINI_API_KEY is not set")
        return cls(config.GEMINI_API_KEY, config.GEMINI_MODEL, transport=transport)

    @property
    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._api_key}

    def _payload(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None,
        max_tokens: int | None,
        temperature: float | None,
    ) -> dict[str, Any]:
        system, contents = _to_wire(messages)
        payload: dict[str, Any] = {"contents": contents}
        if system:
            payload["systemInstruction"] = system
        generation: dict[str, Any] = {}
        if max_tokens is not None:
            generation["maxOutputTokens"] = max_tokens
        if temperature is not None:
            generation["temperature"] = temperature
        if generation:
            payload["generationConfig"] = generation
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parameters": gemini_scrub(t.parameters),
                        }
                        for t in tools
                    ]
                }
            ]
        return payload

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        json_schema: dict[str, Any] | None = None,  # noqa: ARG002 — unused for now
        disable_parallel_tools: bool = False,  # noqa: ARG002 — no Gemini knob
    ) -> CompletionResult:
        payload = self._payload(
            messages, tools=tools, max_tokens=max_tokens, temperature=temperature
        )
        used_model = model or self._model
        try:
            response = await self._client.post(
                f"{_BASE_URL}/models/{used_model}:generateContent",
                json=payload,
                headers=self._headers,
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise classify_http_error(exc) from exc
        data = response.json()
        text, tool_calls, finish = _parse_candidate(data)
        return CompletionResult(
            text=text,
            tool_calls=tool_calls,
            usage=_parse_usage(data),
            stop_reason="tool_use" if tool_calls else finish,
            provider=self.name,
            model=data.get("modelVersion") or used_model,
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        disable_parallel_tools: bool = False,  # noqa: ARG002 — no Gemini knob
    ) -> AsyncIterator[StreamEvent]:
        payload = self._payload(
            messages, tools=tools, max_tokens=max_tokens, temperature=temperature
        )
        used_model = model or self._model
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        usage = Usage()
        finish = "end_turn"
        try:
            async with self._client.stream(
                "POST",
                f"{_BASE_URL}/models/{used_model}:streamGenerateContent?alt=sse",
                json=payload,
                headers=self._headers,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    chunk = json.loads(line[5:].strip())
                    text, calls, chunk_finish = _parse_candidate(chunk)
                    if text:
                        text_parts.append(text)
                        yield TextDelta(text=text)
                    for call in calls:  # arrive whole, never fragmented
                        tool_calls.append(call)
                        yield ToolCallStart(id=call.id, name=call.name)
                        yield ToolCallEnd(tool_call=call)
                    if (chunk.get("candidates") or [{}])[0].get("finishReason"):
                        finish = chunk_finish
                    if chunk.get("usageMetadata"):
                        usage = _parse_usage(chunk)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise classify_http_error(exc) from exc
        except ValueError as exc:
            raise LLMError(f"malformed SSE from Gemini: {exc}") from exc

        yield StreamDone(
            result=CompletionResult(
                text="".join(text_parts),
                tool_calls=tool_calls,
                usage=usage,
                stop_reason="tool_use" if tool_calls else finish,
                provider=self.name,
                model=used_model,
            )
        )

    async def probe(self) -> ProviderCapabilities:
        """GET /v1beta/models is free and authenticated."""
        try:
            response = await self._client.get(
                f"{_BASE_URL}/models?pageSize=1", headers=self._headers
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            return ProviderCapabilities(
                reachable=False, supports_tools=False, detail=str(exc)
            )
        return ProviderCapabilities(
            reachable=True, supports_tools=True, detail=f"model={self._model}"
        )
