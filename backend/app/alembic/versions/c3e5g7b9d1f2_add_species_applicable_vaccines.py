"""which vaccines a species is given

Revision ID: c3e5g7b9d1f2
Revises: b2d4f6a8c0e1
Create Date: 2026-09-17

The addon's `is_primate`: a computed Boolean that tested
`species.name.lower() not in ['dog', 'cat', 'ferret']` and hid the Rabies tab
when it came out true. Three hardcoded English species names decide nothing
correctly the first time a colony records "Beagle Dog" or "Canine", and the
shape could only ever answer one question about one vaccine.

Stored per species instead, as the list of `VaccineType` values that apply.

**Nullable, and NULL means "not narrowed".** Every existing row keeps behaving
exactly as it does today and nothing is backfilled — a tenant that never opens
the species policy screen sees no change. An empty list is the deliberate
answer "none of them", which is a different statement from "nobody has said".

`ARRAY(String)` rather than an array of the `tms_vaccine_type` enum: adding a
value to a Postgres enum used inside an array type is a migration this table
does not need to force on whoever adds the third vaccine. The values are
validated against the enum in the Pydantic schema.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c3e5g7b9d1f2"
down_revision: str | Sequence[str] | None = "b2d4f6a8c0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "tms_species_policies",
        sa.Column(
            "applicable_vaccines",
            postgresql.ARRAY(sa.String(length=32)),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tms_species_policies", "applicable_vaccines")
