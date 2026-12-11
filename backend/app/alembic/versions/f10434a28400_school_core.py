"""school core: years, terms, curriculum, teachers, students, guardians, classes

Kamilora Phase 2, the EduTrac port's base: every ``sch_*`` table of
``api/v1/school/models.py``. New tables only; nothing existing changes.

Revision ID: f10434a28400
Revises: c460599ec62b
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f10434a28400"
down_revision: str | Sequence[str] | None = "c460599ec62b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)

_ENUMS = {
    "sch_gender": ("male", "female"),
    "sch_student_status": ("active", "graduated", "transferred", "withdrawn"),
    "sch_guardian_relationship": (
        "father",
        "mother",
        "guardian",
        "grandparent",
        "sibling",
        "other",
    ),
    "sch_enrollment_status": (
        "active",
        "promoted",
        "repeated",
        "moved",
        "left",
        "completed",
    ),
}


def _enum(name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*_ENUMS[name], name=name, create_type=False)


def _base() -> list[sa.Column]:
    """``BaseModel``'s columns: id, timestamps, company_id."""
    return [
        sa.Column("id", UUID, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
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


def _bool(name: str, default: bool) -> sa.Column:
    return sa.Column(
        name,
        sa.Boolean(),
        nullable=False,
        server_default=sa.text("true" if default else "false"),
    )


def upgrade() -> None:
    bind = op.get_bind()
    for name in _ENUMS:
        postgresql.ENUM(*_ENUMS[name], name=name).create(bind, checkfirst=True)

    op.create_table(
        "sch_academic_years",
        *_base(),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        _bool("is_current", False),
        sa.UniqueConstraint("company_id", "name", name="uq_sch_academic_years_name"),
        sa.CheckConstraint("end_date > start_date", name="ck_sch_academic_years_dates"),
    )
    _base_indexes("sch_academic_years")
    op.create_index(
        "uq_sch_academic_years_current",
        "sch_academic_years",
        ["company_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )

    op.create_table(
        "sch_terms",
        *_base(),
        sa.Column(
            "academic_year_id",
            UUID,
            sa.ForeignKey("sch_academic_years.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        _bool("is_current", False),
        sa.UniqueConstraint("academic_year_id", "sequence", name="uq_sch_terms_year_sequence"),
        sa.UniqueConstraint("academic_year_id", "name", name="uq_sch_terms_year_name"),
        sa.CheckConstraint("end_date > start_date", name="ck_sch_terms_dates"),
        sa.CheckConstraint("sequence >= 1", name="ck_sch_terms_sequence"),
    )
    _base_indexes("sch_terms")
    op.create_index("ix_sch_terms_academic_year_id", "sch_terms", ["academic_year_id"])
    op.create_index(
        "uq_sch_terms_current",
        "sch_terms",
        ["company_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )

    op.create_table(
        "sch_grade_levels",
        *_base(),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        _bool("is_active", True),
        sa.UniqueConstraint("company_id", "name", name="uq_sch_grade_levels_name"),
    )
    _base_indexes("sch_grade_levels")

    op.create_table(
        "sch_subjects",
        *_base(),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        _bool("is_core", True),
        _bool("is_active", True),
        sa.UniqueConstraint("company_id", "code", name="uq_sch_subjects_code"),
    )
    _base_indexes("sch_subjects")

    op.create_table(
        "sch_programmes",
        *_base(),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("department", sa.String(128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        _bool("is_active", True),
        sa.UniqueConstraint("company_id", "code", name="uq_sch_programmes_code"),
    )
    _base_indexes("sch_programmes")

    op.create_table(
        "sch_programme_subjects",
        sa.Column(
            "programme_id",
            UUID,
            sa.ForeignKey("sch_programmes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "subject_id",
            UUID,
            sa.ForeignKey("sch_subjects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    op.create_table(
        "sch_teachers",
        *_base(),
        sa.Column(
            "employee_id",
            UUID,
            sa.ForeignKey("employees.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _bool("is_active", True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("company_id", "employee_id", name="uq_sch_teachers_employee"),
    )
    _base_indexes("sch_teachers")

    op.create_table(
        "sch_students",
        *_base(),
        sa.Column("student_number", sa.String(32), nullable=False),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("middle_name", sa.String(100), nullable=True),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("gender", _enum("sch_gender"), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("admission_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            _enum("sch_student_status"),
            nullable=False,
            server_default="active",
        ),
        sa.Column("left_on", sa.Date(), nullable=True),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("phone", sa.String(32), nullable=True),
        sa.Column("address", sa.String(255), nullable=True),
        sa.Column("city", sa.String(100), nullable=True),
        sa.Column("previous_school", sa.String(200), nullable=True),
        sa.Column("medical_notes", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("company_id", "student_number", name="uq_sch_students_number"),
    )
    _base_indexes("sch_students")
    op.create_index(
        "ix_sch_students_company_last_name", "sch_students", ["company_id", "last_name"]
    )

    op.create_table(
        "sch_guardian_links",
        *_base(),
        sa.Column(
            "student_id",
            UUID,
            sa.ForeignKey("sch_students.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "partner_id",
            UUID,
            sa.ForeignKey("partners.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "relationship_type", _enum("sch_guardian_relationship"), nullable=False
        ),
        _bool("is_primary", False),
        _bool("is_emergency_contact", True),
        sa.UniqueConstraint(
            "student_id", "partner_id", name="uq_sch_guardian_links_student_partner"
        ),
    )
    _base_indexes("sch_guardian_links")
    op.create_index("ix_sch_guardian_links_student_id", "sch_guardian_links", ["student_id"])
    op.create_index("ix_sch_guardian_links_partner_id", "sch_guardian_links", ["partner_id"])
    op.create_index(
        "uq_sch_guardian_links_primary",
        "sch_guardian_links",
        ["student_id"],
        unique=True,
        postgresql_where=sa.text("is_primary"),
    )

    op.create_table(
        "sch_classes",
        *_base(),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column(
            "academic_year_id",
            UUID,
            sa.ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "grade_level_id",
            UUID,
            sa.ForeignKey("sch_grade_levels.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "programme_id",
            UUID,
            sa.ForeignKey("sch_programmes.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "class_teacher_id",
            UUID,
            sa.ForeignKey("sch_teachers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("room", sa.String(64), nullable=True),
        sa.UniqueConstraint(
            "company_id", "academic_year_id", "name", name="uq_sch_classes_year_name"
        ),
        sa.CheckConstraint("capacity IS NULL OR capacity >= 1", name="ck_sch_classes_capacity"),
    )
    _base_indexes("sch_classes")
    op.create_index("ix_sch_classes_academic_year_id", "sch_classes", ["academic_year_id"])
    op.create_index("ix_sch_classes_grade_level_id", "sch_classes", ["grade_level_id"])

    op.create_table(
        "sch_class_subjects",
        *_base(),
        sa.Column(
            "class_id",
            UUID,
            sa.ForeignKey("sch_classes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "subject_id",
            UUID,
            sa.ForeignKey("sch_subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "teacher_id",
            UUID,
            sa.ForeignKey("sch_teachers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("periods_per_week", sa.Integer(), nullable=True),
        sa.UniqueConstraint("class_id", "subject_id", name="uq_sch_class_subjects"),
        sa.CheckConstraint(
            "periods_per_week IS NULL OR (periods_per_week >= 0 AND periods_per_week <= 60)",
            name="ck_sch_class_subjects_periods",
        ),
    )
    _base_indexes("sch_class_subjects")
    op.create_index("ix_sch_class_subjects_class_id", "sch_class_subjects", ["class_id"])
    op.create_index("ix_sch_class_subjects_subject_id", "sch_class_subjects", ["subject_id"])
    op.create_index("ix_sch_class_subjects_teacher_id", "sch_class_subjects", ["teacher_id"])

    op.create_table(
        "sch_enrollments",
        *_base(),
        sa.Column(
            "class_id",
            UUID,
            sa.ForeignKey("sch_classes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            UUID,
            sa.ForeignKey("sch_students.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "academic_year_id",
            UUID,
            sa.ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "status",
            _enum("sch_enrollment_status"),
            nullable=False,
            server_default="active",
        ),
        sa.Column("enrolled_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.UniqueConstraint(
            "class_id", "student_id", name="uq_sch_enrollments_class_student"
        ),
        sa.CheckConstraint(
            "ended_on IS NULL OR ended_on >= enrolled_on", name="ck_sch_enrollments_dates"
        ),
    )
    _base_indexes("sch_enrollments")
    op.create_index("ix_sch_enrollments_class_id", "sch_enrollments", ["class_id"])
    op.create_index("ix_sch_enrollments_student_id", "sch_enrollments", ["student_id"])
    op.create_index(
        "ix_sch_enrollments_academic_year_id", "sch_enrollments", ["academic_year_id"]
    )
    op.create_index(
        "uq_sch_enrollments_active",
        "sch_enrollments",
        ["student_id", "academic_year_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "sch_settings",
        *_base(),
        sa.Column("school_type", sa.String(64), nullable=True),
        sa.Column("school_code", sa.String(32), nullable=True),
        sa.Column("motto", sa.String(200), nullable=True),
        sa.Column("region", sa.String(100), nullable=True),
        sa.Column("district", sa.String(100), nullable=True),
        sa.Column("established_year", sa.Integer(), nullable=True),
        sa.UniqueConstraint("company_id", name="uq_sch_settings_company"),
    )
    _base_indexes("sch_settings")


def downgrade() -> None:
    for table in (
        "sch_settings",
        "sch_enrollments",
        "sch_class_subjects",
        "sch_classes",
        "sch_guardian_links",
        "sch_students",
        "sch_teachers",
        "sch_programme_subjects",
        "sch_programmes",
        "sch_subjects",
        "sch_grade_levels",
        "sch_terms",
        "sch_academic_years",
    ):
        op.drop_table(table)
    bind = op.get_bind()
    for name in reversed(list(_ENUMS)):
        postgresql.ENUM(name=name).drop(bind, checkfirst=True)
