"""Context-window fitting — heuristic, dependency-free.

`len(text) // 4 + 8` per message overestimates tokens for English prose, which
is the safe direction. Truncation drops whole TURN GROUPS from the oldest end:
an assistant message and the tool results answering it move as one atom,
because a window that opens on an orphaned tool result is an invalid
transcript on every provider (Anthropic 400s on it; the rest mis-correlate).
"""

from core.config import config

from ..llm.types import ChatMessage

TRUNCATION_STUB = ChatMessage(role="user", content="(earlier conversation truncated)")


def estimate_tokens(message: ChatMessage) -> int:
    chars = len(message.content)
    for call in message.tool_calls:
        chars += len(call.name) + len(str(call.arguments))
    return chars // 4 + 8


def _group_turns(messages: list[ChatMessage]) -> list[list[ChatMessage]]:
    """Split into atoms: a tool message always rides with the assistant message
    whose calls it answers; everything else stands alone."""
    groups: list[list[ChatMessage]] = []
    for message in messages:
        if message.role == "tool" and groups:
            groups[-1].append(message)
        else:
            groups.append([message])
    return groups


def fit_budget(
    messages: list[ChatMessage], *, budget_tokens: int | None = None
) -> list[ChatMessage]:
    """Keep the system message plus as many of the MOST RECENT turn groups as
    fit. The newest group is always kept even if it alone exceeds the budget —
    sending nothing is worse than sending something long."""
    budget = budget_tokens or config.AI_CONTEXT_BUDGET_TOKENS
    if not messages:
        return messages
    system = [m for m in messages[:1] if m.role == "system"]
    rest = messages[len(system) :]

    groups = _group_turns(rest)
    spent = sum(estimate_tokens(m) for m in system)
    kept: list[list[ChatMessage]] = []
    for group in reversed(groups):
        cost = sum(estimate_tokens(m) for m in group)
        if kept and spent + cost > budget:
            break
        spent += cost
        kept.append(group)
    kept.reverse()

    out = list(system)
    if len(kept) < len(groups):
        out.append(TRUNCATION_STUB)
    for group in kept:
        out.extend(group)
    return out
