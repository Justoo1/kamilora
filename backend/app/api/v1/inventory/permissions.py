"""Inventory RBAC — one app, three tiers.

Deliberately a SINGLE `inventory` app rather than a sub-app split per screen.
Products learned this the hard way (D-11/D-12 reversed): splitting authz across
apps for one UI surface just produces cross-app 403s, where a user who can see
the list can't read the filter that populates it.

Odoo's Stock groups map straight onto the tiers — Stock User → Inventory User,
Stock Manager → Inventory Manager, Stock Administrator → Inventory Admin.

The write split is what makes three tiers meaningful:
  * `create`/`update` — day-to-day operations (receipts, deliveries,
    adjustments). Every tier including User gets these.
  * `configure`      — reshaping the warehouse itself: locations and settings.
    Manager and up. This is Odoo's read-only-locations-for-Stock-User rule.
  * `delete`         — destructive. Admin only.

S7 (NAP-136) finalises the matrix and hosts the nav; this is the working set
S1 needs to gate its own endpoints.
"""

APP_PERMISSIONS = {
    "inventory": {
        "Inventory Admin": ["read", "create", "update", "delete", "configure"],
        "Inventory Manager": ["read", "create", "update", "configure"],
        "Inventory User": ["read", "create", "update"],
        # Read-only, for other modules' companions (purchase, supply ordering
        # read stock and transfers); never a tier someone works in.
        "Inventory Viewer": ["read"],
    },
}

# Companion groups (core/permissions.py): receipts and deliveries show the
# partner. Products are covered by the inventory equivalence in
# products/dependencies.py.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
]
