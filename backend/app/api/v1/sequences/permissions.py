"""Permissions for the sequences module."""

APP_PERMISSIONS = {
    "sequences": {
        "Sequence Admin": ["read", "create", "update", "delete"],
        "Sequence Viewer": ["read"],
    },
}
