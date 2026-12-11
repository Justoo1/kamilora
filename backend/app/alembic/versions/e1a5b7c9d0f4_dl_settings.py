"""document_library: dl_settings (a company's retention periods)

Revision ID: e1a5b7c9d0f4
Revises: d9f4a6b8c0e3
Create Date: 2026-11-17 12:00:00.000000

Retention is the company's to set (team decision 2026-11-17), on
Configuration → Retention: days a non-study document waits in the trash,
and years study documents are kept after the study is completed (NULL:
kept until the study is released). No row means the defaults (7 days,
until released), which is exactly the behaviour before this migration.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1a5b7c9d0f4"
down_revision: str | Sequence[str] | None = "d9f4a6b8c0e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dl_settings",
        sa.Column("trash_retention_days", sa.Integer(), server_default="7", nullable=False),
        sa.Column("study_retention_years", sa.Integer(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True
        ),
        sa.CheckConstraint(
            "trash_retention_days BETWEEN 1 AND 3650", name="ck_dl_settings_trash_days"
        ),
        sa.CheckConstraint(
            "study_retention_years IS NULL OR study_retention_years BETWEEN 1 AND 100",
            name="ck_dl_settings_study_years",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_dl_settings_company"),
    )
    op.create_index(op.f("ix_dl_settings_company_id"), "dl_settings", ["company_id"])
    op.create_index(op.f("ix_dl_settings_id"), "dl_settings", ["id"])


def downgrade() -> None:
    op.drop_table("dl_settings")
