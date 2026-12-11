"""merge heads: product RBAC sub-app merge + develop schema-drift repair

Two migration heads both branched off ``e5f6a7b8c9d0``:

  * ``e6f7a8b9c0d1`` (feature/products) — merge the product_attributes /
    product_pricelists RBAC sub-apps into a single ``products`` app. Touches
    only ``security_groups`` / ``user_groups``.
  * ``d3c6b8522f00`` (develop) — repair products schema drift; chained after
    ``a7c4d8e1f2b3`` (rename the products module app_name
    ``product_templates`` -> ``products``). Touches product tables, enum
    types, and the ``product_templates`` -> ``products`` app_name rename.

The two branches operate on disjoint state (the RBAC merge acts on the
``product_attributes`` / ``product_pricelists`` group rows; the develop branch
acts on product tables plus the ``product_templates`` group rows). The
``products`` group INSERTs in ``e6f7a8b9c0d1`` are ``ON CONFLICT (name) DO
NOTHING``, so they are safe in either apply order relative to the rename. This
is therefore a no-op merge that simply rejoins the history into a single head.

Revision ID: f7a8b9c0d1e2
Revises: d3c6b8522f00, e6f7a8b9c0d1
Create Date: 2026-07-29
"""

from collections.abc import Sequence

revision: str = "f7a8b9c0d1e2"
down_revision: str | Sequence[str] | None = ("d3c6b8522f00", "e6f7a8b9c0d1")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
