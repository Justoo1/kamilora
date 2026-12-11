"""rename product_templates app_name to products

Revision ID: a7c4d8e1f2b3
Revises: e5f6a7b8c9d0
Create Date: 2026-07-29 09:00:00.000000

PROD-104 (2b5f881) renamed the `products` module's app_name from
`product_templates` to `products` but kept the group names identical
("Product Admin" / "Product Manager" / "Product User"). `security_groups.name`
is globally unique, and `sync_security_groups` matches existing rows by
`(name, app_name)`, so on boot it no longer recognized the old
`product_templates` rows as the same groups and tried to INSERT new ones under
app_name `products` — violating the unique constraint on `name` and crashing
the app at startup.

This updates the existing rows in place (same `id`, so `user_groups`
memberships are preserved) rather than deleting + recreating them.
`sync_security_groups` will correct the `permissions` string on the next boot
if it has changed.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a7c4d8e1f2b3'
down_revision: Union[str, Sequence[str], None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_GROUP_NAMES = ('Product Admin', 'Product Manager', 'Product User')


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE security_groups
        SET app_name = 'products'
        WHERE app_name = 'product_templates'
          AND name IN {_GROUP_NAMES}
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE security_groups
        SET app_name = 'product_templates'
        WHERE app_name = 'products'
          AND name IN {_GROUP_NAMES}
        """
    )
