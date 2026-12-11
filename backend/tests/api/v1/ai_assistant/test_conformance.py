"""Cross-provider conformance suite — the regression net that keeps four
translation layers honest.

One table of normalized scenarios runs against EVERY provider: identical
normalized inputs must produce each provider's documented wire shape on the way
out, and each provider's canned wire response must parse to the IDENTICAL
normalized CompletionResult on the way in. A provider added later (or a wire
format change) either passes this table or fails loudly per scenario.
"""

import json

import httpx
import pytest

from api.v1.ai_assistant.llm.providers.anthropic import AnthropicProvider
from api.v1.ai_assistant.llm.providers.gemini import GeminiProvider
from api.v1.ai_assistant.llm.providers.ollama import OllamaProvider
from api.v1.ai_assistant.llm.providers.openai import OpenAIProvider
from api.v1.ai_assistant.llm.types import ChatMessage, ToolCall, ToolDefinition

TOOLS = [
    ToolDefinition(
        name="echo",
        description="echoes",
        parameters={
            "type": "object",
            "properties": {"q": {"type": "string"}},
            "required": ["q"],
        },
    )
]

SIMPLE = [
    ChatMessage(role="system", content="be helpful"),
    ChatMessage(role="user", content="hi"),
]

# A full round trip: user → assistant makes TWO parallel calls → two results.
ROUND_TRIP = SIMPLE + [
    ChatMessage(
        role="assistant",
        tool_calls=[
            ToolCall(id="call_a", name="echo", arguments={"q": "one"}),
            ToolCall(id="call_b", name="echo", arguments={"q": "two"}),
        ],
    ),
    ChatMessage(
        role="tool", content='{"echo": "one"}', tool_call_id="call_a", tool_name="echo"
    ),
    ChatMessage(
        role="tool",
        content='{"echo": "two"}',
        tool_call_id="call_b",
        tool_name="echo",
        is_error=True,
    ),
]


# ── Per-provider adapters: construction + canned wire responses ──────────────


class OllamaAdapter:
    name = "ollama"

    @staticmethod
    def provider(handler):
        return OllamaProvider(
            "http://ollama:11434", "m", transport=httpx.MockTransport(handler)
        )

    @staticmethod
    def text_response(text, input_tokens, output_tokens, *, truncated=False):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "message": {"role": "assistant", "content": text},
                "done": True,
                "done_reason": "length" if truncated else "stop",
                "prompt_eval_count": input_tokens,
                "eval_count": output_tokens,
            },
        )

    @staticmethod
    def tool_response(calls):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": n, "arguments": a}} for n, a in calls
                    ],
                },
                "done": True,
                "done_reason": "stop",
            },
        )


class AnthropicAdapter:
    name = "anthropic"

    @staticmethod
    def provider(handler):
        return AnthropicProvider("key", "m", transport=httpx.MockTransport(handler))

    @staticmethod
    def text_response(text, input_tokens, output_tokens, *, truncated=False):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "content": [{"type": "text", "text": text}],
                "stop_reason": "max_tokens" if truncated else "end_turn",
                "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
            },
        )

    @staticmethod
    def tool_response(calls):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "content": [
                    {"type": "tool_use", "id": f"toolu_{i}", "name": n, "input": a}
                    for i, (n, a) in enumerate(calls)
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )


class OpenAIAdapter:
    name = "openai"

    @staticmethod
    def provider(handler):
        return OpenAIProvider(
            "key",
            "https://api.openai.com",
            "m",
            transport=httpx.MockTransport(handler),
        )

    @staticmethod
    def text_response(text, input_tokens, output_tokens, *, truncated=False):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "length" if truncated else "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": input_tokens,
                    "completion_tokens": output_tokens,
                },
            },
        )

    @staticmethod
    def tool_response(calls):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": f"call_{i}",
                                    "type": "function",
                                    # OpenAI arguments are a JSON STRING at the wire.
                                    "function": {"name": n, "arguments": json.dumps(a)},
                                }
                                for i, (n, a) in enumerate(calls)
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )


class GeminiAdapter:
    name = "gemini"

    @staticmethod
    def provider(handler):
        return GeminiProvider("key", "m", transport=httpx.MockTransport(handler))

    @staticmethod
    def text_response(text, input_tokens, output_tokens, *, truncated=False):
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": text}]},
                        "finishReason": "MAX_TOKENS" if truncated else "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": input_tokens,
                    "candidatesTokenCount": output_tokens,
                },
            },
        )

    @staticmethod
    def tool_response(calls):
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"functionCall": {"name": n, "args": a}}
                                for n, a in calls
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1},
            },
        )


ADAPTERS = [OllamaAdapter, AnthropicAdapter, OpenAIAdapter, GeminiAdapter]


def _capture(adapter, response):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["headers"] = dict(request.headers)
        captured["url"] = str(request.url)
        return response

    return adapter.provider(handler), captured


# ── The table ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.name)
async def test_plain_text_parses_identically(adapter):
    provider, _ = _capture(adapter, adapter.text_response("hello!", 12, 5))
    result = await provider.complete(SIMPLE, tools=TOOLS)
    assert result.text == "hello!"
    assert result.tool_calls == []
    assert result.stop_reason == "end_turn"
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 5
    assert result.provider == adapter.name


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.name)
async def test_max_tokens_stop_reason_maps(adapter):
    provider, _ = _capture(adapter, adapter.text_response("cut", 1, 1, truncated=True))
    result = await provider.complete(SIMPLE)
    assert result.stop_reason == "max_tokens"


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.name)
async def test_single_tool_call_parses_identically(adapter):
    provider, _ = _capture(adapter, adapter.tool_response([("echo", {"q": "hi"})]))
    result = await provider.complete(SIMPLE, tools=TOOLS)
    assert result.stop_reason == "tool_use"
    assert len(result.tool_calls) == 1
    call = result.tool_calls[0]
    assert call.name == "echo"
    assert call.arguments == {"q": "hi"}  # a DICT on every provider
    assert call.id  # real (anthropic/openai) or synthesized (ollama/gemini)


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.name)
async def test_parallel_tool_calls_keep_order(adapter):
    provider, _ = _capture(
        adapter,
        adapter.tool_response([("echo", {"q": "one"}), ("echo", {"q": "two"})]),
    )
    result = await provider.complete(SIMPLE, tools=TOOLS)
    assert [c.arguments["q"] for c in result.tool_calls] == ["one", "two"]
    assert len({c.id for c in result.tool_calls}) == 2  # ids never collide


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.name)
async def test_round_trip_request_is_the_documented_shape(adapter):
    """The way-out half: identical normalized history, four wire dialects."""
    provider, captured = _capture(adapter, adapter.text_response("done", 1, 1))
    await provider.complete(ROUND_TRIP, tools=TOOLS)
    body = captured["body"]

    if adapter.name == "ollama":
        assert body["messages"][0] == {"role": "system", "content": "be helpful"}
        assistant = body["messages"][2]
        assert assistant["tool_calls"] == [
            {"function": {"name": "echo", "arguments": {"q": "one"}}},
            {"function": {"name": "echo", "arguments": {"q": "two"}}},
        ]  # ids dropped — correlation is positional
        assert [m["role"] for m in body["messages"][3:]] == ["tool", "tool"]

    elif adapter.name == "anthropic":
        assert body["system"] == "be helpful"  # top-level, never a message
        assert all(m["role"] != "system" for m in body["messages"])
        assert body["max_tokens"] > 0  # required parameter
        assistant = body["messages"][1]
        assert [b["id"] for b in assistant["content"]] == ["call_a", "call_b"]
        # ALL parallel results merged into ONE user message.
        results = body["messages"][2]
        assert results["role"] == "user"
        assert [b["tool_use_id"] for b in results["content"]] == ["call_a", "call_b"]
        assert results["content"][1]["is_error"] is True
        assert len(body["messages"]) == 3
        assert captured["headers"]["x-api-key"] == "key"
        assert "anthropic-version" in captured["headers"]

    elif adapter.name == "openai":
        assert body["messages"][0]["role"] == "system"
        assistant = body["messages"][2]
        # Arguments are JSON STRINGS at the wire, real ids kept.
        assert assistant["tool_calls"][0]["function"]["arguments"] == '{"q": "one"}'
        assert assistant["tool_calls"][0]["id"] == "call_a"
        # One role:"tool" message PER call.
        tool_messages = body["messages"][3:]
        assert [m["tool_call_id"] for m in tool_messages] == ["call_a", "call_b"]
        assert captured["headers"]["authorization"] == "Bearer key"

    elif adapter.name == "gemini":
        assert body["systemInstruction"]["parts"][0]["text"] == "be helpful"
        assert all(c["role"] in ("user", "model") for c in body["contents"])
        model_turn = body["contents"][1]
        calls = [p["functionCall"] for p in model_turn["parts"]]
        assert [c["name"] for c in calls] == ["echo", "echo"]  # no ids at the wire
        # ALL parallel results in ONE user content, by name, in call order,
        # response always an OBJECT.
        results = body["contents"][2]
        assert results["role"] == "user"
        responses = [p["functionResponse"] for p in results["parts"]]
        assert [r["name"] for r in responses] == ["echo", "echo"]
        assert responses[0]["response"] == {"echo": "one"}
        assert len(body["contents"]) == 3
        assert captured["headers"]["x-goog-api-key"] == "key"


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda a: a.name)
async def test_tools_are_declared_in_the_wire_format(adapter):
    provider, captured = _capture(adapter, adapter.text_response("ok", 1, 1))
    await provider.complete(SIMPLE, tools=TOOLS)
    body = captured["body"]
    if adapter.name == "anthropic":
        assert body["tools"][0]["input_schema"]["type"] == "object"
    elif adapter.name == "gemini":
        declaration = body["tools"][0]["functionDeclarations"][0]
        assert declaration["parameters"]["type"] == "object"
    else:  # ollama + openai share the {type: function, function: {...}} shape
        assert body["tools"][0]["function"]["parameters"]["type"] == "object"


async def test_openai_malformed_argument_string_degrades_not_crashes():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call_x",
                                    "type": "function",
                                    "function": {
                                        "name": "echo",
                                        "arguments": '{"q": "unterminated',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            },
        )

    provider = OpenAIAdapter.provider(handler)
    result = await provider.complete(SIMPLE, tools=TOOLS)
    # Malformed arguments become {_raw: ...} — the executor's validation then
    # bounces them back to the model as a correctable error, never a crash.
    assert "_raw" in result.tool_calls[0].arguments


async def test_gemini_schema_scrub_strips_what_gemini_rejects():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return GeminiAdapter.text_response("ok", 1, 1)

    dirty_tools = [
        ToolDefinition(
            name="t",
            description="d",
            parameters={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "when": {"type": "string", "format": "date", "description": "day"},
                    "id": {"type": "string", "format": "uuid"},
                    "n": {"type": "integer", "default": 20},
                },
            },
        )
    ]
    await GeminiAdapter.provider(handler).complete(SIMPLE, tools=dirty_tools)
    declaration = captured["body"]["tools"][0]["functionDeclarations"][0]["parameters"]
    assert "additionalProperties" not in declaration
    assert "default" not in declaration["properties"]["n"]
    # Unsupported string formats fold into the description instead of vanishing.
    assert "format" not in declaration["properties"]["id"]
    assert "uuid" in declaration["properties"]["id"]["description"]
    assert "format" not in declaration["properties"]["when"]
    assert "date" in declaration["properties"]["when"]["description"]


async def test_disable_parallel_tools_reaches_the_wire():
    captured_anthropic, captured_openai = {}, {}

    def handler_a(request):
        captured_anthropic["body"] = json.loads(request.content)
        return AnthropicAdapter.text_response("ok", 1, 1)

    def handler_o(request):
        captured_openai["body"] = json.loads(request.content)
        return OpenAIAdapter.text_response("ok", 1, 1)

    await AnthropicAdapter.provider(handler_a).complete(
        SIMPLE, tools=TOOLS, disable_parallel_tools=True
    )
    await OpenAIAdapter.provider(handler_o).complete(
        SIMPLE, tools=TOOLS, disable_parallel_tools=True
    )
    assert captured_anthropic["body"]["tool_choice"] == {
        "type": "auto",
        "disable_parallel_tool_use": True,
    }
    assert captured_openai["body"]["parallel_tool_calls"] is False
