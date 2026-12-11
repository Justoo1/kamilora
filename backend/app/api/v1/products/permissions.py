# Products has no groups of its own (NAP-217).
#
# It used to define three — Product Admin / Manager / User — mirroring the
# inventory tiers one for one. That was already the second attempt: the former
# §6.2 split into separate `products` / `product_attributes` /
# `product_pricelists` apps (D-11/D-12) was reversed for the same reason this
# goes now, which is that the product screens are one Inventory surface and
# splitting authz across apps only produces cross-app 403s.
#
# Three products roles beside three identical inventory roles meant every user
# needed two grants to do one job, and forgetting the second produced a user
# who could open the catalogue and not the category filter on it. The tiers
# said the same thing twice.
#
# **Nothing is lost, because nothing depended on them.** Every products
# endpoint is already guarded by `require_products_*` in `dependencies.py`,
# which is `require_any_permission(("products", …), ("inventory", …))` — so an
# inventory grant has always satisfied them on its own. `INVENTORY_EQUIVALENT`
# there maps all six products rights, including the two cost rights that never
# had an inventory counterpart, and `use-app-permissions.ts` mirrors it so the
# UI agrees with the API rather than hiding buttons the server would accept.
#
# The `products` app name itself stays alive in those dependencies and in
# `user_has_permission`. This file declaring no groups only means none get
# created; it does not remove the app from the authz vocabulary, and a tenant
# that wants a products-only role can still be given one by hand.
#
# Removing them from config is not enough on its own: `sync_security_groups`
# logs orphaned groups and deliberately does not delete them, so the three that
# already exist are dropped by migration h8j0l2g4i6e7 along with anyone's
# membership of them.
#
# Product Viewer (2026-11-03) is not those tiers coming back. It is the one
# read-only group other modules hand out as a companion (COMPANION_GROUPS in
# purchase, sales, supply_ordering, crm, ...), so a buyer or a sales user can
# pick a product without being made an inventory operator. It satisfies
# `require_products_read` on its own and nothing else.
APP_PERMISSIONS: dict[str, dict[str, list[str]]] = {
    "products": {
        "Product Viewer": ["read"],
    },
}
