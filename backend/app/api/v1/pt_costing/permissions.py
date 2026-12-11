# Cost Estimate RBAC.
#
# Odoo groups: User ⊂ Manager ⊂ Super User (each implies the one before), with
# several rules this port tightens on the spec's own recommendation rather
# than copying as-is:
#
#   - Raw Odoo grants Users full R/W/C/**D** on estimates, and even full
#     R/W/C/D on the Cost Types list specifically (every other catalogue list
#     is Manager+). Both are tightened here to the same 3-tier delete/configure
#     shape every other module in this codebase already uses: a User reads,
#     creates and edits; deleting anything and maintaining any catalogue list
#     (including Cost Types) needs Manager+.
#   - Raw Odoo leaves the four PK catalogue lists (Models/Samples/Productions/
#     Expenses) and their estimate-line tables open to R/W/C/D for *any*
#     authenticated user, group or none. Tightened to the same `configure`
#     gate as the standard catalogue — PK estimates are not a lighter-weight
#     case than standard ones.
#   - `adj_percentage` ("General Price Adjustment %") is Super-User-only to
#     edit in Odoo even though Manager already holds everything else
#     catalogue/delete-related — kept as its own narrow verb (`adjust`) rather
#     than folded into `configure`, since every Manager right should not
#     silently also unlock this one.
#   - `man_hour_rate` is visible to Manager+ only, hidden from a plain User.
#     This is response-shaping, not a route gate — enforced in the service
#     layer (masked the same way Products masks `standard_price` without
#     `read_cost`), not a seventh verb, since nothing is actually blocked,
#     only not shown.
#
# Verbs:
#   read       see estimates, their lines/totals, and every catalogue list
#   create     book a new estimate; add lines to one; Create Quotation (a new
#              Sales Order is a new record, so this one state-changing action
#              rides on `create` rather than `update`)
#   update     edit an estimate's header/lines — adding, editing AND
#              removing a line while still drafting all ride on this one
#              verb, the same tier that can touch the draft at all; Build
#              Costing; Update Quotation; Revision also ride on this verb
#              rather than getting their own (same choice chem_inventory
#              made for archive/unarchive)
#   delete     destroy an estimate record outright — single or bulk. NOT the
#              same as removing one line from a draft you're still editing,
#              which only needs `update` (see above) — requiring Manager+
#              just to undo adding a line to your own in-progress draft
#              would be friction with no safety benefit, unlike actually
#              destroying the record
#   configure  maintain every catalogue list (Cost Types, Phases, Tasks,
#              Direct Costs, and the four PK lists) and read/write Settings
#   adjust     edit `adj_percentage` on an estimate

APP_PERMISSIONS = {
    "pt_costing": {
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
            "configure",
        ],
        "Super User": [
            "read",
            "create",
            "update",
            "delete",
            "configure",
            "adjust",
        ],
    },
}

#: Opt-in: handling cost estimates is not something a new user gets by default.
DEFAULT_GROUPS: dict[str, list[str]] = {}

#: Every verb this module recognises. `dependencies.py` asserts against it so
#: a typo fails at import rather than 403-ing at runtime.
PT_COSTING_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["pt_costing"].values() for verb in verbs
)

# Companion groups (core/permissions.py): customer and product pickers.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("products", "Product Viewer"),
]
