from api.v1.auth.dependencies import require_any_permission

# Single `products` app gates the whole module — templates, variants, images,
# attributes/values/categories, UoM config, and pricelists (the D-11/D-12
# sub-app split was reversed; see permissions.py).
#
# On top of that, an `inventory` grant satisfies the equivalent products right.
# Products and Inventory are one surface to the people using them: the sidebar
# puts Products *inside* Inventory, the overview counts stock per product, and a
# receipt cannot be entered without reading the catalogue. Requiring two separate
# grants to walk one screen was the D-11/D-12 mistake at a larger scale — an
# Inventory Admin who could receive goods but not read the product they were
# receiving. Holding either app is now enough.
#
# The mapping is a straight tier alignment; see ``INVENTORY_EQUIVALENT`` for the
# two cost rights, which have no inventory counterpart of their own.
require_products_read = require_any_permission(
    ("products", ["read"]), ("inventory", ["read"])
)
require_products_create = require_any_permission(
    ("products", ["create"]), ("inventory", ["create"])
)
require_products_update = require_any_permission(
    ("products", ["update"]), ("inventory", ["update"])
)
require_products_delete = require_any_permission(
    ("products", ["delete"]), ("inventory", ["delete"])
)

# Setting up the units the whole catalogue measures in, rather than using them
# (NAP-218).
#
# UoM and unit categories sit behind Configuration in the sidebar, which is
# gated on `configure` — so an Inventory User never sees the tab. They were
# guarded on create/update/delete, which an Inventory User HOLDS, so the screen
# was hidden and the endpoint was open. That is the D-11/D-12 trap running
# backwards: instead of seeing a screen you cannot use, not seeing one you can.
#
# Reads stay on `read`. Every product form needs the UoM list to render its
# dropdown, and gating that on `configure` would break the screens an Inventory
# User is supposed to have.
#
# Product categories and attributes deliberately do NOT use this. They live
# under Products, not Configuration, and cataloguing is an Inventory User's
# job.
require_products_configure = require_any_permission(
    ("products", ["configure"]), ("inventory", ["configure"])
)

# Which inventory right stands in for each products right.
#
# The four CRUD rights map to their namesake. The two cost rights (D-13) do not
# exist on the inventory tiers, so they borrow: seeing a cost follows `read`
# because Reporting → Inventory Valuation already shows stock value to anyone
# with inventory `read` (NAP-136), and hiding the per-unit figure while showing
# the total it multiplies out to would protect nothing. Editing one follows
# `update`.
INVENTORY_EQUIVALENT = {
    "read": "read",
    "create": "create",
    "update": "update",
    "delete": "delete",
    "read_cost": "read",
    "update_cost": "update",
    # Its namesake, not a borrow: `configure` is the one right whose whole
    # point is that create/update do not imply it (NAP-218).
    "configure": "configure",
}


def user_has_permission(db, user_id, app_name: str, perm: str) -> bool:
    """Non-raising permission probe for service-layer gates (D-13 cost
    visibility). Mirrors require_permission's logic: is_admin bypasses; else
    the union of the user's groups for the app must contain ``perm``.

    For ``products`` it also accepts the equivalent ``inventory`` right, so this
    agrees with the ``require_products_*`` dependencies above rather than
    quietly blanking a cost column on a request those let through.
    """
    from api.v1.users.models import User

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return False
    if user.is_admin:
        return True

    equivalent = INVENTORY_EQUIVALENT.get(perm) if app_name == "products" else None

    for g in user.groups:
        held = set(g.permissions.split(","))
        if g.app_name == app_name and perm in held:
            return True
        if equivalent is not None and g.app_name == "inventory" and equivalent in held:
            return True
    return False
