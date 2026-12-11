"""deviation_tracker — the legacy deviation fields Kamilora was missing

Revision ID: e8b0c2d4f6a9
Revises: d4f6a8c0e2b5
Create Date: 2026-11-26 14:00:00.000000

The Odoo addon's Study Director (SD), Responsible Party, Assigned To and
Date Completed, as columns on `dvt_deviation`. Existing rows get the two that
can be worked out: Date Completed from when they closed (in the company's
time zone), and the Study Director from their study (except a method
deviation, where legacy never filled it in).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e8b0c2d4f6a9"
down_revision: str | Sequence[str] | None = "d4f6a8c0e2b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER_COLUMNS = ("study_director_id", "responsible_party_id", "assigned_to_id")


def upgrade() -> None:
    for column in USER_COLUMNS:
        op.add_column(
            "dvt_deviation",
            sa.Column(column, postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            f"dvt_deviation_{column}_fkey",
            "dvt_deviation",
            "users",
            [column],
            ["id"],
            ondelete="SET NULL",
        )
    op.add_column(
        "dvt_deviation", sa.Column("date_completed", sa.Date(), nullable=True)
    )

    op.execute(
        """
        UPDATE dvt_deviation d
        SET date_completed = (d.closed_at AT TIME ZONE COALESCE(c.timezone, 'UTC'))::date
        FROM companies c
        WHERE c.id = d.company_id AND d.closed_at IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE dvt_deviation d
        SET study_director_id = s.study_director_id
        FROM sr_study s
        WHERE s.id = d.study_id
          AND d.study_director_id IS NULL
          AND d.secondary_classification IS DISTINCT FROM 'method'
        """
    )


def downgrade() -> None:
    op.drop_column("dvt_deviation", "date_completed")
    for column in reversed(USER_COLUMNS):
        op.drop_constraint(
            f"dvt_deviation_{column}_fkey", "dvt_deviation", type_="foreignkey"
        )
        op.drop_column("dvt_deviation", column)
