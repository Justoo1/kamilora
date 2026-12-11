# Chemical Inventory RBAC — the Odoo module's own three groups.
#
# Odoo groups, kept:
#
#   chem_inventory_user           -> User
#   chem_inventory_manager        -> Manager (implies User)
#   chem_inventory_super_user     -> Super User (implies User)
#
# Lookups are open to any authenticated user in Odoo (no group on them at
# all), but the Configurations *menu* is Super-User-only. This port is
# stricter than the raw Odoo access rules on purpose (§2.4 of the port spec):
# every chemical form needs the lookups to populate its dropdowns, so reading
# them stays on `read`; writing them needs `configure`, same shape Substance
# Tracker and Study Radar both already use for their own pick-lists.
#
# Verbs:
#   read                  see the chemical register
#   create/update         add and edit chemicals; update also covers
#                         archive/unarchive (Odoo gates that toggle to no
#                         group at all — anyone who can open the record)
#   delete                Manager and Super User only, same as Odoo
#   configure             this module's five pick-lists

APP_PERMISSIONS = {
    "chem_inventory": {
        "User": [
            "read",
            "create",
            "update",
        ],
        "Manager": [
            "read",
            "create",
            "update",
            "delete",
        ],
        "Super User": [
            "read",
            "create",
            "update",
            "delete",
            "configure",
        ],
    },
}

#: Which groups a new user gets by default. None: handling the chemical
#: register is opt-in.
DEFAULT_GROUPS: dict[str, list[str]] = {}

#: Every verb this module recognises. `dependencies.py` asserts against it so
#: a typo fails at import rather than 403-ing at runtime.
CHEM_INVENTORY_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["chem_inventory"].values() for verb in verbs
)

# Companion groups (core/permissions.py): vendor and product pickers, and
# the storage-location list this module shares with Substance Tracker (the
# chemical form 403ed on it in the 2026-11-03 sweep). "maintenance"/"Viewer"
# is the equipment picker for "Balance used".
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("products", "Product Viewer"),
    ("substance_tracker", "Pharmacy Viewer"),
    ("maintenance", "Viewer"),
]
