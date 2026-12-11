"""OllamaProvider wire-format tests over httpx.MockTransport — the same test
seam environmental's vendor client uses. Each test asserts BOTH directions:
the exact request body our translation emits, and the normalized result parsed
from a canned response."""

import json

import httpx
import pytest

from api.v1.ai_assistant.llm.providers.ollama import OllamaProvider
from api.v1.ai_assistant.llm.types import (
    ChatMessage,
    StreamDone,
    TextDelta,
    ToolCall,
    ToolCallEnd,
    ToolDefinition,
)

MESSAGES = [
    ChatMessage(role="system", content="be helpful"),
    ChatMessage(role="user", content="hi"),
]

TOOLS = [
    ToolDefinition(
        name="echo",
        description="echoes",
        parameters={"type": "object", "properties": {"q": {"type": "string"}}},
    )
]


def _provider(handler) -> OllamaProvider:
    return OllamaProvider(
        "http://ollama:11434", "testmodel", transport=httpx.MockTransport(handler)
    )


async def test_complete_translates_both_directions():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        captured["path"] = request.url.path
        return httpx.Response(
            200,
            json={
                "model": "testmodel",
                "message": {"role": "assistant", "content": "hello!"},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 12,
                "eval_count": 5,
            },
        )

    result = await _provider(handler).complete(MESSAGES, tools=TOOLS)

    assert captured["path"] == "/api/chat"
    assert captured["stream"] is False
    assert captured["messages"] == [
        {"role": "system", "content": "be helpful"},
        {"role": "user", "content": "hi"},
    ]
    assert captured["tools"][0]["function"]["name"] == "echo"
    # num_ctx must be pinned — Ollama's default silently truncates transcripts.
    assert captured["options"]["num_ctx"] > 0
    assert result.text == "hello!"
    assert result.stop_reason == "end_turn"
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 5
    assert result.provider == "ollama"


async def test_tool_calls_get_synthesized_ids_and_tool_use_stop():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "testmodel",
                "message": {
                    "role": "assistant",
                    "content": "",
                    # Ollama issues no id, and arguments is already a dict.
                    "tool_calls": [
                        {"function": {"name": "echo", "arguments": {"q": "hi"}}}
                    ],
                },
                "done": True,
                "done_reason": "stop",  # stop for BOTH kinds — infer from calls
            },
        )

    result = await _provider(handler).complete(MESSAGES, tools=TOOLS)
    assert result.stop_reason == "tool_use"
    assert result.tool_calls[0].name == "echo"
    assert result.tool_calls[0].arguments == {"q": "hi"}
    assert result.tool_calls[0].id.startswith("call_")


async def test_assistant_calls_and_tool_results_round_trip_positionally():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": "done"}, "done": True},
        )

    history = MESSAGES + [
        ChatMessage(
            role="assistant",
            tool_calls=[ToolCall(id="call_abc", name="echo", arguments={"q": "x"})],
        ),
        ChatMessage(
            role="tool", content='{"ok": 1}', tool_call_id="call_abc", tool_name="echo"
        ),
    ]
    await _provider(handler).complete(history)

    assistant_wire = captured["messages"][2]
    # Our synthesized id is DROPPED at the wire — correlation is positional.
    assert assistant_wire["tool_calls"] == [
        {"function": {"name": "echo", "arguments": {"q": "x"}}}
    ]
    assert captured["messages"][3] == {"role": "tool", "content": '{"ok": 1}'}


async def test_stream_parses_ndjson_and_aggregates():
    lines = [
        {"message": {"content": "Hel"}, "done": False},
        {"message": {"content": "lo"}, "done": False},
        {
            "message": {"content": ""},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 3,
            "eval_count": 2,
            "model": "testmodel",
        },
    ]
    body = "\n".join(json.dumps(line) for line in lines).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, content=body)

    events = [e async for e in _provider(handler).stream(MESSAGES)]
    deltas = [e.text for e in events if isinstance(e, TextDelta)]
    done = [e for e in events if isinstance(e, StreamDone)]
    assert deltas == ["Hel", "lo"]
    assert len(done) == 1
    assert done[0].result.text == "Hello"
    assert done[0].result.usage.output_tokens == 2


async def test_stream_tool_calls_arrive_whole():
    lines = [
        {
            "message": {
                "content": "",
                "tool_calls": [{"function": {"name": "echo", "arguments": {"q": "z"}}}],
            },
            "done": False,
        },
        {"message": {"content": ""}, "done": True, "done_reason": "stop"},
    ]
    body = "\n".join(json.dumps(line) for line in lines).encode()
    events = [
        e
        async for e in _provider(lambda r: httpx.Response(200, content=body)).stream(
            MESSAGES, tools=TOOLS
        )
    ]
    ends = [e for e in events if isinstance(e, ToolCallEnd)]
    done = [e for e in events if isinstance(e, StreamDone)][0]
    assert ends[0].tool_call.arguments == {"q": "z"}
    assert done.result.stop_reason == "tool_use"


async def test_probe_reads_capabilities():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/show"
        return httpx.Response(200, json={"capabilities": ["completion", "tools"]})

    caps = await _provider(handler).probe()
    assert caps.reachable and caps.supports_tools


async def test_probe_unreachable_is_not_an_exception():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    caps = await _provider(handler).probe()
    assert not caps.reachable and not caps.supports_tools


async def test_http_error_classification():
    from api.v1.ai_assistant.llm.base import LLMError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="overloaded")

    with pytest.raises(LLMError) as exc_info:
        await _provider(handler).complete(MESSAGES)
    assert exc_info.value.retryable

    def handler_400(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="bad request")

    with pytest.raises(LLMError) as exc_info:
        await _provider(handler_400).complete(MESSAGES)
    assert not exc_info.value.retryable


async def test_timeouts_are_named_not_blank():
    """str(httpx.ReadTimeout) is EMPTY — the classifier must name the type, or
    the UI shows 'transport error: ' and nothing else (cost a morning once)."""
    from api.v1.ai_assistant.llm.base import classify_http_error

    error = classify_http_error(httpx.ReadTimeout(""))
    assert "ReadTimeout" in str(error)
    assert error.retryable


async def test_remote_ollama_bearer_token_when_configured(monkeypatch):
    """Ollama itself has no auth — the token is for an authenticating reverse
    proxy in front of a REMOTE instance. Unset (the default) sends no header."""
    from core.config import config

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(
            200, json={"message": {"role": "assistant", "content": "ok"}, "done": True}
        )

    monkeypatch.setattr(config, "OLLAMA_API_KEY", "proxy-secret")
    await _provider(handler).complete(MESSAGES)
    assert captured["auth"] == "Bearer proxy-secret"

    monkeypatch.setattr(config, "OLLAMA_API_KEY", "")
    await _provider(handler).complete(MESSAGES)
    assert captured["auth"] is None


async def test_cloudflare_access_headers_when_configured(monkeypatch):
    """Option-1 networking (Access-protected public hostname): the service
    token rides as two extra headers beside the bearer; unset sends neither."""
    from core.config import config

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["id"] = request.headers.get("cf-access-client-id")
        captured["secret"] = request.headers.get("cf-access-client-secret")
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(
            200, json={"message": {"role": "assistant", "content": "ok"}, "done": True}
        )

    monkeypatch.setattr(config, "OLLAMA_API_KEY", "gw-token")
    monkeypatch.setattr(config, "OLLAMA_CF_ACCESS_CLIENT_ID", "svc-id")
    monkeypatch.setattr(config, "OLLAMA_CF_ACCESS_CLIENT_SECRET", "svc-secret")
    await _provider(handler).complete(MESSAGES)
    assert captured == {
        "id": "svc-id",
        "secret": "svc-secret",
        "auth": "Bearer gw-token",
    }

    monkeypatch.setattr(config, "OLLAMA_CF_ACCESS_CLIENT_ID", "")
    monkeypatch.setattr(config, "OLLAMA_CF_ACCESS_CLIENT_SECRET", "")
    await _provider(handler).complete(MESSAGES)
    assert captured["id"] is None and captured["secret"] is None
