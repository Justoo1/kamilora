"""Agent-loop tests against the scripted FakeProvider — no HTTP, no Ollama.

The loop's contract under test: tool round-trips keep the call/result pairing,
denials and bad arguments go BACK TO THE MODEL as error results (never crash
the turn), every execution lands an audit row, the step limit produces an
honest closing message, and the text-protocol rescue only fires on real
tool-shaped JSON naming a registered tool.
"""

import uuid

import pytest

from api.v1.ai_assistant.agent.loop import run_agent
from api.v1.ai_assistant.llm.types import CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.models import AIToolInvocation
from api.v1.ai_assistant.tool_context import ToolContext
from core.config import config


@pytest.fixture
def ctx(seeded_company):
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=seeded_company.id,
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=[{"app_name": "ai_assistant", "permissions": "read,create"}],
    )


def _user(text: str):
    from api.v1.ai_assistant.llm.types import ChatMessage

    return [ChatMessage(role="user", content=text)]


def _call(name: str, arguments: dict) -> CompletionResult:
    return CompletionResult(
        tool_calls=[ToolCall(name=name, arguments=arguments)],
        stop_reason="tool_use",
        usage=Usage(input_tokens=10, output_tokens=5),
        provider="fake",
        model="scripted",
    )


def _text(text: str) -> CompletionResult:
    return CompletionResult(
        text=text,
        stop_reason="end_turn",
        usage=Usage(input_tokens=10, output_tokens=5),
        provider="fake",
        model="scripted",
    )


async def test_plain_text_answer(db, ctx, fake_llm, echo_tool):
    fake_llm.reset([_text("The answer is 42.")])
    events = []
    turn = await run_agent(
        db,
        ctx,
        history=_user("what is the answer?"),
        on_event=lambda t, d: events.append((t, d)),
    )
    assert turn.final_text == "The answer is 42."
    assert [m.role for m in turn.new_messages] == ["assistant"]
    assert any(t == "token" for t, _ in events)
    # The system prompt is assembled fresh and leads the request.
    assert fake_llm.seen_requests[0][0].role == "system"
    assert (
        f"{config.APP_NAME} administrative assistant"
        in fake_llm.seen_requests[0][0].content
    )


async def test_tool_round_trip_keeps_pairing_and_audits(db, ctx, fake_llm, echo_tool):
    fake_llm.reset([_call("echo_tool", {"q": "hi"}), _text("It echoed hi.")])
    events = []
    turn = await run_agent(
        db, ctx, history=_user("echo hi"), on_event=lambda t, d: events.append((t, d))
    )
    assert turn.final_text == "It echoed hi."
    roles = [m.role for m in turn.new_messages]
    assert roles == ["assistant", "tool", "assistant"]
    tool_message = turn.new_messages[1]
    assert '"echo": "hi"' in tool_message.content
    # The result rides back under the SAME id the call carried.
    assert tool_message.tool_call_id == turn.new_messages[0].tool_calls[0].id
    # Second request contains the full pair.
    second = fake_llm.seen_requests[1]
    assert second[-1].role == "tool"
    assert second[-2].tool_calls[0].name == "echo_tool"
    # Executor audited it.
    row = (
        db.query(AIToolInvocation)
        .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
        .one()
    )
    assert row.status == "ok" and row.tool_name == "echo_tool"
    assert ("tool_result", {"tool": "echo_tool", "status": "ok"}) in events


async def test_permission_denied_goes_back_to_model_not_crash(
    db, seeded_company, fake_llm, echo_tool
):
    ctx = ToolContext(
        user_id=uuid.uuid4(),
        company_id=seeded_company.id,
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=[],  # no apps at all
    )
    fake_llm.reset([_call("echo_tool", {"q": "hi"}), _text("I could not access that.")])
    turn = await run_agent(
        db, ctx, history=_user("echo hi"), on_event=lambda t, d: None
    )
    assert turn.final_text == "I could not access that."
    tool_message = turn.new_messages[1]
    assert tool_message.is_error
    assert "Permission denied" in tool_message.content
    row = (
        db.query(AIToolInvocation)
        .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
        .one()
    )
    assert row.status == "denied"


async def test_invalid_arguments_then_corrected(db, ctx, fake_llm, echo_tool):
    fake_llm.reset(
        [
            _call("echo_tool", {}),  # q missing
            _call("echo_tool", {"q": "fixed"}),
            _text("done"),
        ]
    )
    turn = await run_agent(db, ctx, history=_user("echo"), on_event=lambda t, d: None)
    assert turn.final_text == "done"
    first_tool_result = turn.new_messages[1]
    assert first_tool_result.is_error
    assert "Invalid arguments" in first_tool_result.content
    # Matched by arguments, not DB order: each `audit()` call commits on its
    # own, and two commits microseconds apart can land on the same
    # `created_at` tick — `ORDER BY created_at` alone cannot then tell which
    # came first, so a position-based assertion is flaky by construction.
    rows = (
        db.query(AIToolInvocation)
        .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
        .all()
    )
    by_arguments = {tuple(sorted(r.arguments.items())): r.status for r in rows}
    assert by_arguments[()] == "error"
    assert by_arguments[(("q", "fixed"),)] == "ok"


async def test_unknown_tool_is_an_error_result(db, ctx, fake_llm, echo_tool):
    fake_llm.reset([_call("rm_rf", {}), _text("sorry")])
    turn = await run_agent(db, ctx, history=_user("x"), on_event=lambda t, d: None)
    assert turn.final_text == "sorry"
    assert "Unknown tool" in turn.new_messages[1].content


async def test_step_limit_produces_honest_closing(
    db, ctx, fake_llm, echo_tool, monkeypatch
):
    from core.config import config

    monkeypatch.setattr(config, "AI_MAX_ITERATIONS", 2)
    fake_llm.reset([_call("echo_tool", {"q": "1"}), _call("echo_tool", {"q": "2"})])
    turn = await run_agent(db, ctx, history=_user("loop"), on_event=lambda t, d: None)
    assert "step limit" in turn.final_text
    assert turn.new_messages[-1].content == turn.final_text


async def test_text_protocol_rescue(db, ctx, fake_llm, echo_tool):
    fake_llm.reset(
        [
            _text('```json\n{"tool": "echo_tool", "arguments": {"q": "hi"}}\n```'),
            _text("echoed."),
        ]
    )
    turn = await run_agent(
        db, ctx, history=_user("echo hi"), on_event=lambda t, d: None
    )
    assert turn.final_text == "echoed."
    assert turn.new_messages[0].tool_calls[0].name == "echo_tool"
    assert turn.new_messages[0].content == ""  # the JSON text never enters history


async def test_prose_is_never_rescued(db, ctx, fake_llm, echo_tool):
    fake_llm.reset([_text("Here is a {brace} in prose, not a tool call.")])
    turn = await run_agent(db, ctx, history=_user("x"), on_event=lambda t, d: None)
    assert turn.final_text.startswith("Here is a")
    assert not turn.new_messages[0].tool_calls


async def test_fallback_chain_skips_failing_provider(db, ctx, echo_tool, monkeypatch):
    from api.v1.ai_assistant.llm.base import LLMError
    from api.v1.ai_assistant.llm.providers.registry import PROVIDER_CLASSES
    from core.config import config

    from .fake_provider import FakeProvider

    class DeadProvider(FakeProvider):
        name = "dead"

        async def stream(self, messages, *, tools=None, **_):
            raise LLMError("boom", retryable=True)
            yield  # pragma: no cover — makes this an async generator

    PROVIDER_CLASSES["dead"] = DeadProvider
    PROVIDER_CLASSES["fake"] = FakeProvider
    monkeypatch.setattr(config, "AI_PROVIDER", "dead")
    monkeypatch.setattr(config, "AI_PROVIDER_FALLBACKS", "fake")
    try:
        FakeProvider.reset([_text("rescued by fallback")])
        turn = await run_agent(db, ctx, history=_user("x"), on_event=lambda t, d: None)
        assert turn.final_text == "rescued by fallback"
    finally:
        PROVIDER_CLASSES.pop("dead", None)
        PROVIDER_CLASSES.pop("fake", None)


async def test_mutating_call_pauses_and_skips_trailing_calls(
    db, ctx, fake_llm, echo_tool, propose_echo_tool
):
    """One result with [read, MUTATING, read]: the read before executes, the
    mutating one pauses with a frozen proposal, the read after is NOT executed
    and gets a synthetic result so no tool_use is ever left unpaired."""
    result = CompletionResult(
        tool_calls=[
            ToolCall(name="echo_tool", arguments={"q": "before"}),
            ToolCall(name="propose_echo", arguments={"x": "it"}),
            ToolCall(name="echo_tool", arguments={"q": "after"}),
        ],
        stop_reason="tool_use",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )
    fake_llm.reset([result])
    turn = await run_agent(db, ctx, history=_user("go"), on_event=lambda t, d: None)

    assert turn.pending is not None
    assert turn.pending.tool_name == "propose_echo"
    assert turn.pending.arguments == {"x": "it"}
    assert "Will echo 'it'" in turn.pending.preview
    assert turn.pending.tool_call_id == result.tool_calls[1].id

    roles = [(m.role, m.tool_call_id) for m in turn.new_messages]
    # assistant, executed first read, synthetic for the trailing read — and
    # NOTHING for the paused call (its result arrives on resolve).
    assert roles == [
        ("assistant", None),
        ("tool", result.tool_calls[0].id),
        ("tool", result.tool_calls[2].id),
    ]
    assert "awaiting user approval" in turn.new_messages[2].content
    # The paused tool never ran.
    rows = (
        db.query(AIToolInvocation)
        .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
        .all()
    )
    assert [r.tool_name for r in rows] == ["echo_tool"]


async def test_doomed_preview_is_an_error_result_not_a_pause(
    db, ctx, fake_llm, echo_tool, propose_echo_tool
):
    fake_llm.reset([_call("propose_echo", {"x": "doomed"}), _text("that would fail")])
    turn = await run_agent(db, ctx, history=_user("go"), on_event=lambda t, d: None)
    assert turn.pending is None
    assert turn.final_text == "that would fail"
    assert "would fail" in turn.new_messages[1].content


# ── Progress, narration and stalls (Claude-like replies) ─────────────────────


async def test_narration_before_a_tool_call_is_dropped_and_each_step_reported(
    db, seeded_company, fake_llm, echo_tool
):
    """Text the model writes before calling a tool is not kept (the user sees
    the step as a progress line instead), and each call is announced as a
    tool_status event naming it in words, never its payload."""
    import uuid

    from api.v1.ai_assistant.agent.loop import run_agent
    from api.v1.ai_assistant.llm.types import (
        ChatMessage,
        CompletionResult,
        ToolCall,
        Usage,
    )
    from api.v1.ai_assistant.tool_context import ToolContext

    def result(text="", calls=()):
        return CompletionResult(
            text=text,
            tool_calls=list(calls),
            stop_reason="tool_use" if calls else "end_turn",
            usage=Usage(input_tokens=1, output_tokens=1),
            provider="fake",
            model="scripted",
        )

    fake_llm.reset(
        [
            result(
                "Let me look that up first.",
                [ToolCall(name="echo_tool", arguments={"q": "gowning"})],
            ),
            result("Here it is."),
        ]
    )
    ctx = ToolContext(
        user_id=uuid.uuid4(),
        company_id=seeded_company.id,
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=[{"app_name": "ai_assistant", "permissions": "read,create"}],
    )
    events: list[tuple[str, dict]] = []
    turn = await run_agent(
        db,
        ctx,
        history=[ChatMessage(role="user", content="how do we gown?")],
        on_event=lambda t, d: events.append((t, d)),
    )
    assert turn.new_messages[0].content == ""  # narration dropped
    assert ("tool_status", {"tool": "echo_tool", "q": "gowning"}) in events
    assert turn.final_text == "Here it is."


async def test_an_announced_step_without_a_call_is_nudged_once(
    db, seeded_company, fake_llm, echo_tool
):
    """'Let me load the tools now.' with no tool call is not the answer: the
    model is asked once to act, and the announcement is never kept."""
    import uuid

    from api.v1.ai_assistant.agent.loop import run_agent
    from api.v1.ai_assistant.llm.types import ChatMessage, CompletionResult, Usage
    from api.v1.ai_assistant.tool_context import ToolContext

    def text(t):
        return CompletionResult(
            text=t,
            stop_reason="end_turn",
            usage=Usage(input_tokens=1, output_tokens=1),
            provider="fake",
            model="scripted",
        )

    fake_llm.reset(
        [
            text(
                "SOP Tracker has no tools of its own, so I will use the generic tools. Let me load them now."
            ),
            text("I can look up SOPs but can't create one — use SOP Tracker for that."),
        ]
    )
    ctx = ToolContext(
        user_id=uuid.uuid4(),
        company_id=seeded_company.id,
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=[{"app_name": "ai_assistant", "permissions": "read,create"}],
    )
    events: list[tuple[str, dict]] = []
    turn = await run_agent(
        db,
        ctx,
        history=[ChatMessage(role="user", content="create an SOP")],
        on_event=lambda t, d: events.append((t, d)),
    )
    assert ("narration_dropped", {}) in events
    assert [m.content for m in turn.new_messages] == [
        "I can look up SOPs but can't create one — use SOP Tracker for that."
    ]
    assert "do it now" in fake_llm.seen_requests[1][-1].content
