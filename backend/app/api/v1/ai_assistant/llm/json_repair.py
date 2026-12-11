"""Last-resort parsing for prompt-embedded tool calls from small local models.

Rung (c) of the robustness ladder: when a model has neither native tool
calling nor reliable schema-constrained decoding, the system prompt asks it to
answer with a fenced ```json block ``{"tool": ..., "arguments": {...}}``. This
parser extracts and repairs what such models actually emit. The repair set is
deliberately small and corpus-tested — not a general JSON5 parser, just the
handful of defects observed in practice (trailing commas, smart quotes,
single-quoted or bare keys, truncation mid-object).
"""

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

_SMART_QUOTES = {
    "“": '"',
    "”": '"',
    "‘": "'",
    "’": "'",
}


def _balanced_prefix(text: str) -> str | None:
    """The longest prefix from the first '{' whose braces balance — recovers an
    object truncated by a token limit. Quote-aware so braces in strings don't
    count."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    last_balanced = None
    for i in range(start, len(text)):
        ch = text[i]
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                last_balanced = text[start : i + 1]
                break
    return last_balanced


def _repair(candidate: str) -> str:
    for bad, good in _SMART_QUOTES.items():
        candidate = candidate.replace(bad, good)
    # Single-quoted keys/strings → double-quoted (crude, but corpus-honest:
    # models that emit these do not also emit apostrophes inside them).
    candidate = re.sub(r"'([^']*)'(\s*:)", r'"\1"\2', candidate)
    candidate = re.sub(r"(:\s*)'([^']*)'", r'\1"\2"', candidate)
    # Bare keys → quoted.
    candidate = re.sub(
        r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*:)", r'\1"\2"\3', candidate
    )
    # Trailing commas.
    candidate = re.sub(r",(\s*[}\]])", r"\1", candidate)
    return candidate


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Pull the first JSON object out of model text, repairing if needed.

    Preference order: fenced ```json block, then the first balanced {...}
    span. Each candidate is tried raw before repaired, so well-formed output
    never goes through the rewrite regexes. Returns None when nothing parses —
    the caller treats that as "no tool call, plain text answer".
    """
    candidates: list[str] = []
    fence = _FENCE_RE.search(text)
    if fence:
        candidates.append(fence.group(1))
    balanced = _balanced_prefix(text)
    if balanced and balanced not in candidates:
        candidates.append(balanced)
    for candidate in candidates:
        for attempt in (candidate, _repair(candidate)):
            try:
                parsed = json.loads(attempt)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return None
