"""admissions: applications to a school

Kamilora Phase 7a: the ``adm_*`` tables of ``api/v1/admissions/models.py``:
one settings row per company, the applications (from the public site or
entered by the office) and the documents sent with them. New tables and
enums; nothing existing changes.

Revision ID: e6a8c0d2f4b5
Revises: d5f7b9c1e3a4
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e6a8c0d2f4b5"
down_revision: str | Sequence[str] | None = "d5f7b9c1e3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Dropped in this order: a table before the one it points at.
TABLES = ("adm_documents", "adm_settings", "adm_applications")
ENUMS = ("adm_application_status", "adm_application_source")


def upgrade() -> None:
    op.create_table(
        "adm_applications",
        sa.Column("reference", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "submitted",
                "under_review",
                "offered",
                "waitlisted",
                "declined",
                "withdrawn",
                "enrolled",
                name="adm_application_status",
            ),
            server_default="submitted",
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.Enum("online", "office", name="adm_application_source"),
            server_default="online",
            nullable=False,
        ),
        sa.Column("intake_label", sa.String(length=100), nullable=True),
        sa.Column("academic_year_id", sa.UUID(), nullable=True),
        sa.Column("grade_level_id", sa.UUID(), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("middle_name", sa.String(length=100), nullable=True),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("gender", sa.String(length=10), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("previous_school", sa.String(length=200), nullable=True),
        sa.Column("address", sa.String(length=255), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("medical_notes", sa.Text(), nullable=True),
        sa.Column(
            "guardians",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("guardian_name", sa.String(length=255), nullable=True),
        sa.Column("contact_email", sa.String(length=254), nullable=True),
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
        sa.Column("declared_by", sa.String(length=255), nullable=True),
        sa.Column("declared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("decision_note", sa.String(length=1000), nullable=True),
        sa.Column("decided_by_id", sa.UUID(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("student_id", sa.UUID(), nullable=True),
        sa.Column("access_token", sa.String(length=64), nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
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
            ["academic_year_id"], ["sch_academic_years.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["decided_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["grade_level_id"], ["sch_grade_levels.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "reference", name="uq_adm_applications_reference"
        ),
    )
    op.create_index(
        "ix_adm_applications_child",
        "adm_applications",
        ["company_id", "last_name", "date_of_birth"],
        unique=False,
    )
    op.create_index(
        "ix_adm_applications_company_created",
        "adm_applications",
        ["company_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adm_applications_company_id"),
        "adm_applications",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adm_applications_grade_level_id"),
        "adm_applications",
        ["grade_level_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adm_applications_id"), "adm_applications", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_adm_applications_status"), "adm_applications", ["status"], unique=False
    )
    op.create_index(
        op.f("ix_adm_applications_student_id"),
        "adm_applications",
        ["student_id"],
        unique=False,
    )
    op.create_table(
        "adm_settings",
        sa.Column(
            "is_open", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("intake_label", sa.String(length=100), nullable=True),
        sa.Column("academic_year_id", sa.UUID(), nullable=True),
        sa.Column("opens_on", sa.Date(), nullable=True),
        sa.Column("closes_on", sa.Date(), nullable=True),
        sa.Column(
            "grade_level_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("declaration", sa.Text(), nullable=True),
        sa.Column(
            "documents",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "notify_emails",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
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
            "closes_on IS NULL OR opens_on IS NULL OR closes_on >= opens_on",
            name="ck_adm_settings_dates",
        ),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["sch_academic_years.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_adm_settings_company"),
    )
    op.create_index(
        op.f("ix_adm_settings_company_id"), "adm_settings", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_adm_settings_id"), "adm_settings", ["id"], unique=False)
    op.create_table(
        "adm_documents",
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("doc_key", sa.String(length=40), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_backend", sa.String(length=10), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("uploaded_by_id", sa.UUID(), nullable=True),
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
            ["application_id"], ["adm_applications.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_adm_documents_application_id"),
        "adm_documents",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adm_documents_company_id"),
        "adm_documents",
        ["company_id"],
        unique=False,
    )
    op.create_index(op.f("ix_adm_documents_id"), "adm_documents", ["id"], unique=False)


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    for name in ENUMS:
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
