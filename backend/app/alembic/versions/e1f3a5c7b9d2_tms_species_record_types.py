"""test_management: which health-record types do not apply to a species

Revision ID: e1f3a5c7b9d2
Revises: d6f8b0c2e4a7
Create Date: 2026-11-19 00:00:00.000000

Rodents are not vaccinated; staff asked not to be shown a Vaccinations table
for them (user feedback, 2026-11-19). One new column on the species policy:
the record types that do not apply, by the name the record routes use. Empty
for every existing policy, so nothing changes until somebody unticks a type.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e1f3a5c7b9d2"
down_revision: str | Sequence[str] | None = "d6f8b0c2e4a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tms_species_policies",
        sa.Column(
            "not_applicable_record_types",
            postgresql.ARRAY(sa.String(length=32)),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("tms_species_policies", "not_applicable_record_types")
