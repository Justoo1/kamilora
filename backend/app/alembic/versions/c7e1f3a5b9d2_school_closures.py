"""School closures: holidays, breaks and other days the school is shut.

``sch_closures`` holds a name and a date range (both ends count). A register
can't be taken on a closure day, and publishing a term's timetable leaves
closure days off the teachers' calendars.

Revision ID: c7e1f3a5b9d2
Revises: a4b6c8d0e2f1
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c7e1f3a5b9d2"
down_revision = "a4b6c8d0e2f1"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "sch_closures",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "company_id",
            UUID,
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("note", sa.String(255), nullable=True),
        sa.CheckConstraint("end_date >= start_date", name="ck_sch_closures_dates"),
    )
    op.create_index("ix_sch_closures_id", "sch_closures", ["id"])
    op.create_index("ix_sch_closures_company_id", "sch_closures", ["company_id"])
    op.create_index(
        "ix_sch_closures_dates",
        "sch_closures",
        ["company_id", "start_date", "end_date"],
    )


def downgrade() -> None:
    op.drop_table("sch_closures")
