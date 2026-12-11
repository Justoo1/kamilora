"""School days on the school profile.

The weekdays a school teaches (0 = Monday … 6 = Sunday), Monday to Friday
unless the profile says otherwise. Timetables lay out these days; an
attendance register can only be taken on one of them.

Revision ID: 5c1e9a7b3d24
Revises: 1209ac96925d
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "5c1e9a7b3d24"
down_revision = "1209ac96925d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sch_settings",
        sa.Column(
            "school_days",
            postgresql.ARRAY(sa.SmallInteger()),
            nullable=False,
            server_default=sa.text("'{0,1,2,3,4}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("sch_settings", "school_days")
