APP_PERMISSIONS = {
    "accounting": {
        "Accounting Admin": [
            "read",
            "create",
            "update",
            "delete",
            "apply_outstanding",
            "unreconcile",
            "reconcile_any_partner",
        ],
        "Accounting Manager": [
            "read",
            "create",
            "update",
            "apply_outstanding",
            "unreconcile",
        ],
        "Accounting User": ["read", "create", "update", "apply_outstanding"],
        # Read-only, so a user holding one sub-app group (say Tax User) can
        # land on the Accounting home — it is this module's own companion.
        "Accounting Viewer": ["read"],
    },
    "accounts": {
        "Account Admin": ["read", "create", "update", "delete"],
        "Account Manager": ["read", "create", "update"],
        "Account User": ["read"],
    },
    "journals": {
        "Journal Admin": ["read", "create", "update", "delete"],
        "Journal Manager": ["read", "create", "update"],
        "Journal User": ["read"],
    },
    "taxes": {
        "Tax Admin": ["read", "create", "update", "delete"],
        "Tax Manager": ["read", "create", "update"],
        "Tax User": ["read"],
    },
    "journal_entries": {
        "Journal Entry Admin": ["read", "create", "update", "delete"],
        "Journal Entry Manager": ["read", "create", "update"],
        "Journal Entry User": ["read"],
    },
    "bank_reconciliation": {
        "Bank Reconciliation Admin": ["read", "create", "update", "delete"],
        "Bank Reconciliation Manager": [
            "read",
            "create",
            "update",
        ],
        "Bank Reconciliation User": ["read"],
    },
    # Budgets and Budget vs actual. ``approve`` moves a budget between states
    # (approve, back to draft with a reason, cancel); only drafts are edited.
    "budgets": {
        "Budget Admin": ["read", "create", "update", "delete", "approve"],
        "Budget Manager": ["read", "create", "update", "approve"],
        "Budget User": ["read"],
    },
}

# Companion groups (core/permissions.py): any accounting grant also reads
# the module. The landing page is invoices (accounting: read), the sidebar
# config pages are the sub-apps, and invoices show partners and products.
COMPANION_GROUPS = [
    ("accounting", "Accounting Viewer"),
    ("accounts", "Account User"),
    ("journals", "Journal User"),
    ("taxes", "Tax User"),
    ("journal_entries", "Journal Entry User"),
    ("bank_reconciliation", "Bank Reconciliation User"),
    ("budgets", "Budget User"),
    ("partners", "Contact User"),
    ("products", "Product Viewer"),
]
