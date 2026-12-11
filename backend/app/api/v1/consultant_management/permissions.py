APP_PERMISSIONS = {
    "consultant_management": {
        "Consultant Admin": [
            "read",
            "create",
            "update",
            "delete",
            "sign_org_chart",
        ],
        # Signing the org chart is deliberately Admin-only (plus system
        # admins, who bypass all permission checks) — not every manager.
        "Consultant Manager": ["read", "create", "update"],
        "Consultant User": ["read"],
    },
    "consultant_tags": {
        "Consultant Tag Admin": ["read", "create", "update", "delete"],
        "Consultant Tag Manager": ["read", "create", "update"],
        "Consultant Tag User": ["read"],
    },
}

# Companion groups (core/permissions.py): the consultant form picks a
# partner and an employee, and the tag list is its own sub-app.
COMPANION_GROUPS = [
    ("consultant_tags", "Consultant Tag User"),
    ("partners", "Contact User"),
    ("hr_employees", "Employee User"),
]
