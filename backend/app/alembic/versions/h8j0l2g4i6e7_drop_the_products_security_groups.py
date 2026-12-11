"""drop the three products security groups (NAP-217)

Revision ID: h8j0l2g4i6e7
Revises: g7i9k1f3h5d6
Create Date: 2026-09-26

Product Admin / Manager / User mirrored the inventory tiers one for one, so
every user needed two grants to do one job — and forgetting the second gave
them a catalogue they could open and a category filter they could not.

``sync_security_groups`` logs orphaned groups and deliberately does not delete
them, so removing the roles from ``products/permissions.py`` would leave these
three in every existing database still granting rights. This is what actually
removes them.

Nothing is lost. Every products endpoint is guarded by ``require_products_*``,
which is ``require_any_permission(("products", …), ("inventory", …))``, and
``INVENTORY_EQUIVALENT`` maps all six products rights onto inventory ones —
including ``read_cost``/``update_cost``, which never had an inventory
counterpart and borrow from ``read``/``update``. Anyone who could do a thing
through a Product group can still do it through their Inventory one.

Memberships go first: ``user_groups`` has no cascade to lean on, and leaving
rows pointing at deleted groups is how a permission check starts throwing on a
join instead of returning False.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "h8j0l2g4i6e7"
down_revision: str | Sequence[str] | None = "g7i9k1f3h5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Named rather than matched on `app_name = 'products'`, so a tenant that has
# hand-made a products role of its own keeps it. Only the three this codebase
# created are removed.
_GROUPS = ("Product Admin", "Product Manager", "Product User")


def upgrade() -> None:
    names = ", ".join(f"'{n}'" for n in _GROUPS)

    op.execute(
        f"""
        DELETE FROM user_groups
        WHERE group_id IN (
            SELECT id FROM security_groups
            WHERE app_name = 'products' AND name IN ({names})
        )
        """
    )
    op.execute(
        f"""
        DELETE FROM security_groups
        WHERE app_name = 'products' AND name IN ({names})
        """
    )


def downgrade() -> None:
    """Recreates the groups, empty.

    Memberships are not restored: which users held which tier is not recorded
    anywhere once the rows are gone, and inventing an answer would hand people
    rights they may never have had. Re-granting is a deliberate act.

    Permissions match what `products/permissions.py` declared before NAP-217.
    """
    op.execute(
        """
        INSERT INTO security_groups (id, name, app_name, permissions, is_default)
        VALUES
          (gen_random_uuid(), 'Product Admin', 'products',
           'create,delete,read,read_cost,update,update_cost', false),
          (gen_random_uuid(), 'Product Manager', 'products',
           'create,read,read_cost,update,update_cost', false),
          (gen_random_uuid(), 'Product User', 'products', 'read', false)
        ON CONFLICT DO NOTHING
        """
    )
