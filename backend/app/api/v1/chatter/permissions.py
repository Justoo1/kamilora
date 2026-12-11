# Chatter has no permission surface of its own: every endpoint inherits the RBAC of
# the parent record's app (resolved via CHATTER_MODELS[res_model].app_name). This
# minimal group exists only so an administrator can be granted an explicit
# chatter-wide role for cross-cutting moderation if ever needed. Group names are
# Title Case per the platform convention; the app_name key stays snake_case.

APP_PERMISSIONS = {
    "chatter": {
        "Chatter Admin": ["read", "create", "update", "delete"],
    }
}
