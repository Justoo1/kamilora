# AI Assistant auto-catalog hints (see ai_assistant/tools/catalog.py). Hints
# can only narrow what the assistant may reach, never widen it. The aliases
# and prefixes here are this module's claims — the reference-collision guard
# (tests/api/v1/ai_assistant/test_reference_collisions.py) fails if another
# module claims the same ones. QADM's own series are QDEV-/QNCR-/QCAPA-.
AI_HINTS = {
    "label": "Deviation Tracker",
    "aliases": [
        "deviation",
        "deviations",
        "ncr",
        "non-conformance",
        "capa",
        "capas",
        "dvt",
    ],
    "entities": {
        "deviations": {"reference_prefix": ["DEV-", "NCR-"]},
        "capas": {"reference_prefix": ["CAPA-"]},
    },
}
