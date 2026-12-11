# Attachments has no permission surface of its own: every endpoint inherits the
# RBAC of the target record's app (resolved via CHATTER_MODELS[res_model].app_name,
# the same registry Chatter uses — see the module docstring). This minimal group
# exists only so an administrator can be granted an explicit attachments-wide role
# for cross-cutting moderation if ever needed.

APP_PERMISSIONS = {
    "attachments": {
        "Attachment Admin": ["read", "create", "update", "delete"],
    }
}
