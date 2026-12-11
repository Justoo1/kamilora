"""tms: a species policy's weight unit is always stored, kg by default

QA round B (2026-10-12): "Weights in" left on "kg (default)" saved nothing,
so the Weights column read "—" and the policy reopened blank. Existing blanks
become kilograms, which is what a blank already meant everywhere it was read.

Revision ID: 3c7e1a9b5d24
Revises: 0f6c2d9e4b71
Create Date: 2026-10-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c7e1a9b5d24"
down_revision: str | Sequence[str] | None = "0f6c2d9e4b71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE tms_species_policies SET weight_unit = 'kilograms' "
        "WHERE weight_unit IS NULL"
    )
    op.alter_column(
        "tms_species_policies",
        "weight_unit",
        existing_type=sa.Enum("grams", "kilograms", name="tms_weight_unit"),
        nullable=False,
        server_default="kilograms",
    )


def downgrade() -> None:
    op.alter_column(
        "tms_species_policies",
        "weight_unit",
        existing_type=sa.Enum("grams", "kilograms", name="tms_weight_unit"),
        nullable=True,
        server_default=None,
    )
