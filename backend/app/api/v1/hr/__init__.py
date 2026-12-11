# AI Assistant auto-catalog hints (see ai_assistant/tools/catalog.py). Hints
# can only narrow what the assistant may reach, never widen it.
AI_HINTS = {
    "entities": {
        # The Onboarding tab and nav leaf are intentionally hidden in the UI;
        # keep the assistant from surfacing it either.
        "onboarding": {"exclude": True},
    },
}
