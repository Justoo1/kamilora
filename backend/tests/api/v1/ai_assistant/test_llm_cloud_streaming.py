"""Streaming parsers for the cloud providers.

The dangerous paths are the fragmented ones: Anthropic streams tool arguments
as ``input_json_delta`` pieces per content-block index, OpenAI dribbles them as
string fragments per tool-call index (with usage arriving in a trailing
choices-less chunk). Gemini streams whole chunks. Every stream must end with a
StreamDone whose result equals what complete() would have returned.
"""

import json

import httpx

from api.v1.ai_assistant.llm.providers.anthropic import AnthropicProvider
from api.v1.ai_assistant.llm.providers.gemini import GeminiProvider
from api.v1.ai_assistant.llm.providers.openai import OpenAIProvider
from api.v1.ai_assistant.llm.types import (
    ChatMessage,
    StreamDone,
    TextDelta,
    ToolCallEnd,
)

MESSAGES = [ChatMessage(role="user", content="hi")]


def _sse(events: list[dict]) -> bytes:
    return b"".join(f"data: {json.dumps(event)}\n\n".encode() for event in events)


async def test_anthropic_stream_accumulates_input_json_deltas():
    events = [
        {
            "type": "message_start",
            "message": {"model": "m", "usage": {"input_tokens": 7}},
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text"}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "Let me check."},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": "toolu_1", "name": "echo"},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": '{"q": '},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": '"hi"}'},
        },
        {"type": "content_block_stop", "index": 1},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 9},
        },
        {"type": "message_stop"},
    ]
    provider = AnthropicProvider(
        "key",
        "m",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=_sse(events))
        ),
    )
    seen = [e async for e in provider.stream(MESSAGES)]
    deltas = [e.text for e in seen if isinstance(e, TextDelta)]
    ends = [e for e in seen if isinstance(e, ToolCallEnd)]
    done = [e for e in seen if isinstance(e, StreamDone)][0]

    assert deltas == ["Let me check."]
    assert ends[0].tool_call.id == "toolu_1"
    assert ends[0].tool_call.arguments == {"q": "hi"}  # fragments reassembled
    assert done.result.text == "Let me check."
    assert done.result.stop_reason == "tool_use"
    assert done.result.usage.input_tokens == 7
    assert done.result.usage.output_tokens == 9


async def test_openai_stream_assembles_tool_fragments_and_trailing_usage():
    chunks = [
        {"model": "m", "choices": [{"delta": {"content": "On "}}]},
        {"model": "m", "choices": [{"delta": {"content": "it."}}]},
        {
            "model": "m",
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "function": {"name": "echo", "arguments": '{"q"'},
                            }
                        ]
                    }
                }
            ],
        },
        {
            "model": "m",
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "function": {"arguments": ': "hi"}'}}
                        ]
                    }
                }
            ],
        },
        {"model": "m", "choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        # include_usage: trailing chunk with usage and no choices.
        {
            "model": "m",
            "choices": [],
            "usage": {"prompt_tokens": 4, "completion_tokens": 6},
        },
    ]
    body = _sse(chunks) + b"data: [DONE]\n\n"
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, content=body)

    provider = OpenAIProvider(
        "key", "https://api.openai.com", "m", transport=httpx.MockTransport(handler)
    )
    seen = [e async for e in provider.stream(MESSAGES)]
    done = [e for e in seen if isinstance(e, StreamDone)][0]

    assert captured["body"]["stream_options"] == {"include_usage": True}
    assert done.result.text == "On it."
    assert done.result.tool_calls[0].id == "call_1"
    assert done.result.tool_calls[0].arguments == {"q": "hi"}
    assert done.result.stop_reason == "tool_use"
    assert done.result.usage.output_tokens == 6


async def test_gemini_stream_whole_chunks():
    chunks = [
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Hel"}]}}]},
        {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": "lo"}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2},
        },
    ]
    provider = GeminiProvider(
        "key",
        "m",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=_sse(chunks))
        ),
    )
    seen = [e async for e in provider.stream(MESSAGES)]
    done = [e for e in seen if isinstance(e, StreamDone)][0]
    assert done.result.text == "Hello"
    assert done.result.stop_reason == "end_turn"
    assert done.result.usage.output_tokens == 2


async def test_probes_hit_the_free_models_endpoints():
    seen_urls: list[str] = []

    def handler(request):
        seen_urls.append(str(request.url))
        return httpx.Response(200, json={"data": [], "models": []})

    transport = httpx.MockTransport(handler)
    assert (await AnthropicProvider("k", "m", transport=transport).probe()).reachable
    assert (
        await OpenAIProvider(
            "k", "https://api.openai.com", "m", transport=transport
        ).probe()
    ).reachable
    assert (await GeminiProvider("k", "m", transport=transport).probe()).reachable
    assert any("api.anthropic.com/v1/models" in u for u in seen_urls)
    assert any("api.openai.com/v1/models" in u for u in seen_urls)
    assert any(
        "generativelanguage.googleapis.com/v1beta/models" in u for u in seen_urls
    )


async def test_probe_auth_failure_reports_unreachable():
    def handler(request):
        return httpx.Response(401, json={"error": "bad key"})

    capabilities = await AnthropicProvider(
        "bad", "m", transport=httpx.MockTransport(handler)
    ).probe()
    assert not capabilities.reachable
