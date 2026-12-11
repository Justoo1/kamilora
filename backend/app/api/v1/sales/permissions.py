# ``configure`` gates the Sales → Configuration pages (lost reasons, tags);
# ``restore`` lets a manager bring a lost quotation back (decision N2:
# "restored by a manager"). A Sales User can mark a quotation lost — that is
# an ordinary update of their own work — but not undo it, and not reshape the
# reason list everyone else picks from.
APP_PERMISSIONS = {
    "sales": {
        "Sales Admin": ["read", "create", "update", "delete", "configure", "restore"],
        "Sales Manager": ["read", "create", "update", "configure", "restore"],
        "Sales User": ["read", "create", "update"],
        # Read-only, for other modules' companions (CRM and Study Radar show
        # quotations); raising one still takes Sales User.
        "Sales Viewer": ["read"],
    },
}

# Companion groups (core/permissions.py): the quotation form picks the
# customer and products; invoice-schedule templates and study links come
# from Study Radar.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("products", "Product Viewer"),
    ("study_radar", "Guest"),
]
