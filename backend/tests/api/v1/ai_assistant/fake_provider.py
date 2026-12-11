"""A scripted LLMProvider for loop/e2e tests — the 5-line fake the design
called for. Queue CompletionResults on the class; each stream() consumes one,
emitting text deltas and tool-call events the way a real provider would."""

from typing import ClassVar

from api.v1.ai_assistant.llm.base import LLMProvider
from api.v1.ai_assistant.llm.types import (
    ChatMessage,
    CompletionResult,
    StreamDone,
    TextDelta,
    ToolCallEnd,
    ToolCallStart,
    ToolDefinition,
)


class FakeProvider(LLMProvider):
    name: ClassVar[str] = "fake"
    script: ClassVar[list[CompletionResult]] = []
    seen_requests: ClassVar[list[list[ChatMessage]]] = []
    seen_tools: ClassVar[list[list[ToolDefinition] | None]] = []

    @classmethod
    def from_config(cls, *, transport=None):
        return cls(transport=transport)

    @classmethod
    def reset(cls, script: list[CompletionResult]):
        cls.script = list(script)
        cls.seen_requests = []
        cls.seen_tools = []

    async def complete(self, messages, *, tools=None, **_):
        type(self).seen_requests.append(list(messages))
        type(self).seen_tools.append(tools)
        return type(self).script.pop(0)

    async def stream(self, messages, *, tools=None, **_):
        type(self).seen_requests.append(list(messages))
        type(self).seen_tools.append(tools)
        result = type(self).script.pop(0)
        if result.text:
            yield TextDelta(text=result.text)
        for call in result.tool_calls:
            yield ToolCallStart(id=call.id, name=call.name)
            yield ToolCallEnd(tool_call=call)
        yield StreamDone(result=result)
