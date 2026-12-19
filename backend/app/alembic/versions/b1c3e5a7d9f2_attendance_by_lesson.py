"""attendance by lesson

Kamilora Phase 13. ``att_settings``: how the school takes attendance (once a
day, by lesson, or both). ``att_lesson_registers``: one class's register for
one lesson (a period on a school day), with its subject and teacher kept on
it; ``att_lesson_lines``: a student's mark on it.
``att_registers.from_lessons``: the day's register worked out from the
lessons (each student's first lesson of the day).

Revision ID: b1c3e5a7d9f2
Revises: a9db3d3b8d1c
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b1c3e5a7d9f2"
down_revision: str | Sequence[str] | None = "a9db3d3b8d1c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MODE = sa.Enum("daily", "lesson", "both", name="att_mode")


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
    MODE.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "att_settings",
        sa.Column(
            "mode",
            postgresql.ENUM(name="att_mode", create_type=False),
            nullable=False,
            server_default="daily",
        ),
        sa.UniqueConstraint("company_id", name="uq_att_settings_company"),
        *_base(),
    )
    _base_indexes("att_settings")

    op.add_column(
        "att_registers",
        sa.Column(
            "from_lessons",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.create_table(
        "att_lesson_registers",
        sa.Column(
            "class_id",
            sa.UUID(),
            sa.ForeignKey("sch_classes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column(
            "period_id",
            sa.UUID(),
            sa.ForeignKey("sch_periods.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "term_id",
            sa.UUID(),
            sa.ForeignKey("sch_terms.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "class_subject_id",
            sa.UUID(),
            sa.ForeignKey("sch_class_subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "teacher_id",
            sa.UUID(),
            sa.ForeignKey("sch_teachers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "taken_by_id",
            sa.UUID(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.UniqueConstraint(
            "class_id", "date", "period_id", name="uq_att_lesson_registers_lesson"
        ),
        *_base(),
    )
    _base_indexes("att_lesson_registers")
    for column in (
        "class_id",
        "period_id",
        "term_id",
        "class_subject_id",
        "teacher_id",
        "taken_by_id",
    ):
        op.create_index(
            f"ix_att_lesson_registers_{column}", "att_lesson_registers", [column]
        )

    op.create_table(
        "att_lesson_lines",
        sa.Column(
            "register_id",
            sa.UUID(),
            sa.ForeignKey("att_lesson_registers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            sa.UUID(),
            sa.ForeignKey("sch_students.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="att_status", create_type=False),
            nullable=False,
        ),
        sa.Column("minutes_late", sa.SmallInteger(), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("guardian_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "register_id", "student_id", name="uq_att_lesson_lines_register_student"
        ),
        sa.CheckConstraint(
            "minutes_late IS NULL OR (minutes_late >= 0 AND minutes_late <= 600)",
            name="ck_att_lesson_lines_minutes_late",
        ),
        sa.CheckConstraint(
            "minutes_late IS NULL OR status = 'late'",
            name="ck_att_lesson_lines_minutes_late_status",
        ),
        *_base(),
    )
    _base_indexes("att_lesson_lines")
    op.create_index(
        "ix_att_lesson_lines_register_id", "att_lesson_lines", ["register_id"]
    )
    op.create_index(
        "ix_att_lesson_lines_student_id", "att_lesson_lines", ["student_id"]
    )


def downgrade() -> None:
    op.drop_table("att_lesson_lines")
    op.drop_table("att_lesson_registers")
    op.drop_column("att_registers", "from_lessons")
    op.drop_table("att_settings")
    MODE.drop(op.get_bind(), checkfirst=True)
