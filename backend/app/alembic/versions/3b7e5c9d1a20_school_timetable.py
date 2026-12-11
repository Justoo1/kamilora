"""school timetable: periods and timetable slots

Kamilora Phase 3: the school day's periods (``sch_periods``) and each class's
weekly grid of lessons per term (``sch_timetable_slots``). New tables only;
nothing existing changes. A teacher or a room is in one class at a time per
term, weekday and period (two partial unique indexes back up the service's
check, which names the clash).

Revision ID: 3b7e5c9d1a20
Revises: 5c1e9a7b3d24
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3b7e5c9d1a20"
down_revision: str | Sequence[str] | None = "5c1e9a7b3d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def _base() -> list[sa.Column]:
    """``BaseModel``'s columns: id, timestamps, company_id."""
    return [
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
    ]


def _base_indexes(table: str) -> None:
    op.create_index(f"ix_{table}_id", table, ["id"])
    op.create_index(f"ix_{table}_company_id", table, ["company_id"])


def upgrade() -> None:
    op.create_table(
        "sch_periods",
        *_base(),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column(
            "is_break", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("company_id", "name", name="uq_sch_periods_name"),
        sa.UniqueConstraint("company_id", "sequence", name="uq_sch_periods_sequence"),
        sa.CheckConstraint("sequence >= 1", name="ck_sch_periods_sequence"),
        sa.CheckConstraint("end_time > start_time", name="ck_sch_periods_times"),
    )
    _base_indexes("sch_periods")

    op.create_table(
        "sch_timetable_slots",
        *_base(),
        sa.Column(
            "class_id",
            UUID,
            sa.ForeignKey("sch_classes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "term_id",
            UUID,
            sa.ForeignKey("sch_terms.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column(
            "period_id",
            UUID,
            sa.ForeignKey("sch_periods.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "class_subject_id",
            UUID,
            sa.ForeignKey("sch_class_subjects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "teacher_id",
            UUID,
            sa.ForeignKey("sch_teachers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("room", sa.String(64), nullable=True),
        sa.UniqueConstraint(
            "class_id",
            "term_id",
            "weekday",
            "period_id",
            name="uq_sch_timetable_slots_cell",
        ),
        sa.CheckConstraint(
            "weekday >= 0 AND weekday <= 6", name="ck_sch_timetable_slots_weekday"
        ),
    )
    _base_indexes("sch_timetable_slots")
    for column in (
        "class_id",
        "term_id",
        "period_id",
        "class_subject_id",
        "teacher_id",
    ):
        op.create_index(
            f"ix_sch_timetable_slots_{column}", "sch_timetable_slots", [column]
        )
    op.create_index(
        "uq_sch_timetable_slots_teacher",
        "sch_timetable_slots",
        ["term_id", "weekday", "period_id", "teacher_id"],
        unique=True,
        postgresql_where=sa.text("teacher_id IS NOT NULL"),
    )
    op.create_index(
        "uq_sch_timetable_slots_room",
        "sch_timetable_slots",
        ["company_id", "term_id", "weekday", "period_id", sa.text("lower(room)")],
        unique=True,
        postgresql_where=sa.text("room IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_table("sch_timetable_slots")
    op.drop_table("sch_periods")
