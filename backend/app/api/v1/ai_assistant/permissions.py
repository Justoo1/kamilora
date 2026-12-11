# AI Assistant RBAC — deliberately thin.
#
# This app grants only the right to TALK TO the assistant. What the assistant
# may actually *do* on a user's behalf is never decided here: every tool the
# agent can call re-checks the user's own permission for the underlying app
# (accounting.read, facility.create, facility.update, …) through the same
# group-cache semantics the HTTP layer uses (see tool_context.py, Phase 1).
# Granting "AI Assistant User" to someone with no accounting access gives them
# an assistant that politely cannot read accounting — not a side door.
#
# Verbs:
#   read           list/open own conversations, the SSE stream, pending actions
#   create         start conversations, send messages, approve/reject own
#                  pending actions (the approval is the "create" of the action)
#   manage_config  provider diagnostics (key presence), usage overview
APP_PERMISSIONS = {
    "ai_assistant": {
        "AI Assistant User": [
            "read",
            "create",
        ],
        "AI Assistant Admin": [
            "read",
            "create",
            "manage_config",
        ],
    },
}
