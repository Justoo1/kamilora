"""facility study planner phase 1: designs, study models, procedure library

Revision ID: 4d77fd817d0b
Revises: f3a5c7e9b1d4
Create Date: 2026-11-27 18:20:31.766497

docs/FACILITY_STUDY_PLANNER_DESIGN.md, section 4. Hand-written: autogenerate
also picked up unrelated drift in other modules.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4d77fd817d0b"
down_revision: str | Sequence[str] | None = "f3a5c7e9b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base_columns() -> list[sa.Column]:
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
    ]


def upgrade() -> None:
    op.create_table(
        "facility_procedure_library",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("entry", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "key", name="uq_facility_procedure_library_key"
        ),
    )
    op.create_index(
        op.f("ix_facility_procedure_library_company_id"),
        "facility_procedure_library",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_facility_procedure_library_id"), "facility_procedure_library", ["id"]
    )

    op.create_table(
        "facility_study_designs",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("reservation_id", sa.UUID(), nullable=False),
        sa.Column("source_kind", sa.String(length=16), nullable=False),
        sa.Column("sale_order_id", sa.UUID(), nullable=True),
        sa.Column(
            "source_choice", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("filename", sa.String(length=255), nullable=True),
        sa.Column("mime_type", sa.String(length=127), nullable=True),
        sa.Column("file_backend", sa.String(length=16), nullable=True),
        sa.Column("file_key", sa.String(length=512), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("design_text", sa.Text(), nullable=True),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("imported_by_id", sa.UUID(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["imported_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["reservation_id"], ["facility_reservations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["sale_order_id"], ["sale_orders.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_facility_study_designs_company_id"),
        "facility_study_designs",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_facility_study_designs_id"), "facility_study_designs", ["id"]
    )
    op.create_index(
        "ix_facility_study_designs_reservation",
        "facility_study_designs",
        ["reservation_id"],
    )
    op.create_index(
        "uq_facility_study_design_current",
        "facility_study_designs",
        ["reservation_id"],
        unique=True,
        postgresql_where=sa.text("superseded_at IS NULL"),
    )

    op.create_table(
        "facility_design_analyses",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("reservation_id", sa.UUID(), nullable=False),
        sa.Column("design_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("engine_version", sa.Integer(), nullable=False),
        sa.Column("design_html", sa.Text(), nullable=False),
        sa.Column("model", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("approved_by_id", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["approved_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["design_id"], ["facility_study_designs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id"], ["facility_reservations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "reservation_id", name="uq_facility_design_analysis_reservation"
        ),
    )
    op.create_index(
        op.f("ix_facility_design_analyses_company_id"),
        "facility_design_analyses",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_facility_design_analyses_id"), "facility_design_analyses", ["id"]
    )

    op.create_table(
        "facility_design_analysis_versions",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("analysis_id", sa.UUID(), nullable=False),
        sa.Column("design_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("model", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("changed_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["analysis_id"], ["facility_design_analyses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["changed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["design_id"], ["facility_study_designs.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "analysis_id", "version", name="uq_facility_design_analysis_version"
        ),
    )
    op.create_index(
        op.f("ix_facility_design_analysis_versions_company_id"),
        "facility_design_analysis_versions",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_facility_design_analysis_versions_id"),
        "facility_design_analysis_versions",
        ["id"],
    )


def downgrade() -> None:
    op.drop_table("facility_design_analysis_versions")
    op.drop_table("facility_design_analyses")
    op.drop_table("facility_study_designs")
    op.drop_table("facility_procedure_library")
