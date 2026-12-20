"""timetable generation

Kamilora Phase 14. ``sch_timetable_slots.pinned``: a lesson the generator
keeps where it is. ``sch_class_subjects.double_periods`` and ``room``: the
double periods a subject asks for in a class, and the room its lessons use.
``sch_teacher_unavailable``: the times a teacher can't teach.
``sch_timetable_runs``: a term's generated proposal (at most one a term).

Revision ID: c2d4f6a8b0e3
Revises: b1c3e5a7d9f2
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c2d4f6a8b0e3"
down_revision: str | Sequence[str] | None = "b1c3e5a7d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RUN_STATUS = sa.Enum(
    "queued", "running", "done", "failed", name="sch_timetable_run_status"
)


def _base() -> list:
    """The columns every ``BaseModel`` table has."""
    return [
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    ]


def _base_indexes(table: str) -> None:
    op.create_index(f"ix_{table}_id", table, ["id"], unique=False)
    op.create_index(f"ix_{table}_company_id", table, ["company_id"], unique=False)


def upgrade() -> None:
    op.add_column(
        "sch_timetable_slots",
        sa.Column(
            "pinned", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "sch_class_subjects",
        sa.Column(
            "double_periods", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "sch_class_subjects", sa.Column("room", sa.String(length=64), nullable=True)
    )
    op.create_check_constraint(
        "ck_sch_class_subjects_doubles",
        "sch_class_subjects",
        "double_periods >= 0 AND double_periods <= 30",
    )

    op.create_table(
        "sch_teacher_unavailable",
        *_base(),
        sa.Column("teacher_id", sa.UUID(), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("period_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["teacher_id"], ["sch_teachers.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["period_id"], ["sch_periods.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "teacher_id", "weekday", "period_id", name="uq_sch_teacher_unavailable"
        ),
        sa.CheckConstraint(
            "weekday >= 0 AND weekday <= 6", name="ck_sch_teacher_unavailable_weekday"
        ),
    )
    _base_indexes("sch_teacher_unavailable")
    op.create_index(
        "ix_sch_teacher_unavailable_teacher_id",
        "sch_teacher_unavailable",
        ["teacher_id"],
    )

    RUN_STATUS.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "sch_timetable_runs",
        *_base(),
        sa.Column("term_id", sa.UUID(), nullable=False),
        sa.Column("class_ids", postgresql.ARRAY(sa.UUID()), nullable=False),
        sa.Column(
            "options",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="sch_timetable_run_status", create_type=False),
            nullable=False,
        ),
        sa.Column("requested_by_id", sa.UUID(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("proposal", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["term_id"], ["sch_terms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("term_id", name="uq_sch_timetable_runs_term"),
    )
    _base_indexes("sch_timetable_runs")


def downgrade() -> None:
    op.drop_table("sch_timetable_runs")
    RUN_STATUS.drop(op.get_bind(), checkfirst=True)
    op.drop_table("sch_teacher_unavailable")
    op.drop_constraint(
        "ck_sch_class_subjects_doubles", "sch_class_subjects", type_="check"
    )
    op.drop_column("sch_class_subjects", "room")
    op.drop_column("sch_class_subjects", "double_periods")
    op.drop_column("sch_timetable_slots", "pinned")
