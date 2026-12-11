"""PROD-108: chatter registration groundwork (§11 item 4).

No product model is registered yet; this only pins that the registration API is
importable, that it enforces the __chatter_model__ contract, and that `products`
is a real permission app chatter can inherit RBAC from.
"""

import pytest

from api.v1.security_groups.models import SecurityGroup


def test_chatter_registry_importable():
    from api.v1.chatter.registry import register_chatter_model  # noqa: F401

    assert callable(register_chatter_model)


def test_register_requires_chatter_model_key():
    from api.v1.chatter.registry import register_chatter_model

    class NoKey:
        pass

    with pytest.raises(ValueError):
        register_chatter_model(NoKey, app_name="products")


def test_products_is_still_a_real_app_without_groups_of_its_own(db):
    """products has no tiers since NAP-217 — the three it had mirrored the
    inventory ones and meant two grants for one job.

    The app name is still live in the authz vocabulary: `require_products_*`
    names it and accepts an inventory grant for it. What is gone is the set of
    groups, which is what this used to count.
    """
    from api.v1.products.dependencies import INVENTORY_EQUIVALENT

    # By NAME, not by count: the test suite hand-makes read-only products
    # groups of its own (see `product_user_headers`), so counting would be
    # asserting about the fixtures rather than about the config.
    names = {g.name for g in db.query(SecurityGroup).filter_by(app_name="products")}
    assert names.isdisjoint({"Product Admin", "Product Manager", "Product User"})
    # And the bridge that makes that survivable is intact.
    assert INVENTORY_EQUIVALENT["read"] == "read"
