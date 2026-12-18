"""exam timetables and the room register

Kamilora Phase 12. ``sch_rooms``: the School's room register with seat
counts (classes and lessons keep their text rooms). ``exm_timetables``: a
term's exam timetable (draft or published); ``exm_sittings``: one paper at a
date and time; ``exm_sitting_classes``: the classes writing it, each with its
class subject, assessment and room; ``exm_sitting_invigilators``: teachers
watching it, in a room or across the sitting.

Revision ID: a9db3d3b8d1c
Revises: c4e6a8b0d2f3
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a9db3d3b8d1c"
down_revision: str | Sequence[str] | None = "c4e6a8b0d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS = sa.Enum("draft", "published", name="exm_timetable_status")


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
    op.create_table(
        "sch_rooms",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("seats", sa.Integer(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.CheckConstraint(
            "seats IS NULL OR (seats >= 1 AND seats <= 10000)",
            name="ck_sch_rooms_seats",
        ),
        *_base(),
    )
    _base_indexes("sch_rooms")
    op.create_index(
        "uq_sch_rooms_name",
        "sch_rooms",
        ["company_id", sa.text("lower(name)")],
        unique=True,
    )

    STATUS.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "exm_timetables",
        sa.Column("term_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("assessment_type_id", sa.UUID(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "draft", "published", name="exm_timetable_status", create_type=False
            ),
            nullable=False,
            server_default="draft",
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_id", sa.UUID(), nullable=True),
        sa.Column(
            "needs_publish",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.CheckConstraint("end_date >= start_date", name="ck_exm_timetables_dates"),
        sa.ForeignKeyConstraint(["term_id"], ["sch_terms.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["assessment_type_id"], ["exm_assessment_types.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["published_by_id"], ["users.id"], ondelete="SET NULL"),
        *_base(),
    )
    _base_indexes("exm_timetables")
    op.create_index("ix_exm_timetables_term_id", "exm_timetables", ["term_id"])
    op.create_index(
        "uq_exm_timetables_name",
        "exm_timetables",
        ["term_id", sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "exm_sittings",
        sa.Column("timetable_id", sa.UUID(), nullable=False),
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column("paper", sa.String(length=64), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.CheckConstraint("end_time > start_time", name="ck_exm_sittings_times"),
        sa.ForeignKeyConstraint(
            ["timetable_id"], ["exm_timetables.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"], ["sch_subjects.id"], ondelete="RESTRICT"
        ),
        *_base(),
    )
    _base_indexes("exm_sittings")
    op.create_index("ix_exm_sittings_timetable_id", "exm_sittings", ["timetable_id"])
    op.create_index("ix_exm_sittings_subject_id", "exm_sittings", ["subject_id"])
    op.create_index(
        "ix_exm_sittings_company_date", "exm_sittings", ["company_id", "date"]
    )

    op.create_table(
        "exm_sitting_classes",
        sa.Column("sitting_id", sa.UUID(), nullable=False),
        sa.Column("class_id", sa.UUID(), nullable=False),
        sa.Column("class_subject_id", sa.UUID(), nullable=False),
        sa.Column("assessment_id", sa.UUID(), nullable=True),
        sa.Column("room_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ["sitting_id"], ["exm_sittings.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["class_id"], ["sch_classes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["class_subject_id"], ["sch_class_subjects.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"], ["exm_assessments.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["room_id"], ["sch_rooms.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "sitting_id", "class_id", name="uq_exm_sitting_classes_class"
        ),
        *_base(),
    )
    _base_indexes("exm_sitting_classes")
    for col in (
        "sitting_id",
        "class_id",
        "class_subject_id",
        "assessment_id",
        "room_id",
    ):
        op.create_index(f"ix_exm_sitting_classes_{col}", "exm_sitting_classes", [col])

    op.create_table(
        "exm_sitting_invigilators",
        sa.Column("sitting_id", sa.UUID(), nullable=False),
        sa.Column("teacher_id", sa.UUID(), nullable=False),
        sa.Column("room_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ["sitting_id"], ["exm_sittings.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["teacher_id"], ["sch_teachers.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["room_id"], ["sch_rooms.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "sitting_id", "teacher_id", name="uq_exm_sitting_invigilators_teacher"
        ),
        *_base(),
    )
    _base_indexes("exm_sitting_invigilators")
    for col in ("sitting_id", "teacher_id", "room_id"):
        op.create_index(
            f"ix_exm_sitting_invigilators_{col}", "exm_sitting_invigilators", [col]
        )


def downgrade() -> None:
    op.drop_table("exm_sitting_invigilators")
    op.drop_table("exm_sitting_classes")
    op.drop_table("exm_sittings")
    op.drop_table("exm_timetables")
    STATUS.drop(op.get_bind(), checkfirst=True)
    op.drop_table("sch_rooms")
