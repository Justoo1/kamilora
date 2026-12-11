# Substance Tracker RBAC — its own app, with the legacy module's own groups.
#
# This is a separate app from `study_radar` rather than a verb ladder inside it,
# and that is not the same call sop_tracker reversed. There the four sub-apps
# split ONE module's workflow, so a single role kept hitting cross-app 403s for
# things it obviously should do. Here the split follows a real boundary that
# already existed: `substance_tracker` was its own Odoo module with its own four
# groups, and the people in them are not the people running studies. Pharmacy
# receives, stores and weighs material; study operations schedules and reports.
#
# The legacy groups, kept:
#
#   substance_tracker_user                        -> Pharmacy User
#   substance_tracker_manager                     -> Pharmacy Manager
#   substance_tracker_controlled_substance_manager-> Controlled Substance Manager
#   substance_tracker_archivist_group             -> Pharmacy Archivist
#
# One correction to the legacy grants. Its `ir.model.access.csv` left every
# shared pick list and every usage log with a BLANK group column, which in Odoo
# means world-writable to any authenticated user — so a caller with no Pharmacy
# group at all could edit storage conditions and custody records. Everything
# here is behind a verb.
#
# Verbs:
#   read                  see the registers, the custody log and the balances
#   create/update/delete  substance records
#   record_custody        record a withdrawal or return
#   manage_controlled     required IN ADDITION to the above for the controlled
#                         register. Narrows, never replaces — see
#                         services/substances.py::assert_may_handle. The legacy
#                         super-user group only gated editing the drug NAME
#                         list, not handling the material itself.
#   configure             this module's pick lists (units, containers, storage
#                         conditions, fates, controlled-substance names)
#   archive               retire a substance without being able to destroy it

APP_PERMISSIONS = {
    "substance_tracker": {
        # Bench staff: draw material and put it back. They do not add substances
        # to the register, and the controlled one is closed to them.
        "Pharmacy User": [
            "read",
            "record_custody",
        ],
        "Pharmacy Manager": [
            "read",
            "create",
            "update",
            "delete",
            "record_custody",
            "configure",
            "archive",
        ],
        # Add-on. Stacks on any base role, because verbs union across a
        # caller's groups — so a Pharmacy User can be trusted with Schedule II
        # material without being made a manager to get there.
        "Controlled Substance Manager": [
            "read",
            "record_custody",
            "manage_controlled",
        ],
        "Pharmacy Archivist": [
            "read",
            "archive",
        ],
        # Read-only, for other modules' companions: Chemical Inventory's
        # chemical form reads this module's storage-location list. Never a
        # tier someone works in — drawing material still takes Pharmacy User.
        "Pharmacy Viewer": ["read"],
    },
}

#: Which groups a new user gets by default. None: handling regulated material is
#: opt-in, and a GLP facility grants it deliberately.
DEFAULT_GROUPS: dict[str, list[str]] = {}

#: Every verb this module recognises. `dependencies.py` asserts against it so a
#: typo fails at import rather than 403-ing at runtime.
SUBSTANCE_TRACKER_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["substance_tracker"].values() for verb in verbs
)

# Companion groups (core/permissions.py): vendor and product pickers, and
# the equipment picker for "Balance used" (same companion chem_inventory
# grants for its own, identical field).
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("products", "Product Viewer"),
    ("maintenance", "Viewer"),
]
