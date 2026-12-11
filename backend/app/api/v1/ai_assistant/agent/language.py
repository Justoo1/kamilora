"""Keep replies in the configured language (``config.AI_REPLY_LANGUAGE``).

The system prompt pins the language, but a small local model can still drift
— qwen2.5 answers in Thai or Chinese after a long tool result. This is the
deterministic backstop: after the model's final answer, count which script its
letters are written in; if the target is English and too many are not Latin,
ask the model once more, without tools, to rewrite the answer in English.
The rewrite replaces the reply in the transcript, so what the user is left
with (the persisted message the UI converges on) is English.

A threshold, not "any non-Latin letter": a record name or a quoted note in
another script inside an otherwise English answer is fine.
"""

import unicodedata

from core.config import config
from core.loggers import logger

from ..llm.factory import stream_with_fallback
from ..llm.types import ChatMessage, CompletionResult, StreamDone

# Fraction of letters outside the Latin script above which an "English"
# reply is treated as having drifted.
OFF_SCRIPT_THRESHOLD = 0.3
# Too few letters to judge (a number, a reference, "OK").
MIN_LETTERS = 12


def off_script_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < MIN_LETTERS:
        return 0.0
    foreign = sum(1 for c in letters if not unicodedata.name(c, "").startswith("LATIN"))
    return foreign / len(letters)


def is_off_language(text: str, language: str | None = None) -> bool:
    language = (language or config.AI_REPLY_LANGUAGE).strip().lower()
    if language != "english":
        return False  # only Latin-script targets can be checked this way
    return off_script_ratio(text) > OFF_SCRIPT_THRESHOLD


async def rewrite_in_language(
    chain: list[str], text: str, language: str | None = None
) -> CompletionResult | None:
    """One tool-free completion that rewrites ``text``; None if it fails."""
    language = language or config.AI_REPLY_LANGUAGE
    messages = [
        ChatMessage(
            role="system",
            content=(
                f"Rewrite the assistant reply below in {language}. Keep every "
                "fact, number, date, reference number, id and the markdown "
                "layout exactly as they are. Output only the rewritten reply, "
                "nothing else."
            ),
        ),
        ChatMessage(role="user", content=text),
    ]
    try:
        async for event in stream_with_fallback(
            chain,
            messages,
            max_tokens=config.AI_MAX_TOKENS,
            temperature=0.0,
        ):
            if isinstance(event, StreamDone):
                return event.result
    except Exception:
        logger.exception("ai_assistant: language rewrite failed")
    return None
