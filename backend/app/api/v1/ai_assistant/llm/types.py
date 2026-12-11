"""Normalized LLM types — the one dialect everything inside the app speaks.

Providers translate these to and from their wire formats; the agent loop,
persistence and SSE events never see a provider-specific shape. Two rules
carry the whole design:

- ``ToolCall.arguments`` is ALWAYS a dict in here. OpenAI's wire format uses a
  JSON string; that provider dumps/parses at its own boundary.
- Tool-call ids are synthesized (``call_<hex>``) for providers that issue none
  (Ollama, Gemini). They round-trip only inside our normalized history and are
  dropped again at those providers' wire, where correlation is positional or
  by name — which is also why ``ChatMessage.tool_name`` exists.
"""

import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant", "tool"]

StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "error"]


def new_call_id() -> str:
    return f"call_{uuid.uuid4().hex[:12]}"


class ToolCall(BaseModel):
    id: str = Field(default_factory=new_call_id)
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)  # assistant only
    tool_call_id: str | None = None  # role == "tool"
    tool_name: str | None = None  # role == "tool" — Gemini correlates by name
    is_error: bool = False  # role == "tool" — Anthropic's is_error flag


class ToolDefinition(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (object), already flattened


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )


class CompletionResult(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    stop_reason: StopReason = "end_turn"
    provider: str = ""
    model: str = ""


# ── Streaming events ─────────────────────────────────────────────────────────
# Every stream terminates with StreamDone carrying the aggregated
# CompletionResult, so persisting the turn and relaying deltas share one code
# path — a consumer that ignores deltas still gets exactly complete()'s answer.


class TextDelta(BaseModel):
    type: Literal["text_delta"] = "text_delta"
    text: str


class ToolCallStart(BaseModel):
    type: Literal["tool_call_start"] = "tool_call_start"
    id: str
    name: str


class ToolCallEnd(BaseModel):
    type: Literal["tool_call_end"] = "tool_call_end"
    tool_call: ToolCall


class StreamDone(BaseModel):
    type: Literal["done"] = "done"
    result: CompletionResult


class StreamError(BaseModel):
    type: Literal["error"] = "error"
    message: str
    retryable: bool = False


StreamEvent = Annotated[
    TextDelta | ToolCallStart | ToolCallEnd | StreamDone | StreamError,
    Field(discriminator="type"),
]
