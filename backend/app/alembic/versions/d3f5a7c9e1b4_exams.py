"""exams: assessments, scores, grading scales and term reports; electives

Kamilora Phase 4: every ``exm_*`` table of ``api/v1/exams/models.py``, and
``sch_student_subjects`` (a student taking an elective class subject) in
``school``. New tables and enums; nothing existing changes.

Revision ID: d3f5a7c9e1b4
Revises: e2a4c6e8f0b3
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d3f5a7c9e1b4"
down_revision: str | Sequence[str] | None = "e2a4c6e8f0b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUMS = (
    "exm_component",
    "exm_comment_kind",
    "exm_report_status",
    "exm_score_status",
)

TABLES = (
    "exm_scores",
    "sch_student_subjects",
    "exm_student_reports",
    "exm_assessments",
    "exm_report_sets",
    "exm_settings",
    "exm_scale_grade_levels",
    "exm_scale_aggregate_subjects",
    "exm_grade_bands",
    "exm_grading_scales",
    "exm_comment_templates",
    "exm_assessment_types",
)


def upgrade() -> None:
    op.create_table(
        "exm_assessment_types",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "component",
            sa.Enum("class_score", "exam", name="exm_component"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), server_default="10", nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        op.f("ix_exm_assessment_types_company_id"),
        "exm_assessment_types",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_assessment_types_id"), "exm_assessment_types", ["id"], unique=False
    )

    op.create_index(
        "uq_exm_assessment_types_name",
        "exm_assessment_types",
        ["company_id", sa.literal_column("lower(name)")],
        unique=True,
    )

    op.create_table(
        "exm_comment_templates",
        sa.Column(
            "kind",
            sa.Enum("class_teacher", "head", name="exm_comment_kind"),
            nullable=False,
        ),
        sa.Column("min_average", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("max_average", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("body", sa.String(length=500), nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "min_average >= 0 AND max_average <= 100 AND max_average >= min_average",
            name="ck_exm_comment_templates_range",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        op.f("ix_exm_comment_templates_company_id"),
        "exm_comment_templates",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_comment_templates_id"),
        "exm_comment_templates",
        ["id"],
        unique=False,
    )

    op.create_table(
        "exm_grading_scales",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column(
            "show_aggregate",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "aggregate_best_of", sa.SmallInteger(), server_default="0", nullable=False
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "aggregate_best_of >= 0 AND aggregate_best_of <= 20",
            name="ck_exm_grading_scales_best_of",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        op.f("ix_exm_grading_scales_company_id"),
        "exm_grading_scales",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_grading_scales_id"), "exm_grading_scales", ["id"], unique=False
    )

    op.create_index(
        "uq_exm_grading_scales_name",
        "exm_grading_scales",
        ["company_id", sa.literal_column("lower(name)")],
        unique=True,
    )

    op.create_table(
        "exm_grade_bands",
        sa.Column("scale_id", sa.UUID(), nullable=False),
        sa.Column("grade", sa.String(length=8), nullable=False),
        sa.Column("min_score", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("interpretation", sa.String(length=64), nullable=True),
        sa.Column("points", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "min_score >= 0 AND min_score < 100", name="ck_exm_grade_bands_min"
        ),
        sa.CheckConstraint(
            "points IS NULL OR (points >= 0 AND points <= 100)",
            name="ck_exm_grade_bands_points",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["scale_id"], ["exm_grading_scales.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scale_id", "min_score", name="uq_exm_grade_bands_min"),
    )

    op.create_index(
        op.f("ix_exm_grade_bands_company_id"),
        "exm_grade_bands",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_grade_bands_id"), "exm_grade_bands", ["id"], unique=False
    )

    op.create_index(
        op.f("ix_exm_grade_bands_scale_id"),
        "exm_grade_bands",
        ["scale_id"],
        unique=False,
    )

    op.create_index(
        "uq_exm_grade_bands_grade",
        "exm_grade_bands",
        ["scale_id", sa.literal_column("lower(grade)")],
        unique=True,
    )

    op.create_table(
        "exm_scale_aggregate_subjects",
        sa.Column("scale_id", sa.UUID(), nullable=False),
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["scale_id"], ["exm_grading_scales.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"], ["sch_subjects.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("scale_id", "subject_id"),
    )

    op.create_table(
        "exm_scale_grade_levels",
        sa.Column("scale_id", sa.UUID(), nullable=False),
        sa.Column("grade_level_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["grade_level_id"], ["sch_grade_levels.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["scale_id"], ["exm_grading_scales.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("grade_level_id", name="uq_exm_scale_grade_levels_level"),
    )

    op.create_index(
        op.f("ix_exm_scale_grade_levels_company_id"),
        "exm_scale_grade_levels",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_scale_grade_levels_id"),
        "exm_scale_grade_levels",
        ["id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_scale_grade_levels_scale_id"),
        "exm_scale_grade_levels",
        ["scale_id"],
        unique=False,
    )

    op.create_table(
        "exm_settings",
        sa.Column(
            "class_score_weight", sa.SmallInteger(), server_default="30", nullable=False
        ),
        sa.Column(
            "exam_weight", sa.SmallInteger(), server_default="70", nullable=False
        ),
        sa.Column(
            "pass_mark",
            sa.Numeric(precision=5, scale=2),
            server_default="50",
            nullable=False,
        ),
        sa.Column("default_scale_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "class_score_weight >= 0 AND exam_weight >= 0 AND class_score_weight + exam_weight = 100",
            name="ck_exm_settings_weights",
        ),
        sa.CheckConstraint(
            "pass_mark >= 0 AND pass_mark <= 100", name="ck_exm_settings_pass_mark"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["default_scale_id"], ["exm_grading_scales.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_exm_settings_company"),
    )

    op.create_index(
        op.f("ix_exm_settings_company_id"), "exm_settings", ["company_id"], unique=False
    )

    op.create_index(op.f("ix_exm_settings_id"), "exm_settings", ["id"], unique=False)

    op.create_table(
        "exm_report_sets",
        sa.Column("class_id", sa.UUID(), nullable=False),
        sa.Column("term_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("draft", "published", name="exm_report_status"),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["class_id"], ["sch_classes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["published_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["term_id"], ["sch_terms.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "class_id", "term_id", name="uq_exm_report_sets_class_term"
        ),
    )

    op.create_index(
        op.f("ix_exm_report_sets_class_id"),
        "exm_report_sets",
        ["class_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_report_sets_company_id"),
        "exm_report_sets",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_report_sets_id"), "exm_report_sets", ["id"], unique=False
    )

    op.create_index(
        op.f("ix_exm_report_sets_term_id"), "exm_report_sets", ["term_id"], unique=False
    )

    op.create_table(
        "exm_assessments",
        sa.Column("class_id", sa.UUID(), nullable=False),
        sa.Column("class_subject_id", sa.UUID(), nullable=False),
        sa.Column("term_id", sa.UUID(), nullable=False),
        sa.Column("type_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("date", sa.Date(), nullable=True),
        sa.Column("max_marks", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "max_marks > 0 AND max_marks <= 1000", name="ck_exm_assessments_max_marks"
        ),
        sa.ForeignKeyConstraint(["class_id"], ["sch_classes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["class_subject_id"], ["sch_class_subjects.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["term_id"], ["sch_terms.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["type_id"], ["exm_assessment_types.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        op.f("ix_exm_assessments_class_id"),
        "exm_assessments",
        ["class_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_assessments_class_subject_id"),
        "exm_assessments",
        ["class_subject_id"],
        unique=False,
    )

    op.create_index(
        "ix_exm_assessments_class_term",
        "exm_assessments",
        ["class_id", "term_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_assessments_company_id"),
        "exm_assessments",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_assessments_id"), "exm_assessments", ["id"], unique=False
    )

    op.create_index(
        op.f("ix_exm_assessments_term_id"), "exm_assessments", ["term_id"], unique=False
    )

    op.create_index(
        op.f("ix_exm_assessments_type_id"), "exm_assessments", ["type_id"], unique=False
    )

    op.create_index(
        "uq_exm_assessments_name",
        "exm_assessments",
        ["class_subject_id", "term_id", sa.literal_column("lower(name)")],
        unique=True,
    )

    op.create_table(
        "exm_student_reports",
        sa.Column("report_set_id", sa.UUID(), nullable=False),
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("conduct", sa.String(length=100), nullable=True),
        sa.Column("attitude", sa.String(length=100), nullable=True),
        sa.Column("interest", sa.String(length=100), nullable=True),
        sa.Column("class_teacher_comment", sa.String(length=500), nullable=True),
        sa.Column("head_comment", sa.String(length=500), nullable=True),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["report_set_id"], ["exm_report_sets.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "report_set_id", "student_id", name="uq_exm_student_reports_set_student"
        ),
    )

    op.create_index(
        op.f("ix_exm_student_reports_company_id"),
        "exm_student_reports",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_student_reports_id"), "exm_student_reports", ["id"], unique=False
    )

    op.create_index(
        op.f("ix_exm_student_reports_report_set_id"),
        "exm_student_reports",
        ["report_set_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_student_reports_student_id"),
        "exm_student_reports",
        ["student_id"],
        unique=False,
    )

    op.create_table(
        "sch_student_subjects",
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("class_subject_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["class_subject_id"], ["sch_class_subjects.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id", "class_subject_id", name="uq_sch_student_subjects"
        ),
    )

    op.create_index(
        op.f("ix_sch_student_subjects_class_subject_id"),
        "sch_student_subjects",
        ["class_subject_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_sch_student_subjects_company_id"),
        "sch_student_subjects",
        ["company_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_sch_student_subjects_id"), "sch_student_subjects", ["id"], unique=False
    )

    op.create_index(
        op.f("ix_sch_student_subjects_student_id"),
        "sch_student_subjects",
        ["student_id"],
        unique=False,
    )

    op.create_table(
        "exm_scores",
        sa.Column("assessment_id", sa.UUID(), nullable=False),
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("scored", "absent", "exempt", name="exm_score_status"),
            nullable=False,
        ),
        sa.Column("score", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("remark", sa.String(length=255), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "(status = 'scored') = (score IS NOT NULL)",
            name="ck_exm_scores_status_score",
        ),
        sa.CheckConstraint(
            "score IS NULL OR (score >= 0 AND score <= 1000)",
            name="ck_exm_scores_score",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"], ["exm_assessments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "assessment_id", "student_id", name="uq_exm_scores_assessment_student"
        ),
    )

    op.create_index(
        op.f("ix_exm_scores_assessment_id"),
        "exm_scores",
        ["assessment_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_exm_scores_company_id"), "exm_scores", ["company_id"], unique=False
    )

    op.create_index(op.f("ix_exm_scores_id"), "exm_scores", ["id"], unique=False)

    op.create_index(
        op.f("ix_exm_scores_student_id"), "exm_scores", ["student_id"], unique=False
    )


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    for name in ENUMS:
        postgresql.ENUM(name=name).drop(op.get_bind(), checkfirst=True)
