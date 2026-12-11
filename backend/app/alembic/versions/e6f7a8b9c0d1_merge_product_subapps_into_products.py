"""Merge product_attributes + product_pricelists RBAC into the products app.

Reverses the D-11/D-12 three-sub-app split. The product module is one Inventory
surface, so splitting authz across `products` / `product_attributes` /
`product_pricelists` only produced cross-app 403s (a Product User couldn't read
the category filter). Attributes/values/categories/UoM config and pricelists now
fold into the three `products` tiers.

Upgrade: ensure the products groups exist, re-point every membership from the six
retired groups onto the matching products tier (Admin/Manager/User), then delete
the orphaned `product_attributes` / `product_pricelists` security groups (their
user_groups rows cascade-delete). Boot-sync no longer recreates them
(APP_PERMISSIONS collapsed to `products`).

Downgrade recreates the six groups and copies memberships back from the products
tier (reverse-scope approximation — mirrors e84a162b7c93 / c3d4e5f6a7b8).

Revision ID: e6f7a8b9c0d1
Revises: e5f6a7b8c9d0
Create Date: 2026-07-29
"""

from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None

# products groups (must match APP_PERMISSIONS in api/v1/products/permissions.py).
_PRODUCTS_GROUPS = [
    ("Product Admin", "read,create,update,delete,read_cost,update_cost"),
    ("Product Manager", "read,create,update,read_cost,update_cost"),
    ("Product User", "read"),
]

# retired group name -> products tier to inherit its members.
_OLD_TO_PRODUCTS = [
    ("Product Attribute Admin", "Product Admin"),
    ("Product Attribute Manager", "Product Manager"),
    ("Product Attribute User", "Product User"),
    ("Pricelist Admin", "Product Admin"),
    ("Pricelist Manager", "Product Manager"),
    ("Pricelist User", "Product User"),
]

# retired groups, for downgrade recreation: (app_name, name, permissions).
_OLD_GROUPS = [
    ("product_attributes", "Product Attribute Admin", "read,create,update,delete"),
    ("product_attributes", "Product Attribute Manager", "read,create,update"),
    ("product_attributes", "Product Attribute User", "read"),
    ("product_pricelists", "Pricelist Admin", "read,create,update,delete"),
    ("product_pricelists", "Pricelist Manager", "read,create,update"),
    ("product_pricelists", "Pricelist User", "read"),
]


def upgrade() -> None:
    # 1. Ensure the products groups exist (idempotent vs sync_security_groups).
    for name, permissions in _PRODUCTS_GROUPS:
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{name}', 'products', '{permissions}', NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """
        )

    # 2. Re-point memberships onto the matching products tier (skip duplicates).
    for old_name, new_name in _OLD_TO_PRODUCTS:
        op.execute(
            f"""
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, new_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups old_g ON old_g.id = ug.group_id
            JOIN security_groups new_g ON new_g.name = '{new_name}'
            WHERE old_g.name = '{old_name}'
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug2
                  WHERE ug2.user_id = ug.user_id AND ug2.group_id = new_g.id
              )
            """
        )

    # 3. Delete the retired groups. user_groups rows cascade-delete via FK.
    op.execute(
        "DELETE FROM security_groups "
        "WHERE app_name IN ('product_attributes', 'product_pricelists')"
    )


def downgrade() -> None:
    # Recreate the six retired groups.
    for app_name, name, permissions in _OLD_GROUPS:
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{name}', '{app_name}', '{permissions}', NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """
        )

    # Copy products-tier memberships back onto each retired group of that tier.
    for old_name, new_name in _OLD_TO_PRODUCTS:
        op.execute(
            f"""
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, old_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups new_g ON new_g.id = ug.group_id
            JOIN security_groups old_g ON old_g.name = '{old_name}'
            WHERE new_g.name = '{new_name}'
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug2
                  WHERE ug2.user_id = ug.user_id AND ug2.group_id = old_g.id
              )
            """
        )
