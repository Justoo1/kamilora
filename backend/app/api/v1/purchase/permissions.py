APP_PERMISSIONS = {
    "purchase": {
        "Purchase Admin": ["read", "create", "update", "delete"],
        "Purchase Manager": ["read", "create", "update"],
        "Purchase User": ["read", "create", "update"],
    },
}

# Companion groups (core/permissions.py): the RFQ picks vendor and
# products; the receipts tab reads transfers.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("products", "Product Viewer"),
    ("inventory", "Inventory Viewer"),
]
