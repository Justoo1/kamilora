"""Replies stay in AI_REPLY_LANGUAGE (English): the prompt pins it, the loop
samples at AI_TEMPERATURE, and a final reply that comes back in another script
is rewritten once — the incident was qwen2.5 answering a DEV- lookup in Thai.
"""

import uuid

from api.v1.ai_assistant.agent.language import is_off_language, off_script_ratio
from api.v1.ai_assistant.agent.loop import run_agent
from api.v1.ai_assistant.llm.types import ChatMessage, CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.tool_context import ToolContext

THAI = "การแจ้งเตือน DEV-2026-0027 ในโมดูล Deviation Tracker มีรายละเอียดดังนี้"
ENGLISH = "Deviation DEV-2026-0027 in the Deviation Tracker is completed."


def _result(text="", tool_calls=None) -> CompletionResult:
    return CompletionResult(
        text=text,
        tool_calls=tool_calls or [],
        stop_reason="tool_use" if tool_calls else "end_turn",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )


def _ctx(company_id) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=[{"app_name": "ai_assistant", "permissions": "read,create"}],
    )


async def _run(db, ctx):
    return await run_agent(
        db,
        ctx,
        history=[
            ChatMessage(role="user", content="What do you know about DEV-2026-0027?")
        ],
        on_event=lambda t, d: None,
    )


def test_script_detection():
    assert is_off_language(THAI)
    assert not is_off_language(ENGLISH)
    # A foreign-script name inside an English answer is fine.
    assert not is_off_language(
        f"{ENGLISH} The partner is บริษัท ABC, contact Jane Doe today."
    )
    assert off_script_ratio("OK 42") == 0.0  # too short to judge
    assert not is_off_language(THAI, "Thai")  # only English targets are checked


async def test_off_language_final_reply_is_rewritten(db, seeded_company, fake_llm):
    fake_llm.reset([_result(THAI), _result(ENGLISH)])
    turn = await _run(db, _ctx(seeded_company.id))
    assert turn.final_text == ENGLISH
    assert turn.new_messages[-1].content == ENGLISH
    rewrite_request = fake_llm.seen_requests[1]
    assert "Rewrite the assistant reply below in English" in rewrite_request[0].content
    assert fake_llm.seen_tools[1] is None  # the rewrite gets no tools


async def test_english_reply_is_untouched(db, seeded_company, fake_llm):
    fake_llm.reset([_result(ENGLISH)])
    turn = await _run(db, _ctx(seeded_company.id))
    assert turn.final_text == ENGLISH
    assert len(fake_llm.seen_requests) == 1  # no rewrite call


async def test_off_language_narration_before_a_tool_call_is_dropped(
    db, seeded_company, fake_llm, echo_tool
):
    fake_llm.reset(
        [
            _result(THAI, [ToolCall(name="echo_tool", arguments={"q": "x"})]),
            _result(ENGLISH),
        ]
    )
    turn = await _run(db, _ctx(seeded_company.id))
    narration = next(
        m for m in turn.new_messages if m.role == "assistant" and m.tool_calls
    )
    assert narration.content == ""
    assert turn.final_text == ENGLISH


async def test_prompt_pins_the_language(db, seeded_company, fake_llm):
    fake_llm.reset([_result(ENGLISH)])
    await _run(db, _ctx(seeded_company.id))
    system = fake_llm.seen_requests[0][0].content
    assert "Always reply in English" in system
    assert system.rstrip().endswith("Reply in English only.")
