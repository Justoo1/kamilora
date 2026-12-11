"""add product_settings.uom_enabled (UoM visibility flag)

Revision ID: a1c7d94e2f60
Revises: 64a37bee67e7
Create Date: 2026-08-12 16:20:00.000000

NAP-156. Odoo's uom.group_uom, as a tenant feature flag rather than a group.

Defaults TRUE, which is the opposite of most of its neighbours in the §7.1
flag block (packaging_enabled, pricelists_enabled, … all default FALSE). The
reason is that those flags gate features whose data does not exist yet, whereas
every tenant already has UoM and UoMCategory rows — the products seed lays them
down. A FALSE default would hide a screen that has real data on it the moment
this deploys.

That is the NAP-143 `excluded_index` failure exactly: a flag wired correctly
everywhere, defaulting to the value that empties the screen. Hence the
server_default here, not just the model-side default — existing rows have to
come out TRUE, and a model default never touches them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c7d94e2f60"
down_revision: str | Sequence[str] | None = "64a37bee67e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "product_settings",
        sa.Column(
            "uom_enabled", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("product_settings", "uom_enabled")
