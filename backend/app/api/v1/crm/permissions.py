# Odoo had three CRM access levels: "own documents only", "all documents" and
# "manager". Here that is ``read_all`` — without it a user sees the
# opportunities they own plus unassigned ones (Odoo's "Personal Leads" rule),
# with it the whole pipeline. ``configure`` gates stages and teams;
# ``restore`` lets a manager reopen a won or lost opportunity.
APP_PERMISSIONS = {
    "crm": {
        "CRM Admin": [
            "read",
            "create",
            "update",
            "delete",
            "read_all",
            "configure",
            "restore",
        ],
        "CRM Manager": ["read", "create", "update", "read_all", "configure", "restore"],
        "CRM User": ["read", "create", "update"],
    },
}

# Companion groups (core/permissions.py): opportunities show contacts, the
# quotations tab lists sales orders and their product lines. Raising a
# quotation still takes an explicit Sales User grant.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("sales", "Sales Viewer"),
    ("products", "Product Viewer"),
]
