# Maintenance & Equipment Register RBAC.
#
# Odoo groups mapped per maintenance_port_spec.md §5:
#
#   base user                        -> User
#   Equipment Manager (implies user) -> Manager
#   Maintenance Due Notification     -> Notification Recipient
#
# Verbs:
#   read        see equipment, requests, categories, teams, stages
#   create      add equipment or requests
#   update      edit equipment or requests (a User may only edit a request
#               they requested or are assigned to — enforced in services.py,
#               since that is a per-row rule, not a verb)
#   delete      hard-delete equipment/requests/categories/teams/stages
#               (Manager and up only — a User has none of this)
#   configure   categories/teams/stages CRUD, archive/unarchive, reassigning
#               an asset number, and CSV import — all Manager-only
#               administrative actions that are not plain data edits
#   read_cost   see `MtEquipment.cost`; everyone else gets it blanked
#   notify      receives due-date / overdue notices (no extra data rights)
#
# "Viewer" is read-only on purpose, not in the Odoo source: it exists so
# another module's COMPANION_GROUPS can grant its own users read access to
# `GET /equipment/options` (an equipment picker, e.g. chem_inventory's
# "Balance used") without also handing them `create`/`update` on this
# module's own records — companions are validated read-only at startup
# (`core/permissions.py::validate_companion_groups`), same shape
# `products`' "Product Viewer" and `substance_tracker`'s "Pharmacy Viewer"
# already use for the same reason.

APP_PERMISSIONS = {
    "maintenance": {
        "Viewer": ["read"],
        "User": ["read", "create", "update"],
        "Manager": ["read", "create", "update", "delete", "configure", "read_cost"],
        "Notification Recipient": ["notify"],
    },
}

#: Handling the equipment register is opt-in, same as chem_inventory.
DEFAULT_GROUPS: dict[str, list[str]] = {}

#: Every verb this module recognises, so a typo in a `require_permission` call
#: fails at import rather than 403-ing at runtime.
MAINTENANCE_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["maintenance"].values() for verb in verbs
)
