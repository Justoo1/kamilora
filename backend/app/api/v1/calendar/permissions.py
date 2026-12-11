APP_PERMISSIONS = {
    "calendar": {
        "Calendar Admin": ["read", "create", "update", "delete"],
        "Calendar Manager": ["read", "create", "update"],
        "Calendar User": ["read", "create", "update", "delete"],
    },
}

# Every user gets Calendar User automatically (see core/permissions.py's
# sync_security_groups + security_groups/services.py's default-group
# assignment) — everyone should be able to manage their own calendar without
# an admin having to grant access. Calendar User's update/delete is further
# restricted to the caller's own events in services/events.py; Calendar
# Manager/Admin are exempt from that restriction and can manage any event.
DEFAULT_GROUPS = {
    "calendar": ["Calendar User"],
}
