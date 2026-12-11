# AI Assistant auto-catalog hints (see ai_assistant/tools/catalog.py). Hints
# can only narrow what the assistant may reach, never widen it. People ask
# for "SOPs", "procedures" or "revisions"; the routes call them documents and
# versions — these aliases let the assistant's record tools find them.
AI_HINTS = {
    "label": "Procedures",
    "aliases": [
        "sop tracker",
        "sop",
        "sops",
        "standard operating procedure",
        "standard operating procedures",
    ],
    "entities": {
        "documents": {
            "aliases": ["sop", "sops", "procedure", "procedures", "sop document"]
        },
        "versions": {
            "aliases": ["revision", "revisions", "sop version", "sop versions"]
        },
    },
}
