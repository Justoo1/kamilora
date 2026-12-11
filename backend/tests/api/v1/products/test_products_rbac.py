"""Product RBAC: products has no groups of its own (NAP-217).

The history is two reversals in the same direction. The D-11/D-12 split into
`products` / `product_attributes` / `product_pricelists` was merged into one
`products` app with three tiers; those three tiers are now gone too, because
they mirrored the inventory tiers one for one and meant every user needed two
grants to do one job — with a forgotten second grant producing a catalogue
somebody could open and a category filter they could not.

What replaces them is not a gap. `require_products_*` has always been
`require_any_permission(("products", …), ("inventory", …))`, so an inventory
grant satisfied these endpoints on its own the whole time. These tests pin
that, rather than the groups that used to sit in front of it.
"""

from api.v1.products.dependencies import INVENTORY_EQUIVALENT
from api.v1.security_groups.models import SecurityGroup

RETIRED_SUBAPPS = ("product_attributes", "product_pricelists")

# The three the boot sync used to create. Named rather than matched on
# app_name, because a tenant may hand-make a products role of its own and that
# is still allowed — only these three are gone.
REMOVED_GROUPS = {"Product Admin", "Product Manager", "Product User"}


def test_products_creates_no_groups_of_its_own(db):
    """Boot-sync must not recreate them.

    Restoring the three roles to `products/permissions.py` makes this fail,
    which is the point: they are gone from config AND from the database, and
    only both together actually removes them — `sync_security_groups` logs
    orphaned groups and deliberately does not delete them.
    """
    names = {g.name for g in db.query(SecurityGroup).filter_by(app_name="products")}
    assert names.isdisjoint(REMOVED_GROUPS), f"still present: {names & REMOVED_GROUPS}"


def test_the_inventory_tiers_are_the_only_ones(db):
    """Three tiers, on one app, plus the read-only Inventory Viewer that other
    modules hand out as a companion. The control for the test above.

    Without this, "products has no groups" would also pass on a database where
    the group sync had failed entirely.
    """
    names = {g.name for g in db.query(SecurityGroup).filter_by(app_name="inventory")}
    assert names == {
        "Inventory Admin",
        "Inventory Manager",
        "Inventory User",
        "Inventory Viewer",
    }


def test_every_products_right_has_an_inventory_answer(db):
    """The claim the removal rests on.

    If a products right had no inventory equivalent, dropping the groups would
    have made it unreachable — nobody could hold it and nothing would grant it.
    The two cost rights are the ones to watch: they never had a counterpart of
    their own and borrow from read/update.
    """
    admin = (
        db.query(SecurityGroup)
        .filter_by(app_name="inventory", name="Inventory Admin")
        .first()
    )
    assert admin is not None
    held = set(admin.permissions.split(","))

    for products_right, inventory_right in INVENTORY_EQUIVALENT.items():
        assert inventory_right in held, (
            f"products:{products_right} maps to inventory:{inventory_right}, "
            "which no tier holds — the right would be unreachable"
        )


def test_retired_subapps_have_no_groups(db):
    # The earlier merge deleted these app_names; boot-sync no longer recreates
    # them. Unchanged by NAP-217 and kept because it is the same failure mode
    # one reversal earlier.
    for app_name in RETIRED_SUBAPPS:
        count = db.query(SecurityGroup).filter_by(app_name=app_name).count()
        assert count == 0, f"{app_name} should be gone, found {count} group(s)"


def test_feature_flags_did_not_leak_into_security_groups(db):
    # §7 feature flags (variants/packaging/pricelists/discount_per_line/
    # pricelist_mode) are tenant flags on product_settings, NOT security
    # groups. None may appear here.
    leaked = (
        db.query(SecurityGroup)
        .filter_by(app_name="products")
        .filter(
            SecurityGroup.name.ilike("%enabled%")
            | SecurityGroup.name.ilike("%packaging%")
            | SecurityGroup.name.ilike("%discount_per_line%")
            | SecurityGroup.name.ilike("%pricelist_mode%")
        )
        .count()
    )
    assert leaked == 0


def test_product_routes_wired_on_products_guards(db):
    """The guards stay, and that is what makes the app name still mean
    something: `products` is alive in the authz vocabulary, it just has no
    groups of its own."""
    from api.v1.products import controllers

    with open(controllers.__file__) as fh:
        body = fh.read()
    assert "require_products_read" in body
    assert "require_products_delete" in body
    # The retired guard aliases must be gone.
    assert "require_pricelists_" not in body
    assert "require_product_attributes_" not in body
