"""When a term's timetable last changed and was last published.

``sch_terms.timetable_changed_at`` moves on every saved or copied lesson
change; ``timetable_published_at`` when the term's lessons are put on
teachers' calendars. Changed after published = the calendars are out of date,
which every view of the timetable can now say, not only the save that caused it.

Revision ID: a4b6c8d0e2f1
Revises: 8d2f4a6c0e13
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "a4b6c8d0e2f1"
down_revision = "8d2f4a6c0e13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sch_terms",
        sa.Column("timetable_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "sch_terms",
        sa.Column("timetable_published_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sch_terms", "timetable_published_at")
    op.drop_column("sch_terms", "timetable_changed_at")
