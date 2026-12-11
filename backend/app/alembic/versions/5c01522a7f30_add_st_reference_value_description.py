"""add st_reference_value.description

Revision ID: 5c01522a7f30
Revises: 56ba45cc69af
Create Date: 2026-10-30 15:40:00.000000

Mirrors d5a8e3f1b724_add_chem_container_description.py: a container type's
description is maintained once on the container configuration and copied
onto a substance's `container_description` when that container is picked,
instead of being retyped per substance. `st_reference_value` is shared by
every substance_tracker pick-list domain, so this column is simply unused
(NULL) outside `container`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5c01522a7f30"
down_revision: str | Sequence[str] | None = "56ba45cc69af"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "st_reference_value",
        sa.Column("description", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("st_reference_value", "description")
