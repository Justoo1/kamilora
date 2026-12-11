# AI Assistant auto-catalog hints (see ai_assistant/tools/catalog.py). Hints
# can only narrow what the assistant may reach, never widen it. The list
# route needs a date range and, by default, shows only the caller's own
# events — the assistant has to be told both to answer "what's coming up".
AI_HINTS = {
    "label": "Calendar",
    "aliases": ["event", "events", "meeting", "meetings", "schedule", "agenda"],
    "entities": {
        "calendar": {
            "aliases": ["event", "events", "meeting", "meetings"],
            "description": (
                "Events overlapping start..end (both required, ISO date-times), "
                "in start-time order — so long events already under way are "
                "included: for 'upcoming', show only rows whose start_at is "
                "now or later. By default only events the user takes part in "
                "(organizer or invited); include_all=true lists everyone's, "
                "and my_status then marks the user's own (null = not invited)."
            ),
        },
    },
}
