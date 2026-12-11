from api.v1.ai_assistant.agent.budget import fit_budget
from api.v1.ai_assistant.llm.json_repair import extract_json_object
from api.v1.ai_assistant.llm.types import ChatMessage, ToolCall


class TestFitBudget:
    def _turn(self, i: int) -> list[ChatMessage]:
        return [
            ChatMessage(role="user", content=f"question {i} " + "x" * 200),
            ChatMessage(
                role="assistant",
                tool_calls=[ToolCall(name="echo", arguments={"q": "y" * 200})],
            ),
            ChatMessage(role="tool", content="z" * 200, tool_call_id="call_1"),
            ChatMessage(role="assistant", content=f"answer {i} " + "w" * 200),
        ]

    def test_everything_fits_untouched(self):
        messages = [ChatMessage(role="system", content="sys")] + self._turn(1)
        assert fit_budget(messages, budget_tokens=10_000) == messages

    def test_drops_oldest_whole_groups_and_stubs(self):
        messages = [ChatMessage(role="system", content="sys")]
        for i in range(10):
            messages += self._turn(i)
        window = fit_budget(messages, budget_tokens=500)

        assert window[0].role == "system"
        assert "truncated" in window[1].content
        # The window must never OPEN on an orphaned tool result — the
        # assistant that made the call rides with it or neither survives.
        first_real = window[2]
        assert first_real.role != "tool"
        # Newest content always survives.
        assert any("answer 9" in m.content for m in window)
        assert not any("answer 0" in m.content for m in window)

    def test_newest_group_kept_even_when_over_budget(self):
        messages = [ChatMessage(role="system", content="sys")] + self._turn(1)
        window = fit_budget(messages, budget_tokens=10)
        assert any(m.role == "user" for m in window)


class TestExtractJsonObject:
    def test_fenced_block(self):
        text = 'Sure!\n```json\n{"tool": "echo", "arguments": {"q": "hi"}}\n```'
        assert extract_json_object(text) == {"tool": "echo", "arguments": {"q": "hi"}}

    def test_bare_object_with_trailing_comma(self):
        text = '{"tool": "echo", "arguments": {"q": "hi"},}'
        assert extract_json_object(text) == {"tool": "echo", "arguments": {"q": "hi"}}

    def test_single_quotes_and_bare_keys(self):
        text = "{tool: 'echo', arguments: {q: 'hi'}}"
        assert extract_json_object(text) == {"tool": "echo", "arguments": {"q": "hi"}}

    def test_smart_quotes(self):
        text = "{“tool”: “echo”, “arguments”: {}}"
        assert extract_json_object(text) == {"tool": "echo", "arguments": {}}

    def test_truncated_object_recovers_balanced_prefix(self):
        text = '{"tool": "echo", "arguments": {"q": "hi"}} and then it kept talk'
        assert extract_json_object(text) == {"tool": "echo", "arguments": {"q": "hi"}}

    def test_braces_inside_strings_do_not_confuse_balancing(self):
        text = '{"tool": "echo", "arguments": {"q": "a } b"}}'
        assert extract_json_object(text)["arguments"]["q"] == "a } b"

    def test_plain_prose_is_none(self):
        assert extract_json_object("The balance sheet totals 40,000.") is None
